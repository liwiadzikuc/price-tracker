from typing import Protocol

from app.integrations.scraper.pipeline import scrape_price_async


class PriceScraper(Protocol):
    async def get_price(self, url: str) -> float | None: ...


class DefaultPriceScraper:
    """Regex -> AI (OpenAI) -> przegladarka (Selenium, domyslnie headless)."""

    def __init__(
        self,
        openai_api_key: str | None,
        *,
        headless: bool = True,
        timeout: float = 20.0,
        browser_path: str | None = None,
        driver_path: str | None = None,
    ):
        self.openai_api_key = openai_api_key
        self.headless = headless
        self.timeout = timeout
        self.browser_path = browser_path
        self.driver_path = driver_path

    async def get_price(self, url: str) -> float | None:
        return await scrape_price_async(
            url,
            self.openai_api_key,
            headless=self.headless,
            timeout=self.timeout,
            browser_path=self.browser_path,
            driver_path=self.driver_path,
        )
