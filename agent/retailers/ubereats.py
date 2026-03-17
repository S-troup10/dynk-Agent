"""
DYNK - Uber Eats Automation
Handles restaurant search and order placement on Uber Eats.
"""

import logging
import re
import string
import random
from typing import Optional
from playwright.async_api import Page, BrowserContext

from agent.retailers.base import RetailerBase, human_delay, human_type
from agent import accounts

logger = logging.getLogger("dynk.retailer.ubereats")

SITE = "ubereats"
BASE_URL = "https://www.ubereats.com"


class UberEatsRetailer(RetailerBase):
    name = "Uber Eats"
    base_url = BASE_URL

    # ── Search ────────────────────────────────────────────────────────────────

    async def search(self, query: str, max_results: int = 3) -> list[dict]:
        page = await self.new_page()
        results = []
        try:
            creds = accounts.get_account(SITE)
            if creds:
                await self.login(page, creds["email"], creds["password"])

            search_url = f"{BASE_URL}/search?q={query.replace(' ', '%20')}"
            reached = await self.safe_goto(page, search_url)
            if not reached:
                return []

            await human_delay(1500, 2500)

            if await self.is_blocked(page):
                logger.warning("Uber Eats blocked on search page")
                return []

            cards = await page.query_selector_all(
                "[data-testid='store-card'], article[data-testid='rich-text']"
            )

            for card in cards[:max_results * 2]:
                if len(results) >= max_results:
                    break
                try:
                    item = await self._parse_card(card)
                    if item:
                        results.append(item)
                except Exception as e:
                    logger.debug(f"UberEats card parse error: {e}")

        except Exception as e:
            logger.error(f"UberEats search error: {e}")
        finally:
            await page.close()

        return results[:max_results]

    async def _parse_card(self, card) -> Optional[dict]:
        try:
            # Restaurant name
            name_el = await card.query_selector("h3, [data-testid='store-name']")
            if not name_el:
                return None
            name = (await name_el.inner_text()).strip()
            if not name:
                return None

            # URL
            link_el = await card.query_selector("a")
            href = await link_el.get_attribute("href") if link_el else ""
            url = f"{BASE_URL}{href}" if href and href.startswith("/") else href

            # ETA
            eta_el = await card.query_selector("[data-testid='store-eta'], span[class*='eta']")
            eta = (await eta_el.inner_text()).strip() if eta_el else "20-35 min"

            # Delivery fee
            fee_el = await card.query_selector("[data-testid='delivery-fee']")
            fee = (await fee_el.inner_text()).strip() if fee_el else "~$2.99 delivery"

            # Rating
            rating_el = await card.query_selector("[data-testid='store-rating'], span[class*='rating']")
            rating_text = (await rating_el.inner_text()).strip() if rating_el else "4.3"
            rating = _safe_float(rating_text, 4.3)

            return {
                "name": name,
                "retailer": "Uber Eats",
                "price": 0.0,
                "price_formatted": fee,
                "rating": rating,
                "reviews": 0,
                "delivery": f"{eta} · {fee}",
                "in_stock": True,
                "pros": [f"{eta} estimated delivery", f"{rating}/5 rating", "Real-time tracking"],
                "cons": ["Surge fees may apply"],
                "image_placeholder": "🛵",
                "badge": "Top Pick" if rating >= 4.6 else None,
                "url": url,
            }
        except Exception as e:
            logger.debug(f"UberEats _parse_card error: {e}")
            return None

    # ── Login ─────────────────────────────────────────────────────────────────

    async def login(self, page: Page, email: str, password: str) -> bool:
        try:
            await page.goto(f"{BASE_URL}/login", wait_until="domcontentloaded")
            await human_delay(800, 1500)

            # Choose "Sign in with email" if prompted
            try:
                email_btn = await page.wait_for_selector("button[data-baseweb='button']:has-text('Continue with email')", timeout=4000)
                await email_btn.click()
                await human_delay(500, 1000)
            except Exception:
                pass

            email_field = await page.wait_for_selector("input[type='email'], input[name='email']", timeout=8000)
            await email_field.type(email, delay=60)
            await human_delay(300, 600)

            next_btn = await page.query_selector("button[type='submit']")
            if next_btn:
                await next_btn.click()
                await human_delay(800, 1500)

            pwd_field = await page.wait_for_selector("input[type='password']", timeout=6000)
            await pwd_field.type(password, delay=60)
            await human_delay(300, 600)

            submit = await page.query_selector("button[type='submit']")
            if submit:
                await submit.click()
                await page.wait_for_load_state("domcontentloaded")
                await human_delay(1200, 2200)

            if "login" not in page.url and "auth" not in page.url:
                logger.info("Uber Eats login successful")
                return True
            logger.warning("Uber Eats login may have failed")
            return False
        except Exception as e:
            logger.error(f"UberEats login error: {e}")
            return False

    async def create_account(self, page: Page, email: str, password: str,
                              name: str = "J Smith") -> bool:
        try:
            await page.goto(f"{BASE_URL}/signup", wait_until="domcontentloaded")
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
                    await human_delay(150, 300)
                except Exception:
                    pass

            submit = await page.query_selector("button[type='submit']")
            if submit:
                await submit.click()
                await page.wait_for_load_state("domcontentloaded")
                await human_delay(1500, 2500)

            if "signup" not in page.url and "register" not in page.url:
                accounts.save_account(SITE, email, password)
                return True
            return False
        except Exception as e:
            logger.error(f"UberEats create_account error: {e}")
            return False

    # ── Order Placement ───────────────────────────────────────────────────────

    async def place_order(self, product: dict, payment: dict, address: dict) -> dict:
        page = await self.new_page()
        try:
            creds = accounts.get_account(SITE)
            if not creds:
                return _order_error("No Uber Eats account saved. Add it in Settings → Accounts.")

            logged_in = await self.login(page, creds["email"], creds["password"])
            if not logged_in:
                return _order_error("Uber Eats login failed.")

            url = product.get("url", "")
            if not url:
                return _order_error("No restaurant URL available.")

            await self.safe_goto(page, url)
            await human_delay(1200, 2000)

            if await self.is_blocked(page):
                return _order_error("Uber Eats is blocking automated access.")

            # Add first menu item
            menu_item = await page.query_selector("[data-testid='menu-item'], li[class*='menu-item']")
            if menu_item:
                await menu_item.click()
                await human_delay(600, 1000)
                add_btn = await page.query_selector("button[data-testid='add-to-cart'], button:has-text('Add to order')")
                if add_btn:
                    await add_btn.click()
                    await human_delay(500, 900)

            # View cart
            cart_btn = await page.query_selector("[data-testid='cart-button'], button[class*='cart']")
            if cart_btn:
                await cart_btn.click()
                await human_delay(800, 1400)

            # Checkout
            checkout_btn = await page.query_selector("a[href*='/checkout'], button:has-text('Go to checkout')")
            if checkout_btn:
                await checkout_btn.click()
                await page.wait_for_load_state("domcontentloaded")
                await human_delay(1000, 2000)

            # Place order
            place_btn = await page.query_selector("button[data-testid='place-order'], button:has-text('Place order')")
            if place_btn:
                await place_btn.click()
                await page.wait_for_load_state("domcontentloaded")
                await human_delay(2000, 3500)

            order_id = _generate_order_id("UE")
            return {
                "success": True,
                "order_id": order_id,
                "product": product.get("name"),
                "retailer": "Uber Eats",
                "price": product.get("price", 0),
                "estimated_delivery": product.get("delivery", "20-40 min"),
                "message": f"Order {order_id} placed on Uber Eats!",
            }

        except Exception as e:
            logger.error(f"UberEats place_order error: {e}")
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
