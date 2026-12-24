"""Wyciaganie ceny z HTML - czyste funkcje, bez sieci.

Kolejnosc zrodel w extract_price():
1. dane strukturalne (JSON-LD schema.org, <meta product:price:amount>, itemprop="price") -
   sklepy przygotowuja je dla wyszukiwarek, wiec sa najpewniejsze,
2. heurystyka regex na tekscie strony - zapas dla sklepow bez danych strukturalnych.
"""
import html as html_lib
import json
import re
from html.parser import HTMLParser

# ---------- tekst -> liczba ----------

_SPACES = "\u0020\u00a0\u202f\u2009"  # spacja, twarda spacja (&nbsp;), waskie spacje
_NUMBER = re.compile(
    rf"(?<![\w.,])"
    rf"(?:\d{{1,3}}(?:[{_SPACES}.,]\d{{3}})+(?:[.,]\d{{1,2}})?"  # z separatorem tysiecy: 1 299,00 / 1.299,00 / 1,299.00
    rf"|\d+(?:[.,]\d{{1,2}})?)"  # bez separatora: 1299 / 199,99 / 9.99
)
_CURRENCY = r"(?:zł|zl|pln|eur|€|usd|\$|gbp|£)"
_CURRENCY_AFTER = re.compile(rf"\s*{_CURRENCY}", re.IGNORECASE)


def _normalize_number(token: str) -> float:
    token = re.sub(f"[{_SPACES}]", "", token)
    if "," in token and "." in token:
        decimal = "," if token.rfind(",") > token.rfind(".") else "."
        thousands = "." if decimal == "," else ","
        token = token.replace(thousands, "").replace(decimal, ".")
    elif "," in token or "." in token:
        sep = "," if "," in token else "."
        integer, _, fraction = token.rpartition(sep)
        if token.count(sep) == 1 and len(fraction) <= 2:
            token = integer + "." + fraction  # 199,99 -> 199.99
        else:
            token = token.replace(sep, "")  # 1.299 / 1,299,000 -> separator tysiecy
    return float(token)


def _followed_by_letter(text: str, end: int) -> bool:
    """'12a' to nie cena (kod produktu), ale '49,99zł' juz tak."""
    if end >= len(text) or not text[end].isalpha():
        return False
    return not _CURRENCY_AFTER.match(text, end)


def parse_price(text: str | None) -> float | None:
    """Pierwsza liczba w tekscie wygladajaca na cene (> 0), np. '1 299,00 zł' -> 1299.0."""
    if not text:
        return None
    for match in _NUMBER.finditer(text):
        if _followed_by_letter(text, match.end()):
            continue
        value = _normalize_number(match.group(0))
        if value > 0:
            return value
    return None


# ---------- dane strukturalne ----------

_META_PRICE_PROPERTIES = {"product:price:amount", "og:price:amount"}


class _StructuredDataParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.json_ld: list[str] = []
        self.meta_prices: list[str] = []
        self.itemprop_prices: list[str] = []
        self._in_json_ld = False
        self._itemprop_tag: str | None = None
        self._itemprop_text: list[str] = []

    def handle_starttag(self, tag, attrs):
        a = {k.lower(): (v or "") for k, v in attrs}
        if tag == "script" and a.get("type", "").lower() == "application/ld+json":
            self._in_json_ld = True
            self.json_ld.append("")
        elif tag == "meta" and (a.get("property") or a.get("name", "")).lower() in _META_PRICE_PROPERTIES:
            self.meta_prices.append(a.get("content", ""))
        if a.get("itemprop", "").lower() == "price":
            if a.get("content"):
                self.itemprop_prices.append(a["content"])
            elif tag != "meta":
                self._itemprop_tag, self._itemprop_text = tag, []

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)

    def handle_endtag(self, tag):
        if tag == "script":
            self._in_json_ld = False
        if self._itemprop_tag == tag:
            self.itemprop_prices.append("".join(self._itemprop_text))
            self._itemprop_tag = None

    def handle_data(self, data):
        if self._in_json_ld:
            self.json_ld[-1] += data
        if self._itemprop_tag:
            self._itemprop_text.append(data)


def _price_value(value) -> float | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value) if value > 0 else None
    if isinstance(value, str):
        return parse_price(value)
    return None


def _types(node: dict) -> set[str]:
    t = node.get("@type", [])
    return {str(x).lower() for x in (t if isinstance(t, list) else [t])}


def _find_offer_price(node) -> float | None:
    """Przeszukuje JSON-LD w kolejnosci dokumentu: Offer.price, AggregateOffer.lowPrice."""
    if isinstance(node, list):
        for item in node:
            if (price := _find_offer_price(item)) is not None:
                return price
        return None
    if not isinstance(node, dict):
        return None

    types = _types(node)
    if "offer" in types and (price := _price_value(node.get("price"))) is not None:
        return price
    if "aggregateoffer" in types:
        for key in ("lowPrice", "price"):
            if (price := _price_value(node.get(key))) is not None:
                return price
    for key in ("offers", "@graph", "mainEntity", "itemListElement"):
        if key in node and (price := _find_offer_price(node[key])) is not None:
            return price
    return None


def extract_structured_price(html: str | None) -> float | None:
    if not html:
        return None
    parser = _StructuredDataParser()
    try:
        parser.feed(html)
        parser.close()
    except Exception:
        return None

    for raw in parser.json_ld:
        try:
            data = json.loads(raw)
        except ValueError:
            continue  # zepsuty JSON-LD sie zdarza - probujemy dalej
        if (price := _find_offer_price(data)) is not None:
            return price

    for raw in parser.meta_prices + parser.itemprop_prices:
        if (price := parse_price(raw)) is not None:
            return price
    return None


# ---------- heurystyka regex ----------

PRICE_KEYWORDS = [
    "price", "final-price", "sale", "sale-price", "discount", "discounted", "deal", "promo", "promotion",
    "current-price", "low-price", "best-price", "value", "amount", "cost", "cena", "promocja", "kwota",
]

# Ceny, ktorych NIE chcemy: przekreslona stara cena, "najnizsza cena z 30 dni" (Omnibus), progi dostawy.
_BAD_CONTEXT = [
    "old-price", "price--old", "price-old", "regular-price", "was-price", "compare-at", "compare_at",
    "line-through", "<del", "<s>", "<s ", "<strike",
    "najniższa cena", "najnizsza cena", "lowest price", "omnibus", "z 30 dni", "30 dni",
    "dostawa od", "darmowa dostawa", "free shipping", "wysyłka od", "do darmowej",
]

_NOISE = re.compile(r"<script\b.*?</script\s*>|<style\b.*?</style\s*>|<!--.*?-->", re.IGNORECASE | re.DOTALL)
_TAG = re.compile(r"<[^>]*>")
_CURRENCY_BEFORE = re.compile(rf"{_CURRENCY}\s*$", re.IGNORECASE)

_KEYWORD_WINDOW = 150  # ile znakow przed cena szukamy slow typu "price"/"cena" (razem z klasami CSS)
_BAD_WINDOW = 100  # ile znakow przed cena szukamy "zlego kontekstu" (ale nie dalej niz poprzednia cena)


def extract_price_regex_heuristic(html: str | None) -> float | None:
    """Wybiera najbardziej prawdopodobna cene sposrod WSZYSTKICH liczb w tekscie strony.

    Punkty: waluta obok liczby (+3), slowo kluczowe przed liczba (+2), grosze (+1).
    Liczba bez waluty i bez slowa kluczowego odpada. Remis -> pierwsza w dokumencie.
    """
    if not html:
        return None
    text = html_lib.unescape(_NOISE.sub(" ", html))
    tag_spans = [m.span() for m in _TAG.finditer(text)]

    def inside_tag(pos: int) -> bool:
        return any(start <= pos < end for start, end in tag_spans)

    best: tuple[int, float] | None = None
    previous_end = 0
    for match in _NUMBER.finditer(text):
        start, end = match.span()
        if inside_tag(start) or _followed_by_letter(text, end):
            continue
        value = _normalize_number(match.group(0))
        if value <= 0:
            continue

        has_currency = bool(_CURRENCY_AFTER.match(text, end)) or bool(_CURRENCY_BEFORE.search(text[:start]))
        bad_context = text[max(previous_end, start - _BAD_WINDOW):start].lower()
        if has_currency:
            # "zly kontekst" (np. Omnibus) dotyczy tylko najblizszej ceny - nastepna cena zaczyna nowe okno.
            # Liczby bez waluty ("30" w "z 30 dni") okna nie przesuwaja.
            previous_end = end
        if any(marker in bad_context for marker in _BAD_CONTEXT):
            continue

        context = text[max(0, start - _KEYWORD_WINDOW):start].lower()
        has_keyword = any(keyword in context for keyword in PRICE_KEYWORDS)
        if not (has_currency or has_keyword):
            continue

        score = 3 * has_currency + 2 * has_keyword + ("," in match.group(0)[-3:] or "." in match.group(0)[-3:])
        if best is None or score > best[0]:
            best = (score, value)

    return best[1] if best else None


def extract_price(html: str | None) -> float | None:
    """Dane strukturalne, a jesli ich brak - heurystyka regex."""
    return extract_structured_price(html) or extract_price_regex_heuristic(html)
