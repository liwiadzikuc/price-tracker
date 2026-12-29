import os

# Musi byc ustawione PRZED importem aplikacji: app.core.db tworzy silnik bazy przy imporcie.
# Zmienne srodowiskowe maja pierwszenstwo przed .env, wiec testy nigdy nie dotkna bazy z pliku .env.
os.environ["DATABASE_URL"] = "sqlite://"
os.environ["OPENAI_API_KEY"] = "test-key"

from datetime import datetime, timedelta, timezone  # noqa: E402

import ipaddress  # noqa: E402

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import create_engine  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402
from sqlalchemy.pool import StaticPool  # noqa: E402

from app.api.deps import get_auth_throttle, get_client_ip, get_clock, get_mailer, get_scraper  # noqa: E402
from app.core.db import Base, get_db  # noqa: E402
from app.core.net import parse_ip  # noqa: E402
from app.main import app  # noqa: E402
from app.services.rate_limit import AuthThrottle  # noqa: E402


@pytest.fixture
def db_sessionmaker():
    """Swieza baza SQLite w pamieci dla kazdego testu."""
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,  # jedno polaczenie -> ta sama baza w pamieci dla wszystkich sesji
    )
    Base.metadata.create_all(bind=engine)
    yield sessionmaker(autocommit=False, autoflush=False, bind=engine)
    Base.metadata.drop_all(bind=engine)
    engine.dispose()


@pytest.fixture
def db(db_sessionmaker):
    session = db_sessionmaker()
    yield session
    session.close()


@pytest.fixture(autouse=True)
def fast_bcrypt(monkeypatch):
    """Domyslne 12 rund bcrypt to ~0.3 s na hash - w testach wystarcza minimum."""
    import bcrypt

    real_gensalt = bcrypt.gensalt
    monkeypatch.setattr(bcrypt, "gensalt", lambda rounds=4, prefix=b"2b": real_gensalt(rounds, prefix))


@pytest.fixture(autouse=True)
def no_real_smtp(monkeypatch):
    """Zabezpieczenie: zaden test nie moze wyslac prawdziwego maila."""

    def _fail(*args, **kwargs):
        raise AssertionError("Test probowal polaczyc sie z prawdziwym serwerem SMTP")

    monkeypatch.setattr("smtplib.SMTP", _fail)


# ---------- falszywe zaleznosci (podawane przez dependency_overrides) ----------

class FakeMailer:
    """Implementuje EmailSender; zapamietuje maile. deliver=False symuluje awarie SMTP."""

    def __init__(self):
        self.sent = {"verification": [], "alerts": [], "reset": []}
        self.deliver = True

    def send_verification_code(self, recipient_email, code):
        if not self.deliver:
            return False
        self.sent["verification"].append({"email": recipient_email, "code": code})
        return True

    def send_password_reset_code(self, recipient_email, code):
        if not self.deliver:
            return False
        self.sent["reset"].append({"email": recipient_email, "code": code})
        return True

    def send_price_alert(self, recipient_email, product_name, price, target_price, product_url):
        if not self.deliver:
            return False
        self.sent["alerts"].append(
            {
                "email": recipient_email,
                "product_name": product_name,
                "price": price,
                "target_price": target_price,
                "product_url": product_url,
            }
        )
        return True


class FakeScraper:
    """Implementuje PriceScraper. Ustaw .price albo .handler(url) (moze rzucic wyjatek)."""

    def __init__(self):
        self.price = None
        self.handler = None
        self.calls = []

    async def get_price(self, url):
        self.calls.append(url)
        if self.handler:
            return self.handler(url)
        return self.price


class FakeClock:
    """Sterowany czas. Uzycie: clock.advance(minutes=15)."""

    def __init__(self):
        self.now = datetime(2026, 1, 1, 12, 0, tzinfo=timezone.utc)

    def __call__(self):
        return self.now

    def advance(self, **kwargs):
        self.now += timedelta(**kwargs)


@pytest.fixture
def mailer():
    return FakeMailer()


@pytest.fixture
def sent_emails(mailer):
    return mailer.sent


@pytest.fixture
def fake_scraper():
    return FakeScraper()


PUBLIC_IP = "93.184.216.34"


class FakeDns:
    """Zamiast prawdziwego DNS: kazda domena -> publiczne IP, chyba ze ustawisz inaczej w .records."""

    def __init__(self):
        self.records: dict[str, list[str]] = {}
        self.queries: list[str] = []

    async def resolve(self, host, port):
        self.queries.append(host)
        literal = parse_ip(host)
        if literal is not None:
            return [literal]
        return [ipaddress.ip_address(ip) for ip in self.records.get(host, [PUBLIC_IP])]


@pytest.fixture(autouse=True)
def fake_dns(monkeypatch):
    """Ochrona przed SSRF dziala w testach naprawde, tylko bez sieci."""
    import app.integrations.scraper.url_safety as url_safety

    dns = FakeDns()
    monkeypatch.setattr(url_safety, "_resolve", dns.resolve)
    return dns


@pytest.fixture
def throttle():
    return AuthThrottle()


class ClientIp:

    def __init__(self):
        self.value = "203.0.113.1"


@pytest.fixture
def client_ip():
    return ClientIp()


@pytest.fixture
def clock():
    return FakeClock()


@pytest.fixture
def client(db_sessionmaker, mailer, fake_scraper, clock, throttle, client_ip):
    def override_get_db():
        session = db_sessionmaker()
        try:
            yield session
        finally:
            session.close()

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_mailer] = lambda: mailer
    app.dependency_overrides[get_scraper] = lambda: fake_scraper
    app.dependency_overrides[get_clock] = lambda: clock
    app.dependency_overrides[get_auth_throttle] = lambda: throttle
    app.dependency_overrides[get_client_ip] = lambda: client_ip.value
    # Bez "with TestClient(...)" -> nie odpala sie lifespan, czyli APScheduler nie startuje.
    yield TestClient(app)
    app.dependency_overrides.clear()


# ---------- helpery ----------

PASSWORD = "Sekret123!"


@pytest.fixture
def register_user(client, sent_emails):
    def _register(email="jan@example.com", password=PASSWORD):
        res = client.post("/register", json={"email": email, "password": password})
        assert res.status_code == 200, res.text
        return sent_emails["verification"][-1]["code"]

    return _register


def auth(user: dict) -> dict:
    """Naglowek Authorization dla uzytkownika zwroconego przez verified_user."""
    return {"Authorization": f"Bearer {user['access_token']}"}


@pytest.fixture
def verified_user(client, register_user):
    """Zarejestrowany, zweryfikowany i ZALOGOWANY uzytkownik; zwraca dict z /login.

    Token trafia do domyslnych naglowkow klienta - kolejne zapytania ida jako ten uzytkownik
    (ostatni zalogowany). Zeby wyslac zapytanie jako ktos inny: headers=auth(inny_user).
    """

    def _make(email="jan@example.com", password=PASSWORD):
        code = register_user(email, password)
        assert client.post("/verify", json={"email": email, "code": code, "password": password}).status_code == 200
        res = client.post("/login", json={"email": email, "password": password})
        assert res.status_code == 200, res.text
        user = res.json()
        client.headers.update(auth(user))
        return user

    return _make


@pytest.fixture
def product(client, verified_user):
    """Uzytkownik + jeden produkt z cena docelowa 100."""
    user = verified_user()
    res = client.post(
        "/products",
        json={
            "name": "Buty",
            "url": "https://example.com/buty",
            "target_price": 100.0,
        },
    )
    assert res.status_code == 200, res.text
    return {"user": user, **res.json()}


@pytest.fixture
def run_scheduler(db_sessionmaker, mailer, fake_scraper):
    """Jeden przebieg schedulera - dokladnie ten job, ktory co godzine uruchamia APScheduler."""
    from app.jobs.scheduler import run_price_check

    return lambda: run_price_check(db_sessionmaker, mailer=mailer, scraper=fake_scraper)
