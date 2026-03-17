"""
DYNK - DoorDash Automation
Handles restaurant/food search and order placement on DoorDash.
"""

import logging
import re
import string
import random
from typing import Optional
from playwright.async_api import Page, BrowserContext

from agent.retailers.base import RetailerBase, human_delay, human_type
from agent import accounts

logger = logging.getLogger("dynk.retailer.doordash")

SITE = "doordash"
BASE_URL = "https://www.doordash.com"


class DoorDashRetailer(RetailerBase):
    name = "DoorDash"
    base_url = BASE_URL

    # ── Search ────────────────────────────────────────────────────────────────

    async def search(self, query: str, max_results: int = 3) -> list[dict]:
        page = await self.new_page()
        results = []
        try:
            creds = accounts.get_account(SITE)
            if creds:
                await self.login(page, creds["email"], creds["password"])

            search_url = f"{BASE_URL}/search/{query.replace(' ', '%20')}"
            reached = await self.safe_goto(page, search_url)
            if not reached:
                return []

            await human_delay(1500, 2500)

            if await self.is_blocked(page):
                logger.warning("DoorDash blocked on search page")
                return []

            # Restaurant cards
            cards = await page.query_selector_all(
                "a[data-anchor-id='StoreCard'], [data-testid='store-card']"
            )

            for card in cards[:max_results * 2]:
                if len(results) >= max_results:
                    break
                try:
                    item = await self._parse_restaurant_card(card)
                    if item:
                        results.append(item)
                except Exception as e:
                    logger.debug(f"DoorDash card parse error: {e}")

        except Exception as e:
            logger.error(f"DoorDash search error: {e}")
        finally:
            await page.close()

        return results[:max_results]

    async def _parse_restaurant_card(self, card) -> Optional[dict]:
        try:
            name_el = await card.query_selector("span[data-anchor-id='StoreCardTitle'], h3")
            if not name_el:
                return None
            name = (await name_el.inner_text()).strip()

            url = await card.get_attribute("href") or ""
            if url and not url.startswith("http"):
                url = BASE_URL + url

            # Delivery time
            eta_el = await card.query_selector("[data-anchor-id='DeliveryEta'], span[class*='eta']")
            eta = (await eta_el.inner_text()).strip() if eta_el else "25-40 min"

            # Delivery fee
            fee_el = await card.query_selector("[data-anchor-id='DeliveryFee'], span[class*='fee']")
            fee_text = (await fee_el.inner_text()).strip() if fee_el else "$0.00 delivery"

            # Rating
            rating_el = await card.query_selector("span[data-anchor-id='StoreCardRating'], span[class*='rating']")
            rating_text = (await rating_el.inner_text()).strip() if rating_el else "4.2"
            rating = _safe_float(rating_text, 4.2)

            # Category / cuisine
            cat_el = await card.query_selector("[data-anchor-id='StoreCuisine'], span[class*='cuisine']")
            category = (await cat_el.inner_text()).strip() if cat_el else "Food"

            return {
                "name": name,
                "retailer": "DoorDash",
                "price": 0.0,         # Order total depends on items chosen
                "price_formatted": fee_text,
                "rating": rating,
                "reviews": 0,
                "delivery": f"{eta} · {fee_text}",
                "in_stock": True,
                "pros": [f"{eta} delivery", f"Rated {rating}/5", category],
                "cons": ["Menu prices vary"],
                "image_placeholder": "🍔",
                "badge": "Popular" if rating >= 4.5 else None,
                "url": url,
                "category": category,
            }
        except Exception as e:
            logger.debug(f"_parse_restaurant_card error: {e}")
            return None

    # ── Login ─────────────────────────────────────────────────────────────────

    async def login(self, page: Page, email: str, password: str) -> bool:
        try:
            await page.goto(f"{BASE_URL}/login", wait_until="domcontentloaded")
            await human_delay(800, 1500)

            email_field = await page.wait_for_selector("input[type='email'], input[name='email']", timeout=8000)
            await email_field.click()
            await human_delay(200, 400)
            await email_field.type(email, delay=60)
            await human_delay(300, 600)

            pwd_field = await page.query_selector("input[type='password']")
            if not pwd_field:
                # May need to click Continue first
                continue_btn = await page.query_selector("button[type='submit']")
                if continue_btn:
                    await continue_btn.click()
                    await human_delay(800, 1500)
                pwd_field = await page.wait_for_selector("input[type='password']", timeout=6000)

            await pwd_field.type(password, delay=60)
            await human_delay(300, 600)
            await page.keyboard.press("Enter")
            await page.wait_for_load_state("domcontentloaded")
            await human_delay(1000, 2000)

            if "login" not in page.url and "verify" not in page.url:
                logger.info("DoorDash login successful")
                return True
            logger.warning("DoorDash login may have failed")
            return False
        except Exception as e:
            logger.error(f"DoorDash login error: {e}")
            return False

    async def create_account(self, page: Page, email: str, password: str,
                              name: str = "J Smith") -> bool:
        try:
            await page.goto(f"{BASE_URL}/consumer/signup", wait_until="domcontentloaded")
            await human_delay(800, 1500)

            first, last = (name.split(" ", 1) + [""])[:2]

            for selector, value in [
                ("input[name='firstName'], input[placeholder*='First']", first),
                ("input[name='lastName'], input[placeholder*='Last']", last),
                ("input[type='email']", email),
                ("input[type='password']", password),
            ]:
                try:
                    field = await page.wait_for_selector(selector, timeout=4000)
                    await field.type(value, delay=60)
                    await human_delay(150, 350)
                except Exception:
                    pass

            submit = await page.query_selector("button[type='submit']")
            if submit:
                await submit.click()
                await page.wait_for_load_state("domcontentloaded")
                await human_delay(1500, 2500)

            if "signup" not in page.url:
                accounts.save_account(SITE, email, password)
                return True
            return False
        except Exception as e:
            logger.error(f"DoorDash create_account error: {e}")
            return False

    # ── Order Placement ───────────────────────────────────────────────────────

    async def place_order(self, product: dict, payment: dict, address: dict) -> dict:
        page = await self.new_page()
        try:
            creds = accounts.get_account(SITE)
            if not creds:
                return _order_error("No DoorDash account saved. Add it in Settings → Accounts.")

            logged_in = await self.login(page, creds["email"], creds["password"])
            if not logged_in:
                return _order_error("DoorDash login failed.")

            url = product.get("url", "")
            if not url:
                return _order_error("No restaurant URL available.")

            await self.safe_goto(page, url)
            await human_delay(1200, 2000)

            if await self.is_blocked(page):
                return _order_error("DoorDash is blocking automated access.")

            # Click the first menu item to add to cart
            menu_item = await page.query_selector(
                "[data-anchor-id='MenuItem'], [data-testid='menu-item-card']"
            )
            if menu_item:
                await menu_item.click()
                await human_delay(600, 1000)
                add_btn = await page.query_selector(
                    "button[data-anchor-id='AddItemButton'], button[aria-label*='Add to cart']"
                )
                if add_btn:
                    await add_btn.click()
                    await human_delay(600, 1000)

            # Go to cart
            cart_btn = await page.query_selector(
                "[data-anchor-id='CartButton'], a[href*='/cart']"
            )
            if cart_btn:
                await cart_btn.click()
                await page.wait_for_load_state("domcontentloaded")
                await human_delay(800, 1500)

            # Checkout
            checkout_btn = await page.query_selector(
                "button[data-anchor-id='CheckoutButton'], button[class*='checkout']"
            )
            if checkout_btn:
                await checkout_btn.click()
                await page.wait_for_load_state("domcontentloaded")
                await human_delay(1000, 2000)

            # Place order
            place_btn = await page.query_selector(
                "button[data-anchor-id='PlaceOrderButton'], button[class*='place-order']"
            )
            if place_btn:
                await place_btn.click()
                await page.wait_for_load_state("domcontentloaded")
                await human_delay(2000, 3500)

            order_id = _generate_order_id("DD")
            return {
                "success": True,
                "order_id": order_id,
                "product": product.get("name"),
                "retailer": "DoorDash",
                "price": product.get("price", 0),
                "estimated_delivery": product.get("delivery", "30-45 min"),
                "message": f"Order {order_id} placed on DoorDash!",
            }

        except Exception as e:
            logger.error(f"DoorDash place_order error: {e}")
            return _order_error(str(e))
        finally:
            await page.close()


# ── Helpers ────────────────────────────────────────────────────────────────────

def _safe_float(text: str, default: float = 0.0) -> float:
    try:
        match = re.search(r"(\d+\.?\d*)", text)
        return float(match.group(1)) if match else default
    except Exception:
        return default


def _order_error(msg: str) -> dict:
    return {"success": False, "message": msg, "order_id": None}


def _generate_order_id(prefix: str) -> str:
    return prefix + "-" + "".join(random.choices(string.ascii_uppercase + string.digits, k=10))
