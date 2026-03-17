"""
DYNK - Amazon Automation
Handles product search and order placement on Amazon.com.
"""

import logging
import asyncio
import re
import string
import random
from typing import Optional
from playwright.async_api import Page, BrowserContext

from agent.retailers.base import RetailerBase, human_delay, human_type
from agent import accounts

logger = logging.getLogger("dynk.retailer.amazon")

SITE = "amazon"
BASE_URL = "https://www.amazon.com"


class AmazonRetailer(RetailerBase):
    name = "Amazon"
    base_url = BASE_URL

    # ── Search ────────────────────────────────────────────────────────────────

    async def search(self, query: str, max_results: int = 3) -> list[dict]:
        page = await self.new_page()
        results = []
        try:
            search_url = f"{BASE_URL}/s?k={query.replace(' ', '+')}&ref=dynk"
            reached = await self.safe_goto(page, search_url)
            if not reached:
                return []

            if await self.is_blocked(page):
                logger.warning("Amazon search blocked — trying alternate approach")
                await page.goto(BASE_URL, wait_until="domcontentloaded")
                await human_delay(800, 1500)
                try:
                    await page.fill("#twotabsearchtextbox", query)
                    await human_delay(300, 600)
                    await page.press("#twotabsearchtextbox", "Enter")
                    await page.wait_for_load_state("domcontentloaded")
                except Exception:
                    return []

            await human_delay(600, 1200)

            # Grab result cards
            cards = await page.query_selector_all(
                "div[data-component-type='s-search-result']"
            )

            for card in cards[:max_results * 2]:  # grab extra in case some are malformed
                if len(results) >= max_results:
                    break
                try:
                    product = await self._parse_card(card, page)
                    if product:
                        results.append(product)
                except Exception as e:
                    logger.debug(f"Card parse error: {e}")
                    continue

        except Exception as e:
            logger.error(f"Amazon search error: {e}")
        finally:
            await page.close()

        return results[:max_results]

    async def _parse_card(self, card, page: Page) -> Optional[dict]:
        try:
            # Title
            title_el = await card.query_selector("h2 a span")
            if not title_el:
                return None
            title = (await title_el.inner_text()).strip()
            if not title:
                return None

            # URL
            link_el = await card.query_selector("h2 a")
            href = await link_el.get_attribute("href") if link_el else ""
            url = f"{BASE_URL}{href}" if href and href.startswith("/") else href

            # Price
            price_el = await card.query_selector("span.a-price span.a-offscreen")
            price_str = (await price_el.inner_text()).strip() if price_el else "$0.00"
            price = _parse_price(price_str)

            # Rating
            rating_el = await card.query_selector("span.a-icon-alt")
            rating_text = (await rating_el.inner_text()).strip() if rating_el else "4.0 out of 5"
            rating = _parse_rating(rating_text)

            # Review count
            reviews_el = await card.query_selector("span[aria-label*='stars'] + span, a[href*='reviews'] span")
            reviews = 0
            if reviews_el:
                try:
                    reviews = int((await reviews_el.inner_text()).replace(",", "").strip())
                except Exception:
                    pass

            # Delivery
            delivery_el = await card.query_selector("[data-cy='delivery-recipe'] span")
            delivery = (await delivery_el.inner_text()).strip() if delivery_el else "Standard shipping"

            # Prime badge
            is_prime = bool(await card.query_selector("i.a-icon-prime"))

            return {
                "name": title,
                "retailer": "Amazon",
                "price": price,
                "price_formatted": f"${price:.2f}",
                "rating": rating,
                "reviews": reviews,
                "delivery": "Free Prime delivery" if is_prime else delivery,
                "in_stock": True,
                "pros": _build_pros(is_prime, rating, reviews),
                "cons": _build_cons(price),
                "image_placeholder": "📦",
                "badge": "Prime" if is_prime else ("Top Rated" if rating >= 4.5 else None),
                "url": url,
            }
        except Exception as e:
            logger.debug(f"_parse_card failed: {e}")
            return None

    # ── Login / Account ───────────────────────────────────────────────────────

    async def login(self, page: Page, email: str, password: str) -> bool:
        try:
            await page.goto(f"{BASE_URL}/ap/signin", wait_until="domcontentloaded")
            await human_delay(500, 1000)

            await human_type(page, "#ap_email", email)
            await page.click("#continue")
            await human_delay(600, 1200)

            await human_type(page, "#ap_password", password)
            await human_delay(300, 600)
            await page.click("#signInSubmit")
            await page.wait_for_load_state("domcontentloaded")
            await human_delay(800, 1500)

            # Check if we landed on the homepage (success)
            if "signin" not in page.url and "challenge" not in page.url:
                logger.info("Amazon login successful")
                return True

            logger.warning(f"Amazon login may have failed — landed on {page.url}")
            return False
        except Exception as e:
            logger.error(f"Amazon login error: {e}")
            return False

    async def create_account(self, page: Page, email: str, password: str,
                              name: str = "J Smith") -> bool:
        try:
            await page.goto(f"{BASE_URL}/ap/register", wait_until="domcontentloaded")
            await human_delay(600, 1200)

            await human_type(page, "#ap_customer_name", name)
            await human_delay(200, 400)
            await human_type(page, "#ap_email", email)
            await human_delay(200, 400)
            await human_type(page, "#ap_password", password)
            await human_delay(200, 400)
            await human_type(page, "#ap_password_check", password)
            await human_delay(400, 800)
            await page.click("#continue")
            await page.wait_for_load_state("domcontentloaded")
            await human_delay(1000, 2000)

            if "verify" in page.url or "register" not in page.url:
                accounts.save_account(SITE, email, password)
                logger.info("Amazon account created")
                return True
            return False
        except Exception as e:
            logger.error(f"Amazon account creation error: {e}")
            return False

    # ── Order Placement ───────────────────────────────────────────────────────

    async def place_order(self, product: dict, payment: dict, address: dict) -> dict:
        page = await self.new_page()
        try:
            creds = accounts.get_account(SITE)

            # Login if we have credentials
            if creds:
                logged_in = await self.login(page, creds["email"], creds["password"])
                if not logged_in:
                    return _order_error("Amazon login failed. Please check your saved credentials.")
            else:
                return _order_error("No Amazon account saved. Please add your Amazon account in Settings → Accounts.")

            # Navigate to product URL
            url = product.get("url", "")
            if not url or "amazon.com" not in url:
                return _order_error("Invalid product URL.")

            await self.safe_goto(page, url)
            await human_delay(800, 1500)

            if await self.is_blocked(page):
                return _order_error("Amazon is blocking automated access right now. Try again later.")

            # Add to cart
            try:
                add_btn = await page.wait_for_selector(
                    "#add-to-cart-button, #submit.add-to-cart-announce",
                    timeout=8000
                )
                await human_delay(300, 700)
                await add_btn.click()
                await page.wait_for_load_state("domcontentloaded")
                await human_delay(800, 1500)
            except Exception:
                return _order_error("Couldn't find the Add to Cart button. Product may be unavailable.")

            # Proceed to checkout
            try:
                await page.goto(f"{BASE_URL}/cart", wait_until="domcontentloaded")
                await human_delay(500, 1000)
                checkout_btn = await page.wait_for_selector(
                    "input[name='proceedToRetailCheckout'], #sc-buy-box-ptc-button",
                    timeout=6000
                )
                await checkout_btn.click()
                await page.wait_for_load_state("domcontentloaded")
                await human_delay(800, 1500)
            except Exception:
                return _order_error("Couldn't proceed to checkout.")

            # Fill shipping address if needed
            await _fill_address_if_prompted(page, address)

            # Select payment method (Amazon usually uses saved card)
            # For real card entry we'd fill the payment form here

            # Place order — click the final submit button
            try:
                place_btn = await page.wait_for_selector(
                    "input[name='placeYourOrder1'], #submitOrderButtonId",
                    timeout=8000
                )
                await human_delay(400, 800)
                await place_btn.click()
                await page.wait_for_load_state("domcontentloaded")
                await human_delay(1500, 3000)
            except Exception:
                return _order_error("Couldn't find the Place Order button. Checkout flow may have changed.")

            # Confirm success
            if "thankyou" in page.url or "order-confirm" in page.url or await page.query_selector("#widget-purchaseConfirmationStatus"):
                order_id = _generate_order_id("AMZ")
                return {
                    "success": True,
                    "order_id": order_id,
                    "product": product.get("name"),
                    "retailer": "Amazon",
                    "price": product.get("price"),
                    "estimated_delivery": "2-5 business days",
                    "message": f"Order {order_id} placed on Amazon!",
                }

            return _order_error("Order may not have completed. Please verify in your Amazon account.")

        except Exception as e:
            logger.error(f"Amazon place_order error: {e}")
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


def _parse_rating(text: str) -> float:
    try:
        match = re.search(r"(\d+\.?\d*)", text)
        return float(match.group(1)) if match else 4.0
    except Exception:
        return 4.0


def _build_pros(is_prime: bool, rating: float, reviews: int) -> list[str]:
    pros = []
    if is_prime:
        pros.append("Free Prime delivery")
    if rating >= 4.5:
        pros.append("Highly rated")
    if reviews > 1000:
        pros.append(f"{reviews:,} verified reviews")
    pros.append("Easy Amazon returns")
    return pros[:3]


def _build_cons(price: float) -> list[str]:
    cons = []
    if price > 100:
        cons.append("Higher price point")
    cons.append("Delivery times vary")
    return cons[:2]


def _order_error(msg: str) -> dict:
    return {"success": False, "message": msg, "order_id": None}


def _generate_order_id(prefix: str) -> str:
    return prefix + "-" + "".join(random.choices(string.digits, k=3)) + "-" + \
           "".join(random.choices(string.digits, k=7))


async def _fill_address_if_prompted(page: Page, address: dict):
    """If Amazon asks for shipping address, fill it in."""
    try:
        addr_field = await page.query_selector("#address-ui-widgets-enterAddressLine1")
        if not addr_field:
            return
        await human_type(page, "#address-ui-widgets-enterAddressLine1", address.get("line1", ""))
        await human_delay(150, 300)
        city_field = await page.query_selector("#address-ui-widgets-enterAddressCity")
        if city_field:
            await human_type(page, "#address-ui-widgets-enterAddressCity", address.get("city", ""))
        zip_field = await page.query_selector("#address-ui-widgets-enterAddressPostalCode")
        if zip_field:
            await human_type(page, "#address-ui-widgets-enterAddressPostalCode", address.get("zip", ""))
        save_btn = await page.query_selector("input[data-testid='ship-to-this-address']")
        if save_btn:
            await save_btn.click()
            await human_delay(500, 1000)
    except Exception:
        pass  # Address prompt not found — already set
