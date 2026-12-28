import asyncio
from types import SimpleNamespace

import httpx
import pytest

import app.integrations.scraper.browser as browser
import app.integrations.scraper.pipeline as pipeline
from app.integrations.scraper.url_safety import MAX_REDIRECTS, UnsafeUrlError, check_url, fetch_public
from tests.conftest import PUBLIC_IP

INTERNAL_URLS = [
    "http://localhost/admin",
    "http://LOCALHOST/",
    "http://127.0.0.1/",
    "http://127.1/",
    "http://2130706433/",
    "http://0x7f.0.0.1/",
    "http://0.0.0.0/",
    "http://[::1]/",
    "http://[::ffff:127.0.0.1]/",
    "http://10.0.0.5/",
    "http://172.16.0.1/",
    "http://192.168.1.1/router",
    "http://169.254.169.254/latest/meta-data/",
    "http://100.64.0.1/",
    "http://[fd00::1]/",
    "http://printer.local/",
    "http://db.internal/",
]


def run(coro):
    return asyncio.run(coro)


# ---------- check_url ----------

@pytest.mark.parametrize("url", INTERNAL_URLS)
def test_internal_addresses_blocked(url):
    with pytest.raises(UnsafeUrlError):
        run(check_url(url))


@pytest.mark.parametrize(
    "url",
    [
        "ftp://example.com/",
        "file:///etc/passwd",
        "gopher://example.com/",
        "https://example.com:5432/",
        "http://example.com:22/",
        "https://user:pass@example.com/",
        "https:///sciezka",
        "https://example.com:99999/",
    ],
)
def test_bad_scheme_port_or_credentials_blocked(url):
    with pytest.raises(UnsafeUrlError):
        run(check_url(url))


def test_public_domain_allowed(fake_dns):
    target = run(check_url("https://sklep.example/p/1?kolor=czarny"))
    assert str(target.ip) == PUBLIC_IP
    assert target.host == "sklep.example"
    assert target.port == 443
    assert fake_dns.queries == ["sklep.example"]


def test_explicit_standard_port_allowed():
    assert run(check_url("http://sklep.example:80/")).port == 80


def test_domain_pointing_to_private_ip_blocked(fake_dns):
    """Najwazniejszy przypadek: zwykla nazwa w URL, ale DNS wskazuje na siec wewnetrzna."""
    fake_dns.records["127.0.0.1.nip.example"] = ["127.0.0.1"]
    with pytest.raises(UnsafeUrlError, match="non-public"):
        run(check_url("https://127.0.0.1.nip.example/"))


def test_domain_with_one_private_record_blocked(fake_dns):
    # klient moglby wybrac ktorykolwiek adres - wszystkie musza byc publiczne
    fake_dns.records["mieszany.example"] = [PUBLIC_IP, "10.0.0.1"]
    with pytest.raises(UnsafeUrlError):
        run(check_url("https://mieszany.example/"))


def test_unresolvable_domain_blocked(monkeypatch):
    import app.integrations.scraper.url_safety as url_safety

    async def no_dns(host, port):
        raise OSError("getaddrinfo failed")

    monkeypatch.setattr(url_safety, "_resolve", no_dns)
    with pytest.raises(UnsafeUrlError, match="Cannot resolve"):
        run(check_url("https://nie-istnieje.example/"))


# ---------- fetch_public: polaczenie po sprawdzonym IP i przekierowania ----------

def _fetch(url, handler):
    return run(
        fetch_public(url, headers={"User-Agent": "test"}, timeout=5, verify=True, transport=httpx.MockTransport(handler))
    )


def test_request_goes_to_checked_ip_with_original_host(fake_dns):
    """DNS rebinding: laczymy sie z IP, ktore sprawdzilismy - drugiego zapytania DNS nie ma."""
    seen = []

    def handler(request):
        seen.append(request)
        return httpx.Response(200, text="ok")

    res = _fetch("https://sklep.example/p/1?x=1", handler)

    assert res.text == "ok"
    request = seen[0]
    assert request.url.host == PUBLIC_IP
    assert request.url.path == "/p/1"
    assert request.url.query == b"x=1"
    assert request.headers["Host"] == "sklep.example"
    assert request.extensions["sni_hostname"] == "sklep.example"  # certyfikat sprawdzany dla domeny
    assert fake_dns.queries == ["sklep.example"]


def test_redirect_to_internal_address_blocked(fake_dns):
    def handler(request):
        return httpx.Response(302, headers={"Location": "http://169.254.169.254/latest/meta-data/"})

    with pytest.raises(UnsafeUrlError):
        _fetch("https://sklep.example/", handler)


def test_redirect_to_domain_resolving_internally_blocked(fake_dns):
    fake_dns.records["wewnetrzny.example"] = ["192.168.0.10"]
    calls = []

    def handler(request):
        calls.append(request.headers["Host"])
        return httpx.Response(301, headers={"Location": "https://wewnetrzny.example/admin"})

    with pytest.raises(UnsafeUrlError):
        _fetch("https://sklep.example/", handler)
    assert calls == ["sklep.example"]  # do wewnetrznego hosta nie poszlo zadne zadanie


def test_public_redirects_are_followed_and_checked_each_time(fake_dns):
    fake_dns.records["cdn.example"] = ["93.184.216.35"]

    def handler(request):
        if request.headers["Host"] == "sklep.example":
            return httpx.Response(302, headers={"Location": "/nowy-adres"}) if request.url.path == "/" else \
                httpx.Response(301, headers={"Location": "https://cdn.example/strona"})
        return httpx.Response(200, text=f"koniec na {request.url.host}")

    res = _fetch("https://sklep.example/", handler)

    assert res.text == "koniec na 93.184.216.35"
    assert fake_dns.queries == ["sklep.example", "sklep.example", "cdn.example"]


def test_too_many_redirects(fake_dns):
    def handler(request):
        return httpx.Response(302, headers={"Location": "/znowu"})

    with pytest.raises(UnsafeUrlError, match="Too many redirects"):
        _fetch("https://sklep.example/", handler)
    assert len(fake_dns.queries) == MAX_REDIRECTS + 1


def test_non_default_port_kept_in_host_header():
    seen = []

    def handler(request):
        seen.append(request)
        return httpx.Response(200)

    _fetch("http://sklep.example:443/", handler)  # http na 443 - nietypowe, ale dozwolone
    assert seen[0].headers["Host"] == "sklep.example:443"


# ---------- pipeline: wewnetrzny adres nie dociera do zadnego zrodla ----------

@pytest.fixture
def sources(monkeypatch):
    called = []

    async def html(url):
        called.append("html")
        return None

    async def ai(fragment, api_key=None):
        called.append("ai")

    def selenium(url, **kwargs):
        called.append("selenium")

    monkeypatch.setattr(pipeline, "scrape_raw_html", html)
    monkeypatch.setattr(pipeline, "scrape_price_ai", ai)
    monkeypatch.setattr(pipeline, "scrape_price_selenium", selenium)
    return called


@pytest.mark.parametrize("url", ["http://localhost:8000/products", "http://192.168.1.1/", "http://169.254.169.254/"])
def test_pipeline_blocks_internal_url_before_any_request(sources, url):
    assert run(pipeline.scrape_price_async(url)) is None
    assert sources == []  # ani httpx, ani AI, ani przegladarka


def test_pipeline_blocks_domain_that_now_resolves_internally(sources, fake_dns):
    """Produkt dodany, gdy domena byla publiczna; potem jej DNS zmieniono na adres wewnetrzny."""
    fake_dns.records["sklep.example"] = ["10.0.0.7"]
    assert run(pipeline.scrape_price_async("https://sklep.example/p/1")) is None
    assert sources == []


def test_pipeline_public_url_still_works(sources):
    run(pipeline.scrape_price_async("https://sklep.example/p/1"))
    assert sources == ["html", "selenium"]


def test_raw_html_returns_none_for_blocked_redirect(monkeypatch):
    async def blocked(*args, **kwargs):
        raise UnsafeUrlError("redirect to internal")

    monkeypatch.setattr(pipeline, "fetch_public", blocked)
    assert run(pipeline.scrape_raw_html("https://sklep.example/")) is None


# ---------- przegladarka: przekierowanie na adres wewnetrzny ----------

def test_browser_ignores_page_after_redirect_to_internal_address(monkeypatch, caplog):
    driver = SimpleNamespace(
        current_url="http://192.168.1.1/admin",
        page_source='<span class="price">49,99 zł</span>',
        quit_called=False,
    )
    driver.set_page_load_timeout = lambda s: None
    driver.get = lambda url: None
    driver.find_elements = lambda *a: []

    def quit():
        driver.quit_called = True

    driver.quit = quit
    monkeypatch.setattr(browser.uc, "Chrome", lambda **kw: driver)

    assert browser.scrape_price_selenium("https://sklep.example/p/1", timeout=1) is None
    assert driver.quit_called
    assert "redirected to unsafe URL" in caplog.text  # None z powodu blokady, a nie innego bledu


# ---------- API: od razu 422 przy dodawaniu produktu ----------

@pytest.mark.parametrize(
    "url",
    [
        "http://localhost:8000/",
        "http://127.0.0.1/",
        "http://2130706433/",
        "http://192.168.1.1/",
        "http://169.254.169.254/latest/meta-data/",
        "http://[::1]/",
        "http://nas.local/",
        "https://sklep.pl:5432/",
        "https://admin:haslo@sklep.pl/",
    ],
)
def test_api_rejects_internal_product_url(client, verified_user, url):
    verified_user()
    res = client.post("/products", json={"name": "X", "url": url, "target_price": 10})
    assert res.status_code == 422, res.text


def test_api_rejects_internal_url_on_update(client, product):
    res = client.put(f"/products/{product['id']}", json={"url": "http://127.0.0.1:5433/"})
    assert res.status_code == 422


def test_api_accepts_normal_shop_url(client, verified_user):
    verified_user()
    res = client.post("/products", json={"name": "X", "url": "https://www.sklep.pl:443/p/1", "target_price": 10})
    assert res.status_code == 200
