"""
DYNK - Base Retailer Class
All site-specific automation modules inherit from RetailerBase.
"""

import logging
import asyncio
import random
from abc import ABC, abstractmethod
from typing import Optional
from playwright.async_api import Page, BrowserContext

logger = logging.getLogger("dynk.retailer.base")

# Realistic user agents to rotate through
USER_AGENTS = [
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/121.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:123.0) Gecko/20100101 Firefox/123.0",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 14_3_1) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.3.1 Safari/605.1.15",
]


def random_user_agent() -> str:
    return random.choice(USER_AGENTS)


async def human_delay(min_ms: int = 300, max_ms: int = 1200):
    """Randomised delay to mimic human interaction speed."""
    await asyncio.sleep(random.uniform(min_ms / 1000, max_ms / 1000))


async def human_type(page: Page, selector: str, text: str):
    """Type text character-by-character with random delays."""
    await page.click(selector)
    await human_delay(100, 300)
    for char in text:
        await page.keyboard.type(char)
        await asyncio.sleep(random.uniform(0.04, 0.12))


class RetailerBase(ABC):
    """
    Abstract base class for all retailer automation modules.
    Subclasses implement search() and place_order().
    """

    name: str = "unknown"
    base_url: str = ""

    def __init__(self, context: BrowserContext):
        self.context = context
        self.logger = logging.getLogger(f"dynk.retailer.{self.name}")

    async def new_page(self) -> Page:
        page = await self.context.new_page()
        # Mask automation fingerprints
        await page.add_init_script("""
            Object.defineProperty(navigator, 'webdriver', { get: () => undefined });
            Object.defineProperty(navigator, 'plugins', { get: () => [1,2,3,4,5] });
            Object.defineProperty(navigator, 'languages', { get: () => ['en-US', 'en'] });
            window.chrome = { runtime: {} };
        """)
        return page

    async def safe_goto(self, page: Page, url: str, timeout: int = 30000) -> bool:
        """Navigate with retry logic."""
        for attempt in range(3):
            try:
                await page.goto(url, timeout=timeout, wait_until="domcontentloaded")
                return True
            except Exception as e:
                self.logger.warning(f"Navigation attempt {attempt+1} failed for {url}: {e}")
                if attempt < 2:
                    await human_delay(1000, 3000)
        return False

    async def is_blocked(self, page: Page) -> bool:
        """Detect common bot-block pages."""
        title = (await page.title()).lower()
        url = page.url.lower()
        blocked_signals = [
            "robot", "captcha", "access denied", "automated", "unusual traffic",
            "verify you are human", "security check", "blocked"
        ]
        return any(s in title or s in url for s in blocked_signals)

    @abstractmethod
    async def search(self, query: str, max_results: int = 3) -> list[dict]:
        """
        Search for products/services.
        Must return a list of result dicts with at minimum:
          name, price, retailer, url, delivery, rating, pros, cons, badge
        """
        ...

    @abstractmethod
    async def place_order(self, product: dict, payment: dict, address: dict) -> dict:
        """
        Complete a purchase.
        Must return: { success: bool, order_id: str, message: str, ... }
        """
        ...

    async def login(self, page: Page, email: str, password: str) -> bool:
        """Override in subclass if login is supported."""
        return False

    async def create_account(self, page: Page, email: str, password: str,
                              name: str = "J Smith") -> bool:
        """Override in subclass to support account creation."""
        return False
