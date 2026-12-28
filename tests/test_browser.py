"""Selenium bez prawdziwej przegladarki: podmieniony uc.Chrome i sterownik."""

import threading
import time

import pytest
from selenium.common.exceptions import TimeoutException

import app.integrations.scraper.browser as browser


class FakeElement:
    def __init__(self, text):
        self.text = text


class FakeDriver:
    """page_source zmienia sie z kazdym odczytem - symuluje strone dorenderowywana JS-em."""

    def __init__(self, pages, elements=None, get_error=None, current_url="https://shop.example/p/1"):
        self.pages = list(pages)
        self.current_url = current_url  # adres, na ktorym przegladarka skonczyla (po przekierowaniach)
        self.elements = elements or []
        self.get_error = get_error
        self.reads = 0
        self.quit_called = False
        self.page_load_timeout = None

    def set_page_load_timeout(self, seconds):
        self.page_load_timeout = seconds

    def get(self, url):
        if self.get_error:
            raise self.get_error

    @property
    def page_source(self):
        page = self.pages[min(self.reads, len(self.pages) - 1)]
        self.reads += 1
        return page

    def find_elements(self, by, selector):
        return self.elements

    def quit(self):
        self.quit_called = True


@pytest.fixture
def chrome(monkeypatch):
    """Podmienia uc.Chrome; zwraca obiekt, w ktorym ustawiamy sterownik i odczytujemy argumenty."""
    state = type("State", (), {})()
    state.driver = FakeDriver(["<p>brak</p>"])
    state.kwargs = None
    state.error = None

    def fake_chrome(**kwargs):
        if state.error:
            raise state.error
        state.kwargs = kwargs
        return state.driver

    monkeypatch.setattr(browser.uc, "Chrome", fake_chrome)
    monkeypatch.setattr(browser, "POLL_SECONDS", 0.01)
    return state


PRICE_PAGE = '<span class="price">249,99 zł</span>'


def test_headless_by_default(chrome):
    chrome.driver = FakeDriver([PRICE_PAGE])
    assert browser.scrape_price_selenium("https://shop") == 249.99
    assert chrome.kwargs["headless"] is True


def test_browser_and_driver_paths_passed_to_chrome(chrome):
    chrome.driver = FakeDriver([PRICE_PAGE])
    browser.scrape_price_selenium("https://shop", browser_path="/usr/bin/chromium", driver_path="/opt/chromedriver")
    assert chrome.kwargs["browser_executable_path"] == "/usr/bin/chromium"
    assert chrome.kwargs["driver_executable_path"] == "/opt/chromedriver"


def test_headless_can_be_disabled(chrome):
    chrome.driver = FakeDriver([PRICE_PAGE])
    browser.scrape_price_selenium("https://shop", headless=False)
    assert chrome.kwargs["headless"] is False


def test_waits_until_price_is_rendered(chrome):
    # pierwsze odczyty: Cloudflare / pusta strona; potem cena
    chrome.driver = FakeDriver(["<p>Checking your browser...</p>", "<div id=app></div>", PRICE_PAGE])
    assert browser.scrape_price_selenium("https://shop", timeout=2) == 249.99
    assert chrome.driver.reads == 3


def test_returns_as_soon_as_price_is_there(chrome):
    chrome.driver = FakeDriver([PRICE_PAGE])
    start = time.monotonic()
    browser.scrape_price_selenium("https://shop", timeout=10)
    assert time.monotonic() - start < 1  # zadnego stalego sleep(5)


def test_gives_up_after_timeout(chrome):
    chrome.driver = FakeDriver(["<p>brak ceny</p>"])
    start = time.monotonic()
    assert browser.scrape_price_selenium("https://shop", timeout=0.2) is None
    assert time.monotonic() - start < 2
    assert chrome.driver.quit_called


def test_page_load_timeout_set_and_partial_page_still_read(chrome):
    chrome.driver = FakeDriver([PRICE_PAGE], get_error=TimeoutException("too slow"))
    assert browser.scrape_price_selenium("https://shop", timeout=3) == 249.99
    assert chrome.driver.page_load_timeout == 3


def test_eobuwie_uses_final_price_element(chrome):
    page = '<span class="price">399,00 zł</span>'  # cena przed obnizka w HTML
    chrome.driver = FakeDriver([page], elements=[FakeElement("299,00 zł")])
    assert browser.scrape_price_selenium("https://www.eobuwie.com.pl/p/but") == 299.0


def test_quits_driver_on_error(chrome):
    chrome.driver = FakeDriver([PRICE_PAGE], get_error=RuntimeError("crash"))
    assert browser.scrape_price_selenium("https://shop") is None
    assert chrome.driver.quit_called


def test_chrome_start_failure_returns_none(chrome):
    chrome.error = RuntimeError("Chrome not installed")
    assert browser.scrape_price_selenium("https://shop") is None


def test_limits_number_of_browsers_at_once(chrome, monkeypatch):
    lock = threading.Lock()
    running = 0
    peak = 0

    def slow_scrape(url, *options):
        nonlocal running, peak
        with lock:
            running += 1
            peak = max(peak, running)
        time.sleep(0.1)
        with lock:
            running -= 1
        return 1.0

    monkeypatch.setattr(browser, "_scrape", slow_scrape)
    threads = [threading.Thread(target=browser.scrape_price_selenium, args=("https://shop",)) for _ in range(6)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert peak == browser.MAX_BROWSERS
