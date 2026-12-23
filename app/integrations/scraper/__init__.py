from typing import Protocol

from app.integrations.scraper.pipeline import scrape_price_async


class PriceScraper(Protocol):
    async def get_price(self, url: str) -> float | None: ...


class DefaultPriceScraper:
    """Regex -> AI (OpenAI) -> przegladarka (Selenium)."""

    def __init__(self, openai_api_key: str | None):
        self.openai_api_key = openai_api_key

    async def get_price(self, url: str) -> float | None:
        return await scrape_price_async(url, self.openai_api_key)
