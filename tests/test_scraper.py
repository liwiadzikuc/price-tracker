"""Testy logiki parsowania cen - bez sieci, bez OpenAI, bez przegladarki."""
from types import SimpleNamespace

import pytest

import app.scraper as scraper


# ---------- extract_price_regex_heuristic ----------

@pytest.mark.parametrize(
    "html, expected",
    [
        ('<span class="price">199,99 zł</span>', 199.99),
        ("<span>Cena: 19.99 PLN</span>", 19.99),
        ('<div class="final-price">5,00 EUR</div>', 5.0),
        ("<p>Wersja 1.20</p>", None),  # brak slowa kluczowego / waluty w poblizu
        ("brak ceny", None),
        ("", None),
        (None, None),
    ],
)
def test_regex_heuristic(html, expected):
    assert scraper.extract_price_regex_heuristic(html) == expected


@pytest.mark.xfail(strict=True, reason="BUG: separator tysiecy '1 299,00' -> parser zwraca 299.0")
def test_regex_heuristic_thousands_separator():
    assert scraper.extract_price_regex_heuristic('<div class="cena">1 299,00 zł</div>') == 1299.0


@pytest.mark.xfail(strict=True, reason="BUG: bierze pierwsza liczbe x.xx w HTML, nawet z CSS")
def test_regex_heuristic_ignores_numbers_in_css():
    html = '<style>.a{opacity:0.50}</style><span class="price">49,99 zł</span>'
    assert scraper.extract_price_regex_heuristic(html) == 49.99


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

    class FakeOpenAI:
        def __init__(self, *a, **kw):
            self.chat = SimpleNamespace(completions=SimpleNamespace(create=self._create))

        def _create(self, **kwargs):
            calls.append(kwargs)
            msg = SimpleNamespace(content=answer)
            return SimpleNamespace(choices=[SimpleNamespace(message=msg)])

    monkeypatch.setattr(scraper, "OpenAI", FakeOpenAI)
    return calls


@pytest.mark.parametrize("answer, expected", [("199.99", 199.99), ("1299,00", 1299.0), ("brak", None)])
def test_ai_parses_model_answer(monkeypatch, answer, expected):
    _fake_openai(monkeypatch, answer)
    assert scraper.scrape_price_ai("<span class='price'>...</span>") == expected


def test_ai_skipped_for_empty_fragment(monkeypatch):
    calls = _fake_openai(monkeypatch, "10.00")
    assert scraper.scrape_price_ai("") is None
    assert calls == []


@pytest.mark.xfail(strict=True, reason="BUG: regex na odpowiedz AI wymaga 2-4 cyfr przed kropka")
def test_ai_parses_single_digit_price(monkeypatch):
    _fake_openai(monkeypatch, "9.99")
    assert scraper.scrape_price_ai("<span class='price'>9,99</span>") == 9.99


def test_ai_returns_none_on_api_error(monkeypatch):
    class Boom:
        def __init__(self, *a, **kw):
            raise RuntimeError("brak sieci")

    monkeypatch.setattr(scraper, "OpenAI", Boom)
    assert scraper.scrape_price_ai("<span class='price'>1</span>") is None


# ---------- scrape_price_async: kolejnosc fallbackow ----------

@pytest.fixture
def pipeline(monkeypatch):
    """Podmienia wszystkie zrodla; kazde zwraca to, co ustawimy w state."""
    state = SimpleNamespace(html=None, ai=None, selenium=None, called=[])

    async def fake_html(url):
        state.called.append("html")
        return state.html

    def fake_ai(fragment):
        state.called.append("ai")
        return state.ai

    def fake_selenium(url):
        state.called.append("selenium")
        return state.selenium

    monkeypatch.setattr(scraper, "scrape_raw_html", fake_html)
    monkeypatch.setattr(scraper, "scrape_price_ai", fake_ai)
    monkeypatch.setattr(scraper, "scrape_price_selenium", fake_selenium)
    return state


def test_pipeline_regex_hit_skips_ai_and_selenium(pipeline):
    pipeline.html = '<span class="price">49,99 zł</span>'
    assert scraper.scrape_price("https://x") == 49.99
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
