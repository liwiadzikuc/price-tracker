import os

# Musi byc ustawione PRZED importem aplikacji: app.database czyta DATABASE_URL przy imporcie.
# load_dotenv() nie nadpisuje istniejacych zmiennych, wiec testy nigdy nie dotkna bazy z pliku .env.
os.environ["DATABASE_URL"] = "sqlite://"
os.environ.setdefault("OPENAI_API_KEY", "test-key")

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import create_engine  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402
from sqlalchemy.pool import StaticPool  # noqa: E402

import app.main as main  # noqa: E402
import app.services as services  # noqa: E402
from app.database import Base  # noqa: E402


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


@pytest.fixture
def sent_emails(monkeypatch):
    """Przechwytuje wywolania funkcji mailowych (app.main i app.services)."""
    sent = {"verification": [], "alerts": []}

    def fake_verification(recipient_email, code):
        sent["verification"].append({"email": recipient_email, "code": code})
        return True

    def fake_alert(recipient_email, product_name, price, target_price, product_url):
        sent["alerts"].append(
            {
                "email": recipient_email,
                "product_name": product_name,
                "price": price,
                "target_price": target_price,
                "product_url": product_url,
            }
        )
        return True

    monkeypatch.setattr(main, "send_verification_email", fake_verification)
    monkeypatch.setattr(services, "send_price_alert_email", fake_alert)
    return sent


@pytest.fixture
def client(db_sessionmaker, sent_emails, monkeypatch):
    def override_get_db():
        session = db_sessionmaker()
        try:
            yield session
        finally:
            session.close()

    main.app.dependency_overrides[main.get_db] = override_get_db
    # scheduler uzywa SessionLocal bezposrednio, nie przez Depends
    monkeypatch.setattr(main, "SessionLocal", db_sessionmaker)
    # Bez "with TestClient(...)" -> nie odpala sie startup, czyli APScheduler nie startuje.
    yield TestClient(main.app)
    main.app.dependency_overrides.clear()


@pytest.fixture
def fake_scraper(monkeypatch):
    """Ustawia cene, ktora 'zwroci' scraper. Uzycie: fake_scraper.price = 99.99"""

    class FakeScraper:
        price = None
        calls = []

    fake = FakeScraper()
    fake.calls = []

    async def fake_async(url):
        fake.calls.append(url)
        return fake.price

    def fake_sync(url):
        fake.calls.append(url)
        return fake.price

    monkeypatch.setattr(main, "scrape_price_async", fake_async)
    monkeypatch.setattr(main, "scrape_price", fake_sync)
    return fake


@pytest.fixture(autouse=True)
def clock(monkeypatch):
    """Sterowany czas dla app.verification. Uzycie: clock.advance(minutes=15)."""
    from datetime import datetime, timedelta, timezone

    import app.verification as verification

    class Clock:
        now = datetime(2026, 1, 1, 12, 0, tzinfo=timezone.utc)

        def advance(self, **kwargs):
            self.now += timedelta(**kwargs)

    c = Clock()
    monkeypatch.setattr(verification, "utcnow", lambda: c.now)
    return c


# ---------- helpery ----------

PASSWORD = "Sekret123!"


@pytest.fixture
def register_user(client, sent_emails):
    def _register(email="jan@example.com", password=PASSWORD):
        res = client.post("/register", json={"email": email, "password": password})
        assert res.status_code == 200, res.text
        return sent_emails["verification"][-1]["code"]

    return _register


@pytest.fixture
def verified_user(client, register_user):
    """Zarejestrowany i zweryfikowany uzytkownik, zwraca dict z /login."""

    def _make(email="jan@example.com", password=PASSWORD):
        code = register_user(email, password)
        assert client.post("/verify", json={"email": email, "code": code}).status_code == 200
        res = client.post("/login", json={"email": email, "password": password})
        assert res.status_code == 200, res.text
        return res.json()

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
            "user_id": user["user_id"],
        },
    )
    assert res.status_code == 200, res.text
    return {"user": user, **res.json()}
