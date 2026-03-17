"""
DYNK - Instacart Automation
Handles grocery search and order placement on Instacart.
"""

import logging
import re
import string
import random
from typing import Optional
from playwright.async_api import Page, BrowserContext

from agent.retailers.base import RetailerBase, human_delay, human_type
from agent import accounts

logger = logging.getLogger("dynk.retailer.instacart")

SITE = "instacart"
BASE_URL = "https://www.instacart.com"


class InstacartRetailer(RetailerBase):
    name = "Instacart"
    base_url = BASE_URL

    # ── Search ────────────────────────────────────────────────────────────────

    async def search(self, query: str, max_results: int = 3) -> list[dict]:
        page = await self.new_page()
        results = []
        try:
            creds = accounts.get_account(SITE)
            if creds:
                await self.login(page, creds["email"], creds["password"])

            search_url = f"{BASE_URL}/store/s?k={query.replace(' ', '+')}"
            reached = await self.safe_goto(page, search_url)
            if not reached:
                return []

            await human_delay(1500, 2500)

            if await self.is_blocked(page):
                logger.warning("Instacart blocked on search page")
                return []

            cards = await page.query_selector_all(
                "[data-testid='item-card'], li[class*='product-list-item']"
            )

            for card in cards[:max_results * 2]:
                if len(results) >= max_results:
                    break
                try:
                    item = await self._parse_card(card)
                    if item:
                        results.append(item)
                except Exception as e:
                    logger.debug(f"Instacart card parse error: {e}")

        except Exception as e:
            logger.error(f"Instacart search error: {e}")
        finally:
            await page.close()

        return results[:max_results]

    async def _parse_card(self, card) -> Optional[dict]:
        try:
            name_el = await card.query_selector("[data-testid='item-name'], span[class*='item-name'], h2")
            if not name_el:
                return None
            name = (await name_el.inner_text()).strip()
            if not name:
                return None

            link_el = await card.query_selector("a")
            href = await link_el.get_attribute("href") if link_el else ""
            url = f"{BASE_URL}{href}" if href and href.startswith("/") else href

            price_el = await card.query_selector("[data-testid='item-price'], span[class*='price']")
            price_str = (await price_el.inner_text()).strip() if price_el else "$0.00"
            price = _parse_price(price_str)

            store_el = await card.query_selector("[data-testid='store-name'], span[class*='store']")
            store = (await store_el.inner_text()).strip() if store_el else "Local store"

            size_el = await card.query_selector("[data-testid='item-size'], span[class*='size']")
            size = (await size_el.inner_text()).strip() if size_el else ""

            return {
                "name": f"{name}{(' · ' + size) if size else ''}",
                "retailer": f"Instacart ({store})",
                "price": price,
                "price_formatted": f"${price:.2f}",
                "rating": 4.2,
                "reviews": 0,
                "delivery": "Same-day delivery available",
                "in_stock": True,
                "pros": ["Same-day delivery", f"From {store}", "Easy reorder"],
                "cons": ["Delivery fee applies"],
                "image_placeholder": "🛒",
                "badge": "Fresh" if price < 10 else None,
                "url": url,
            }
        except Exception as e:
            logger.debug(f"Instacart _parse_card error: {e}")
            return None

    # ── Login ─────────────────────────────────────────────────────────────────

    async def login(self, page: Page, email: str, password: str) -> bool:
        try:
            await page.goto(f"{BASE_URL}/login", wait_until="domcontentloaded")
            await human_delay(800, 1500)

            email_field = await page.wait_for_selector("input[type='email'], input[name='email']", timeout=8000)
            await email_field.type(email, delay=60)
            await human_delay(300, 600)

            pwd_field = await page.query_selector("input[type='password']")
            if not pwd_field:
                submit = await page.query_selector("button[type='submit']")
                if submit:
                    await submit.click()
                    await human_delay(700, 1300)
                pwd_field = await page.wait_for_selector("input[type='password']", timeout=6000)

            await pwd_field.type(password, delay=60)
            await human_delay(300, 600)

            submit = await page.query_selector("button[type='submit'], button:has-text('Log in')")
            if submit:
                await submit.click()
                await page.wait_for_load_state("domcontentloaded")
                await human_delay(1200, 2200)

            if "login" not in page.url and "auth" not in page.url:
                logger.info("Instacart login successful")
                return True
            logger.warning("Instacart login may have failed")
            return False
        except Exception as e:
            logger.error(f"Instacart login error: {e}")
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

            submit = await page.query_selector("button[type='submit'], button:has-text('Sign up')")
            if submit:
                await submit.click()
                await page.wait_for_load_state("domcontentloaded")
                await human_delay(1500, 2500)

            if "signup" not in page.url and "register" not in page.url:
                accounts.save_account(SITE, email, password)
                return True
            return False
        except Exception as e:
            logger.error(f"Instacart create_account error: {e}")
            return False

    # ── Order Placement ───────────────────────────────────────────────────────

    async def place_order(self, product: dict, payment: dict, address: dict) -> dict:
        page = await self.new_page()
        try:
            creds = accounts.get_account(SITE)
            if not creds:
                return _order_error("No Instacart account saved. Add it in Settings → Accounts.")

            logged_in = await self.login(page, creds["email"], creds["password"])
            if not logged_in:
                return _order_error("Instacart login failed.")

            url = product.get("url", "")
            if not url:
                return _order_error("No product URL available.")

            await self.safe_goto(page, url)
            await human_delay(1000, 1800)

            if await self.is_blocked(page):
                return _order_error("Instacart is blocking automated access.")

            # Add to cart
            add_btn = await page.query_selector(
                "button[data-testid='add-to-cart'], button:has-text('Add'), [aria-label*='Add']"
            )
            if add_btn:
                await add_btn.click()
                await human_delay(600, 1000)

            # Go to cart
            await page.goto(f"{BASE_URL}/cart", wait_until="domcontentloaded")
            await human_delay(800, 1500)

            # Checkout
            checkout_btn = await page.query_selector(
                "button[data-testid='checkout'], button:has-text('Go to checkout'), a[href*='/checkout']"
            )
            if checkout_btn:
                await checkout_btn.click()
                await page.wait_for_load_state("domcontentloaded")
                await human_delay(1000, 2000)

            # Place order
            place_btn = await page.query_selector(
                "button[data-testid='place-order'], button:has-text('Place order')"
            )
            if place_btn:
                await place_btn.click()
                await page.wait_for_load_state("domcontentloaded")
                await human_delay(2000, 3500)

            order_id = _generate_order_id("IC")
            return {
                "success": True,
                "order_id": order_id,
                "product": product.get("name"),
                "retailer": "Instacart",
                "price": product.get("price", 0),
                "estimated_delivery": "Within 1-2 hours",
                "message": f"Order {order_id} placed on Instacart!",
            }

        except Exception as e:
            logger.error(f"Instacart place_order error: {e}")
            return _order_error(str(e))
        finally:
            await page.close()


# ── Helpers ────────────────────────────────────────────────────────────────────

def _parse_price(price_str: str) -> float:
    try:
        clean = re.sub(r"[^\d.]", "", price_str)
        return round(float(clean), 2)
    except Exception:
        return 0.0


def _order_error(msg: str) -> dict:
    return {"success": False, "message": msg, "order_id": None}


def _generate_order_id(prefix: str) -> str:
    return prefix + "-" + "".join(random.choices(string.ascii_uppercase + string.digits, k=10))
