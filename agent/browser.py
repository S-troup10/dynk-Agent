"""
DYNK Agent - Browser Orchestrator (Phase 2)
Real Playwright automation with stealth, resilience, and multi-retailer routing.

Resilience policy:
  1. Try the primary retailer
  2. On block/failure → rotate user-agent and retry once
  3. Still failing → try next retailer option
  4. All retailers exhausted → return error with user notification
"""

import asyncio
import logging
import random
from typing import Optional

from playwright.async_api import async_playwright, Browser, BrowserContext, Playwright

from agent.retailers.base import USER_AGENTS
from agent.retailers.amazon import AmazonRetailer
from agent.retailers.doordash import DoorDashRetailer
from agent.retailers.ubereats import UberEatsRetailer
from agent.retailers.instacart import InstacartRetailer

logger = logging.getLogger("dynk.browser")

# ── Query → Retailer routing ──────────────────────────────────────────────────
# Maps intent keywords to which retailers to try (in priority order)

FOOD_KEYWORDS = [
    "food", "eat", "lunch", "dinner", "breakfast", "pizza", "burger",
    "sushi", "chinese", "mexican", "thai", "indian", "sandwich", "restaurant",
    "delivery", "meal", "hungry", "order food",
]

GROCERY_KEYWORDS = [
    "groceries", "grocery", "milk", "eggs", "bread", "produce", "vegetable",
    "fruit", "meat", "chicken", "beef", "pasta", "cereal", "snack", "chips",
    "juice", "water", "soda", "cleaning", "detergent", "toilet paper",
]


def _classify_query(query: str) -> str:
    """Returns 'food', 'grocery', or 'product'."""
    q = query.lower()
    if any(kw in q for kw in FOOD_KEYWORDS):
        return "food"
    if any(kw in q for kw in GROCERY_KEYWORDS):
        return "grocery"
    return "product"


def _get_retailer_order(query: str) -> list[str]:
    """Returns retailer names in the order they should be tried for this query."""
    intent = _classify_query(query)
    if intent == "food":
        return ["doordash", "ubereats"]
    if intent == "grocery":
        return ["instacart", "amazon"]
    return ["amazon", "instacart"]


# ── Browser Lifecycle ─────────────────────────────────────────────────────────

class BrowserAgent:
    """
    Single shared browser instance. Manages contexts per operation.
    Uses stealth settings to reduce bot detection.
    """

    def __init__(self):
        self._playwright: Optional[Playwright] = None
        self._browser: Optional[Browser] = None
        self._started = False

    async def start(self):
        if self._started:
            return
        try:
            self._playwright = await async_playwright().start()
            self._browser = await self._playwright.chromium.launch(
                headless=True,
                args=[
                    "--no-sandbox",
                    "--disable-blink-features=AutomationControlled",
                    "--disable-dev-shm-usage",
                    "--disable-extensions",
                    "--disable-gpu",
                    "--window-size=1280,900",
                ],
            )
            self._started = True
            logger.info("Browser launched (stealth mode)")
        except Exception as e:
            logger.error(f"Failed to launch browser: {e}")
            raise

    async def stop(self):
        if self._browser:
            await self._browser.close()
        if self._playwright:
            await self._playwright.stop()
        self._started = False
        logger.info("Browser closed")

    async def _new_context(self, user_agent: Optional[str] = None) -> BrowserContext:
        """Create a fresh browser context (isolated cookies/storage)."""
        if not self._started:
            await self.start()

        ua = user_agent or random.choice(USER_AGENTS)

        context = await self._browser.new_context(
            user_agent=ua,
            viewport={"width": 1280, "height": 900},
            locale="en-US",
            timezone_id="America/New_York",
            java_script_enabled=True,
            ignore_https_errors=False,
            extra_http_headers={
                "Accept-Language": "en-US,en;q=0.9",
                "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
            },
        )

        # Inject stealth scripts into every new page
        await context.add_init_script("""
            Object.defineProperty(navigator, 'webdriver', { get: () => undefined });
            Object.defineProperty(navigator, 'plugins', { get: () => [1, 2, 3, 4, 5] });
            Object.defineProperty(navigator, 'languages', { get: () => ['en-US', 'en'] });
            window.chrome = { runtime: {}, loadTimes: () => {}, csi: () => {}, app: {} };
            const originalQuery = window.navigator.permissions.query;
            window.navigator.permissions.query = (parameters) =>
                parameters.name === 'notifications'
                    ? Promise.resolve({ state: Notification.permission })
                    : originalQuery(parameters);
        """)

        return context

    def _get_retailer(self, name: str, context: BrowserContext):
        mapping = {
            "amazon": AmazonRetailer,
            "doordash": DoorDashRetailer,
            "ubereats": UberEatsRetailer,
            "instacart": InstacartRetailer,
        }
        cls = mapping.get(name.lower())
        return cls(context) if cls else None

    # ── Public Interface ──────────────────────────────────────────────────────

    async def search_product(self, query: str, max_results: int = 3) -> list[dict]:
        """
        Search across appropriate retailers with resilience:
        - Try each retailer in order
        - If blocked/failed, rotate UA and retry once
        - Collect results until we have max_results or exhaust options
        - Falls back to mock data only if everything fails
        """
        retailer_order = _get_retailer_order(query)
        all_results: list[dict] = []

        for retailer_name in retailer_order:
            if len(all_results) >= max_results:
                break

            # First attempt
            results = await self._try_search(retailer_name, query, max_results)

            if not results:
                logger.info(f"{retailer_name} search returned nothing — rotating UA and retrying")
                # Retry with a different user agent
                results = await self._try_search(
                    retailer_name, query, max_results, rotate_ua=True
                )

            if results:
                all_results.extend(results)
            else:
                logger.warning(f"{retailer_name} failed after retry — moving to next retailer")

        if not all_results:
            logger.warning("All retailers failed — returning mock fallback results")
            all_results = _mock_fallback(query)

        return all_results[:max_results]

    async def _try_search(
        self, retailer_name: str, query: str,
        max_results: int, rotate_ua: bool = False
    ) -> list[dict]:
        """One search attempt on one retailer."""
        context = await self._new_context(
            user_agent=random.choice(USER_AGENTS) if rotate_ua else None
        )
        try:
            retailer = self._get_retailer(retailer_name, context)
            if not retailer:
                return []
            results = await asyncio.wait_for(
                retailer.search(query, max_results),
                timeout=30.0
            )
            return results or []
        except asyncio.TimeoutError:
            logger.warning(f"{retailer_name} search timed out")
            return []
        except Exception as e:
            logger.error(f"{retailer_name} search error: {e}")
            return []
        finally:
            await context.close()

    async def place_order(self, product: dict, payment: dict, address: Optional[dict] = None) -> dict:
        """
        Place an order with resilience:
        1. Try the product's retailer
        2. On failure → try workaround (rotate UA)
        3. Still failing → notify user
        """
        retailer_name = _retailer_name_from_product(product)
        address = address or {}

        # First attempt
        result = await self._try_order(retailer_name, product, payment, address)
        if result.get("success"):
            return result

        logger.warning(f"Order attempt 1 failed on {retailer_name}: {result.get('message')}")

        # Workaround: retry with rotated UA
        result = await self._try_order(
            retailer_name, product, payment, address, rotate_ua=True
        )
        if result.get("success"):
            return result

        logger.warning(f"Order attempt 2 (rotated UA) failed: {result.get('message')}")

        # Final failure — notify user
        return {
            "success": False,
            "order_id": None,
            "message": (
                f"Couldn't complete the order on {product.get('retailer', retailer_name)}. "
                f"Reason: {result.get('message', 'Unknown error')}. "
                "Please try a different option or place the order manually."
            ),
        }

    async def _try_order(
        self, retailer_name: str, product: dict,
        payment: dict, address: dict, rotate_ua: bool = False
    ) -> dict:
        context = await self._new_context(
            user_agent=random.choice(USER_AGENTS) if rotate_ua else None
        )
        try:
            retailer = self._get_retailer(retailer_name, context)
            if not retailer:
                return {"success": False, "message": f"No handler for retailer '{retailer_name}'"}
            result = await asyncio.wait_for(
                retailer.place_order(product, payment, address),
                timeout=120.0
            )
            return result
        except asyncio.TimeoutError:
            return {"success": False, "message": "Order timed out"}
        except Exception as e:
            logger.error(f"_try_order error: {e}")
            return {"success": False, "message": str(e)}
        finally:
            await context.close()


# ── Helpers ───────────────────────────────────────────────────────────────────

def _retailer_name_from_product(product: dict) -> str:
    retailer = product.get("retailer", "amazon").lower()
    if "doordash" in retailer:
        return "doordash"
    if "uber" in retailer:
        return "ubereats"
    if "instacart" in retailer:
        return "instacart"
    return "amazon"


def _mock_fallback(query: str) -> list[dict]:
    """Last-resort mock results when all live searches fail."""
    import string as _string
    import random as _random
    base_price = round(_random.uniform(19.99, 89.99), 2)
    return [
        {
            "name": f"{query.title()} — Top Pick",
            "retailer": "Amazon",
            "price": base_price,
            "price_formatted": f"${base_price:.2f}",
            "rating": 4.5,
            "reviews": 2100,
            "delivery": "Free 2-day shipping",
            "in_stock": True,
            "pros": ["Fast shipping", "Easy returns", "Highly rated"],
            "cons": ["Live search temporarily unavailable"],
            "image_placeholder": "📦",
            "badge": "Recommended",
            "url": f"https://www.amazon.com/s?k={query.replace(' ', '+')}",
        }
    ]


# Singleton
browser_agent = BrowserAgent()
