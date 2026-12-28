"""Pobieranie ceny: HTML (httpx) -> dane strukturalne/heurystyka -> AI (OpenAI) -> przegladarka (Selenium).

Wszystko tu jest nieblokujace dla petli zdarzen: httpx i OpenAI dzialaja async, a synchroniczne
Selenium idzie do osobnego watku (asyncio.to_thread).
"""

import asyncio
import logging
import random
import ssl

import httpx
import truststore
from openai import AsyncOpenAI

from app.integrations.scraper.browser import scrape_price_selenium
from app.integrations.scraper.parsing import PRICE_KEYWORDS, extract_price, parse_price
from app.integrations.scraper.url_safety import UnsafeUrlError, check_url, fetch_public

logger = logging.getLogger(__name__)

USER_AGENTS = [
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/123.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:124.0) Gecko/20100101 Firefox/124.0",
]

HTTP_TIMEOUT = 15.0
AI_TIMEOUT = 20.0


def _ssl_context() -> ssl.SSLContext:
    # certyfikaty z magazynu systemu zamiast z paczki certifi - dziala tez za antywirusem /
    # proxy firmowym, ktore podmienia certyfikaty HTTPS swoim (na Linuksie: systemowe CA)
    return truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)


async def scrape_raw_html(url: str) -> str | None:
    headers = {"User-Agent": random.choice(USER_AGENTS)}
    try:
        # fetch_public: tylko publiczne adresy, takze po przekierowaniach (ochrona przed SSRF)
        response = await fetch_public(url, headers=headers, timeout=HTTP_TIMEOUT, verify=_ssl_context())
        if response.status_code == 200:
            return response.text
        logger.info("HTTP %s for %s", response.status_code, url)
        return None
    except UnsafeUrlError as e:
        logger.warning("Blocked unsafe URL %s: %s", url, e)
        return None
    except Exception as e:
        logger.warning("HTTP error for %s: %s", url, e)
        return None


def extract_price_fragments(html: str) -> str:
    if not html:
        return ""
    html_lower = html.lower()
    lines = html_lower.splitlines()
    matched = []
    for line in lines:
        if any(keyword in line for keyword in PRICE_KEYWORDS):
            matched.append(line.strip())
    fragment = "\n".join(matched)
    return fragment[:5000]


async def scrape_price_ai(fragment: str, api_key: str | None = None) -> float | None:
    if not fragment:
        return None

    prompt = (
        "Extract the price from the following HTML snippet. "
        "Return only the number (no currency):\n\n"
        f"{fragment}"
    )
    try:
        async with httpx.AsyncClient(verify=_ssl_context()) as http_client:
            client = AsyncOpenAI(api_key=api_key, http_client=http_client, timeout=AI_TIMEOUT)
            response = await client.chat.completions.create(
                model="gpt-4o-mini",
                messages=[{"role": "user", "content": prompt}],
                max_tokens=15,
            )
        return parse_price(response.choices[0].message.content)
    except Exception as e:
        logger.warning("AI scraper error: %s", e)
        return None


async def scrape_price_async(
    url: str,
    api_key: str | None = None,
    *,
    headless: bool = True,
    timeout: float = 20.0,
    browser_path: str | None = None,
    driver_path: str | None = None,
) -> float | None:
    try:
        await check_url(url)
    except UnsafeUrlError as e:
        logger.warning("Blocked unsafe URL %s: %s", url, e)
        return None

    html = await scrape_raw_html(url)

    price = extract_price(html)  # dane strukturalne, potem heurystyka regex
    if price is not None:
        logger.info("Price from HTML: %s (%s)", price, url)
        return price

    if html:
        price = await scrape_price_ai(extract_price_fragments(html), api_key)
        if price is not None:
            logger.info("Price from AI: %s (%s)", price, url)
            return price

    logger.info("HTML and AI failed, falling back to Selenium: %s", url)
    # Selenium blokuje (kilka-kilkanascie sekund) - w osobnym watku, petla zdarzen obsluguje inne zadania
    return await asyncio.to_thread(
        scrape_price_selenium,
        url,
        headless=headless,
        timeout=timeout,
        browser_path=browser_path,
        driver_path=driver_path,
    )


def scrape_price(url: str) -> float | None:
    return asyncio.run(scrape_price_async(url))
