"""Ostatni fallback scrapera: prawdziwa przegladarka (strony renderowane JS-em, Cloudflare).

Funkcja jest synchroniczna i blokujaca (Selenium nie ma API async) - kod async wywoluje ja
przez asyncio.to_thread, zeby nie blokowac petli zdarzen serwera.
"""

import asyncio
import logging
import random
import threading

import undetected_chromedriver as uc
from selenium.common.exceptions import TimeoutException
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import WebDriverWait

from app.integrations.scraper.parsing import extract_price, parse_price
from app.integrations.scraper.url_safety import UnsafeUrlError, check_url

logger = logging.getLogger(__name__)

USER_AGENTS = [
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/123.0.0.0 Safari/537.36",
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64; rv:124.0) Gecko/20100101 Firefox/124.0",
]

# Chrome zjada kilkaset MB RAM-u - wiecej niz MAX_BROWSERS naraz czeka w kolejce
MAX_BROWSERS = 2
_browser_slots = threading.BoundedSemaphore(MAX_BROWSERS)

# co ile sekund sprawdzamy, czy cena juz sie pojawila na stronie
POLL_SECONDS = 0.5

EOBUWIE_PRICE_SELECTOR = "[data-test-id='final-price']"


def scrape_price_selenium(
    url: str,
    *,
    headless: bool = True,
    timeout: float = 20.0,
    browser_path: str | None = None,
    driver_path: str | None = None,
) -> float | None:
    with _browser_slots:
        return _scrape(url, headless, timeout, browser_path, driver_path)


def _scrape(url: str, headless: bool, timeout: float, browser_path: str | None, driver_path: str | None) -> float | None:
    logger.info("Selenium start: %s (headless=%s)", url, headless)
    driver = None
    try:
        driver = uc.Chrome(
            options=_chrome_options(),
            headless=headless,
            browser_executable_path=browser_path,
            driver_executable_path=driver_path,
        )
        driver.set_page_load_timeout(timeout)
        try:
            driver.get(url)
        except TimeoutException:
            # strona laduje sie za dlugo (np. reklamy) - cena moze juz byc w tym, co sie zaladowalo
            logger.info("Selenium: page load timeout, reading what has loaded")

        _ensure_public(driver.current_url)

        # zamiast stalego sleep: sprawdzamy co POLL_SECONDS, konczymy jak tylko cena jest
        # (JS dorenderowal strone / Cloudflare przepuscil), a po `timeout` sie poddajemy
        price = WebDriverWait(driver, timeout, poll_frequency=POLL_SECONDS).until(lambda d: _read_price(d, url))
        logger.info("Selenium: price %s", price)
        return price
    except TimeoutException:
        logger.warning("Selenium: no price found within %ss: %s", timeout, url)
        return None
    except UnsafeUrlError as e:
        logger.warning("Selenium: redirected to unsafe URL from %s: %s", url, e)
        return None
    except Exception:
        logger.exception("Selenium error: %s", url)
        return None
    finally:
        if driver is not None:
            try:
                driver.quit()
            except Exception:
                logger.warning("Selenium: driver.quit() failed", exc_info=True)


def _ensure_public(url: str) -> None:
    asyncio.run(check_url(url))


def _chrome_options() -> Options:
    options = Options()
    options.add_argument("--disable-blink-features=AutomationControlled")
    options.add_argument("--disable-gpu")
    options.add_argument("--no-sandbox")
    options.add_argument("--disable-dev-shm-usage")  # w kontenerze /dev/shm jest malutki
    options.add_argument("--window-size=1920,1080")  # headless tez renderuje jak desktop, nie jak mobile
    options.add_argument(f"--user-agent={random.choice(USER_AGENTS)}")
    return options


def _read_price(driver, url: str) -> float | None:
    """Jedna proba odczytu ceny z aktualnego stanu strony; None = jeszcze nie ma, sprobuj za chwile."""
    if "eobuwie" in url:
        # eobuwie: cena koncowa w dedykowanym elemencie (w HTML jest tez cena przed obnizka)
        for element in driver.find_elements(By.CSS_SELECTOR, EOBUWIE_PRICE_SELECTOR):
            price = parse_price(element.text)
            if price is not None:
                return price
    return extract_price(driver.page_source)  # dane strukturalne + heurystyka
