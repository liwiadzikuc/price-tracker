import asyncio
import threading
import time
from types import SimpleNamespace

import pytest

import app.integrations.scraper.pipeline as scraper


# Wyciaganie ceny z HTML (dane strukturalne, heurystyka, parse_price) testuje tests/test_price_parsing.py


# ---------- extract_price_fragments ----------

def test_fragments_keep_only_price_lines():
    html = "<html>\n<h1>Buty</h1>\n<span class='price'>99,00</span>\n<p>Opis</p>\n<b>Cena: 10</b>"
    fragment = scraper.extract_price_fragments(html)
    assert fragment == "<span class='price'>99,00</span>\n<b>cena: 10</b>"


def test_fragments_limited_to_5000_chars():
    html = "\n".join(["<span class='price'>1,00</span>"] * 1000)
    assert len(scraper.extract_price_fragments(html)) == 5000


def test_fragments_empty():
    assert scraper.extract_price_fragments("") == ""
    assert scraper.extract_price_fragments(None) == ""


# ---------- scrape_price_ai (OpenAI zamockowane) ----------

def _fake_openai(monkeypatch, answer):
    calls = []

    class FakeAsyncOpenAI:
        def __init__(self, *a, **kw):
            self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))

        async def _create(self, **kwargs):
            calls.append(kwargs)
            msg = SimpleNamespace(content=answer)
            return SimpleNamespace(choices=[SimpleNamespace(message=msg)])

    monkeypatch.setattr(scraper, "AsyncOpenAI", FakeAsyncOpenAI)
    return calls


@pytest.mark.parametrize("answer, expected", [("199.99", 199.99), ("1299,00", 1299.0), ("brak", None)])
def test_ai_parses_model_answer(monkeypatch, answer, expected):
    _fake_openai(monkeypatch, answer)
    assert asyncio.run(scraper.scrape_price_ai("<span class='price'>...</span>")) == expected


def test_ai_skipped_for_empty_fragment(monkeypatch):
    calls = _fake_openai(monkeypatch, "10.00")
    assert asyncio.run(scraper.scrape_price_ai("")) is None
    assert calls == []


def test_ai_parses_single_digit_price(monkeypatch):
    _fake_openai(monkeypatch, "9.99")
    assert asyncio.run(scraper.scrape_price_ai("<span class='price'>9,99</span>")) == 9.99


def test_ai_returns_none_on_api_error(monkeypatch):
    class Boom:
        def __init__(self, *a, **kw):
            raise RuntimeError("brak sieci")

    monkeypatch.setattr(scraper, "AsyncOpenAI", Boom)
    assert asyncio.run(scraper.scrape_price_ai("<span class='price'>1</span>")) is None


# ---------- scrape_price_async: kolejnosc fallbackow ----------

@pytest.fixture
def pipeline(monkeypatch):
    """Podmienia wszystkie zrodla; kazde zwraca to, co ustawimy w state."""
    state = SimpleNamespace(html=None, ai=None, selenium=None, called=[], selenium_kwargs=None, selenium_thread=None)

    async def fake_html(url):
        state.called.append("html")
        return state.html

    async def fake_ai(fragment, api_key=None):
        state.called.append("ai")
        return state.ai

    def fake_selenium(url, **kwargs):
        state.called.append("selenium")
        state.selenium_kwargs = kwargs
        state.selenium_thread = threading.get_ident()
        return state.selenium

    monkeypatch.setattr(scraper, "scrape_raw_html", fake_html)
    monkeypatch.setattr(scraper, "scrape_price_ai", fake_ai)
    monkeypatch.setattr(scraper, "scrape_price_selenium", fake_selenium)
    return state


def test_pipeline_regex_hit_skips_ai_and_selenium(pipeline):
    pipeline.html = '<span class="price">49,99 zł</span>'
    assert scraper.scrape_price("https://x") == 49.99
    assert pipeline.called == ["html"]


def test_pipeline_structured_data_skips_ai_and_selenium(pipeline):
    pipeline.html = '<meta property="product:price:amount" content="1299.00"><p>bez ceny w tekscie</p>'
    assert scraper.scrape_price("https://x") == 1299.0
    assert pipeline.called == ["html"]


def test_pipeline_falls_back_to_ai(pipeline):
    pipeline.html = "<span class='price'>cos dziwnego</span>"
    pipeline.ai = 12.5
    assert scraper.scrape_price("https://x") == 12.5
    assert pipeline.called == ["html", "ai"]


def test_pipeline_falls_back_to_selenium(pipeline):
    pipeline.html = "<p>nic</p>"
    pipeline.selenium = 7.77
    assert scraper.scrape_price("https://x") == 7.77
    assert pipeline.called == ["html", "ai", "selenium"]


def test_pipeline_no_html_goes_straight_to_selenium(pipeline):
    pipeline.html = None
    pipeline.selenium = None
    assert scraper.scrape_price("https://x") is None
    assert pipeline.called == ["html", "selenium"]


def test_pipeline_runs_selenium_off_the_event_loop_thread(pipeline):
    pipeline.html = None
    pipeline.selenium = 5.0

    async def run():
        loop_thread = threading.get_ident()
        price = await scraper.scrape_price_async("https://x")
        return loop_thread, price

    loop_thread, price = asyncio.run(run())
    assert price == 5.0
    assert pipeline.selenium_thread != loop_thread


def test_pipeline_passes_headless_and_timeout_to_selenium(pipeline):
    pipeline.html = None
    asyncio.run(scraper.scrape_price_async("https://x", headless=False, timeout=3.0))
    assert pipeline.selenium_kwargs == {"headless": False, "timeout": 3.0}


def test_slow_selenium_does_not_block_other_requests(monkeypatch, pipeline):
    """Regresja #7: gdy przegladarka mieli strone, serwer dalej odpowiada innym zadaniom."""
    def slow_selenium(url, **kwargs):
        time.sleep(0.5)  # prawdziwe Selenium: kilka-kilkanascie sekund blokujacego kodu
        return 1.0

    monkeypatch.setattr(scraper, "scrape_price_selenium", slow_selenium)

    async def run():
        ticks = 0

        async def heartbeat():  # symuluje inne requesty obslugiwane w tym czasie
            nonlocal ticks
            while True:
                await asyncio.sleep(0.02)
                ticks += 1

        beat = asyncio.create_task(heartbeat())
        price = await scraper.scrape_price_async("https://x")
        beat.cancel()
        return price, ticks

    price, ticks = asyncio.run(run())
    assert price == 1.0
    assert ticks >= 10  # gdyby petla stala, bylby co najwyzej 1


def test_default_scraper_passes_settings_to_pipeline(monkeypatch):
    import app.integrations.scraper as scraper_pkg

    seen = {}

    async def fake_pipeline(url, api_key=None, **kwargs):
        seen.update(url=url, api_key=api_key, **kwargs)
        return 1.0

    monkeypatch.setattr(scraper_pkg, "scrape_price_async", fake_pipeline)
    s = scraper_pkg.DefaultPriceScraper("key", headless=True, timeout=7.0)
    assert asyncio.run(s.get_price("https://x")) == 1.0
    assert seen == {"url": "https://x", "api_key": "key", "headless": True, "timeout": 7.0}
