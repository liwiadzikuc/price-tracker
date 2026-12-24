"""Wyciaganie ceny z HTML: dane strukturalne, heurystyka regex i zamiana tekstu na liczbe."""
import pytest

from app.integrations.scraper.parsing import (
    extract_price,
    extract_price_regex_heuristic,
    extract_structured_price,
    parse_price,
)

# ---------- parse_price: tekst -> liczba ----------


@pytest.mark.parametrize(
    "text, expected",
    [
        ("199,99", 199.99),
        ("199.99", 199.99),
        ("9,99", 9.99),
        ("9.99", 9.99),
        ("1299", 1299.0),
        ("1 299,00", 1299.0),
        ("1\u00a0299,00", 1299.0),  # twarda spacja (&nbsp;)
        ("1\u202f299,00", 1299.0),  # waska twarda spacja
        ("1.299,00", 1299.0),  # zapis niemiecki / czesc polskich sklepow
        ("1,299.00", 1299.0),  # zapis angielski
        ("12 345 678,90", 12345678.9),
        ("1.299", 1299.0),  # kropka + 3 cyfry = separator tysiecy
        ("1,299", 1299.0),
        ("0,50", 0.5),
        ("1 299,00 zł", 1299.0),
        ("PLN 49.90", 49.9),
        ("€5,00", 5.0),
        ("  89,00\n", 89.0),
    ],
)
def test_parse_price(text, expected):
    assert parse_price(text) == pytest.approx(expected)


@pytest.mark.parametrize("text", ["", None, "brak", "zł", "abc 12a", "0", "0,00"])
def test_parse_price_rejects_non_prices(text):
    assert parse_price(text) is None


# ---------- dane strukturalne ----------

JSON_LD_PRODUCT = """
<html><head>
<script type="application/ld+json">
{"@context": "https://schema.org", "@type": "Product", "name": "Kurtka",
 "offers": {"@type": "Offer", "price": "599.00", "priceCurrency": "PLN"}}
</script>
</head><body><span class="price">1 zł</span></body></html>
"""


def test_json_ld_offer():
    assert extract_structured_price(JSON_LD_PRODUCT) == 599.0


def test_json_ld_offers_list_and_graph():
    html = """<script type="application/ld+json">
    {"@graph": [{"@type": "Organization", "name": "Sklep"},
                {"@type": "Product", "offers": [{"@type": "Offer", "price": 249.5}]}]}
    </script>"""
    assert extract_structured_price(html) == 249.5


def test_json_ld_aggregate_offer_uses_low_price():
    html = """<script type="application/ld+json">
    {"@type": "Product", "offers": {"@type": "AggregateOffer", "lowPrice": "79,90", "highPrice": "99,90"}}
    </script>"""
    assert extract_structured_price(html) == 79.9


def test_json_ld_broken_json_is_ignored():
    html = '<script type="application/ld+json">{"@type": "Product", oops</script><meta itemprop="price" content="10">'
    assert extract_structured_price(html) == 10.0


@pytest.mark.parametrize(
    "html",
    [
        '<meta property="product:price:amount" content="1299.00">',
        '<meta property="og:price:amount" content="1299.00">',
        '<meta content="1299,00" property="product:price:amount" />',
        '<span itemprop="price" content="1299.00">1 299,00 zł</span>',
        '<span itemprop="price">1 299,00 zł</span>',
    ],
)
def test_meta_and_microdata(html):
    assert extract_structured_price(html) == 1299.0


def test_no_structured_data():
    assert extract_structured_price('<span class="price">49,99 zł</span>') is None


# ---------- heurystyka regex ----------


@pytest.mark.parametrize(
    "html, expected",
    [
        ('<span class="price">199,99 zł</span>', 199.99),
        ("<span>Cena: 19.99 PLN</span>", 19.99),
        ('<div class="final-price">5,00 EUR</div>', 5.0),
        ('<div class="cena">1 299,00 zł</div>', 1299.0),
        ('<div class="cena">1&nbsp;299,00&nbsp;zł</div>', 1299.0),
        ('<p class="price">9,99 zł</p>', 9.99),
        ('<p class="price">1299 zł</p>', 1299.0),
        ("<p>Wersja 1.20</p>", None),
        ("brak ceny", None),
        ("", None),
        (None, None),
    ],
)
def test_regex_heuristic(html, expected):
    assert extract_price_regex_heuristic(html) == expected


def test_ignores_numbers_in_css_and_scripts():
    html = """
    <style>.a{opacity:0.50} .b{width:12.50px}</style>
    <script>var price = 1.99; window.dataLayer = {"value": "3.50 zł"};</script>
    <!-- stara cena 10,00 zł -->
    <span class="price">49,99 zł</span>
    """
    assert extract_price_regex_heuristic(html) == 49.99


def test_prefers_price_with_currency_over_bare_number_near_keyword():
    html = '<div class="price-box" data-id="12.34"><span>129,00 zł</span></div>'
    assert extract_price_regex_heuristic(html) == 129.0


def test_skips_crossed_out_old_price():
    html = """
    <div class="product-price">
      <del class="old-price">799,00 zł</del>
      <span class="sale-price">599,00 zł</span>
    </div>"""
    assert extract_price_regex_heuristic(html) == 599.0


def test_skips_omnibus_lowest_price_30_days():
    html = """
    <span class="price">599,00 zł</span>
    <p class="omnibus">Najniższa cena z 30 dni przed obniżką: 549,00 zł</p>"""
    assert extract_price_regex_heuristic(html) == 599.0


def test_omnibus_before_price_is_also_skipped():
    html = """
    <p>Najniższa cena z ostatnich 30 dni: 549,00 zł</p>
    <span class="price">599,00 zł</span>"""
    assert extract_price_regex_heuristic(html) == 599.0


def test_skips_free_shipping_threshold():
    html = """
    <div class="promo-bar">Darmowa dostawa od 200 zł</div>
    <span class="price">89,99 zł</span>"""
    assert extract_price_regex_heuristic(html) == 89.99


# ---------- extract_price: kolejnosc zrodel ----------


def test_structured_data_wins_over_regex():
    assert extract_price(JSON_LD_PRODUCT) == 599.0


def test_falls_back_to_regex():
    assert extract_price('<span class="price">49,99 zł</span>') == 49.99


def test_nothing_found():
    assert extract_price("<p>Strona bez ceny</p>") is None
