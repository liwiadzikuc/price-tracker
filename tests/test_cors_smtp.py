"""CORS tylko dla adresow frontendu z konfiguracji + timeout SMTP."""

import smtplib
import socket
import time

import pytest

from app.core.config import Settings
from app.integrations.mailer import SmtpEmailSender

ALLOWED = "http://localhost:5500"  # domyslny adres frontendu (Live Server)
EVIL = "https://zla-strona.example"


def _preflight(client, origin, method="POST", headers="authorization,content-type"):
    return client.options(
        "/products",
        headers={
            "Origin": origin,
            "Access-Control-Request-Method": method,
            "Access-Control-Request-Headers": headers,
        },
    )


# ---------- CORS ----------

def test_frontend_origin_allowed(client):
    res = _preflight(client, ALLOWED)
    assert res.status_code == 200
    assert res.headers["access-control-allow-origin"] == ALLOWED


def test_other_origin_not_allowed(client):
    res = _preflight(client, EVIL)
    assert res.status_code == 400
    assert "access-control-allow-origin" not in res.headers


def test_simple_request_from_other_origin_gets_no_cors_header(client):
    """Przegladarka nie pokaze obcej stronie odpowiedzi, bo brakuje naglowka Allow-Origin."""
    res = client.get("/", headers={"Origin": EVIL})
    assert "access-control-allow-origin" not in res.headers


def test_no_credentials_and_no_wildcard(client):
    res = client.get("/", headers={"Origin": ALLOWED})
    assert res.headers["access-control-allow-origin"] == ALLOWED  # konkretny adres, nie "*"
    assert "access-control-allow-credentials" not in res.headers


def test_only_needed_methods_and_headers(client):
    assert _preflight(client, ALLOWED, method="PATCH").status_code == 400
    assert _preflight(client, ALLOWED, headers="x-custom").status_code == 400


def test_retry_after_readable_by_frontend(client):
    res = client.get("/", headers={"Origin": ALLOWED})
    assert "retry-after" in res.headers["access-control-expose-headers"].lower()


@pytest.mark.parametrize(
    "raw, expected",
    [
        ("http://localhost:5500", ["http://localhost:5500"]),
        (" http://a.pl/ , https://b.pl ,", ["http://a.pl", "https://b.pl"]),
        ("", []),
    ],
)
def test_cors_origins_parsed_from_env(raw, expected):
    assert Settings(database_url="sqlite://", cors_origins=raw).cors_origin_list == expected


# ---------- SMTP timeout ----------

def _sender(**overrides):
    settings = Settings(
        database_url="sqlite://",
        smtp_server="127.0.0.1",
        smtp_user="bot@example.com",
        smtp_password="x",
        **overrides,
    )
    return SmtpEmailSender(settings)


def test_timeout_passed_to_smtp(monkeypatch):
    seen = {}

    class FakeSMTP:
        def __init__(self, host, port, timeout=None):
            seen["timeout"] = timeout

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def starttls(self):
            pass

        def login(self, user, password):
            pass

        def sendmail(self, *args):
            pass

    monkeypatch.setattr(smtplib, "SMTP", FakeSMTP)
    assert _sender(smtp_timeout_seconds=7).send_verification_code("jan@example.com", "123456") is True
    assert seen["timeout"] == 7


def test_unresponsive_smtp_server_gives_up(monkeypatch, caplog):
    """Serwer przyjmuje polaczenie, ale nic nie odpowiada - dawniej wysylka wisiala bez konca."""
    monkeypatch.setattr(smtplib, "SMTP", REAL_SMTP)  # conftest blokuje SMTP; tu laczymy sie z lokalnym gniazdem

    with socket.socket() as silent_server:
        silent_server.bind(("127.0.0.1", 0))
        silent_server.listen()  # polaczenie zostanie przyjete przez system, ale nikt nie wysle powitania SMTP
        port = silent_server.getsockname()[1]

        start = time.monotonic()
        sent = _sender(smtp_port=port, smtp_timeout_seconds=0.3).send_verification_code("jan@example.com", "1")
        elapsed = time.monotonic() - start

    assert sent is False
    assert elapsed < 3
    assert "timed out" in caplog.text  # przerwane przez timeout, a nie inny blad polaczenia


REAL_SMTP = smtplib.SMTP  # zapamietane przy imporcie, zanim autouse fixture je podmieni
