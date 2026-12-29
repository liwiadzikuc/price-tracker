"""Sprzatanie wygaslych sesji, limity logowania dla IPv6 (/64) i slady nieudanych prob w logach."""

import logging
from pathlib import Path

import pytest

from app.jobs.scheduler import SESSION_CLEANUP_JOB_ID, create_scheduler, run_session_cleanup
from app.models import AuthSession
from app.services.rate_limit import LOGIN_FAILURES_PER_ACCOUNT_AND_IP, client_key
from tests.conftest import PASSWORD

EMAIL = "jan@example.com"
WRONG = "ZleHaslo123"


def _login(client, password=PASSWORD, email=EMAIL):
    return client.post("/login", json={"email": email, "password": password})


# ---------- sprzatanie sesji ----------

def test_cleanup_removes_only_expired_sessions(client, verified_user, db, db_sessionmaker, clock):
    verified_user(EMAIL)  # sesja nr 1
    clock.advance(days=8)  # sesja nr 1 wygasla (7 dni)
    fresh = _login(client).json()["access_token"]  # sesja nr 2 - aktualna

    run_session_cleanup(db_sessionmaker, clock=clock)

    assert db.query(AuthSession).count() == 1
    assert client.get("/products", headers={"Authorization": f"Bearer {fresh}"}).status_code == 200


def test_cleanup_with_nothing_to_remove(verified_user, db, db_sessionmaker, clock):
    verified_user(EMAIL)
    run_session_cleanup(db_sessionmaker, clock=clock)
    assert db.query(AuthSession).count() == 1


def test_cleanup_survives_database_error(clock):
    def broken_factory():
        raise RuntimeError("baza nie odpowiada")

    run_session_cleanup(broken_factory, clock=clock)  # nie rzuca wyjatku


def test_cleanup_job_runs_daily_and_at_startup():
    job = create_scheduler(interval_minutes=60).get_job(SESSION_CLEANUP_JOB_ID)
    assert job.trigger.interval.total_seconds() == 24 * 60 * 60
    assert job.next_run_time is not None  # pierwszy przebieg zaraz po starcie


# ---------- przypiete wersje ----------

def test_all_requirements_pinned():
    lines = (Path(__file__).resolve().parent.parent / "requirements.txt").read_text(encoding="utf-8").splitlines()
    packages = [line.strip() for line in lines if line.strip() and not line.startswith("#")]
    assert [p for p in packages if "==" not in p] == []


# ---------- IPv6: limit na cala siec /64 ----------

@pytest.mark.parametrize(
    "ip, key",
    [
        ("203.0.113.7", "203.0.113.7"),
        ("2001:db8:1:2:aaaa::1", "2001:db8:1:2::/64"),
        ("2001:db8:1:2:ffff:ffff:ffff:ffff", "2001:db8:1:2::/64"),  # ta sama siec /64
        ("2001:db8:1:3::1", "2001:db8:1:3::/64"),  # inna siec
        ("::ffff:203.0.113.7", "203.0.113.7"),  # IPv4 zapisane w IPv6
        ("unknown", "unknown"),
    ],
)
def test_client_key(ip, key):
    assert client_key(ip) == key


@pytest.fixture
def account(client, verified_user):
    verified_user(EMAIL)
    client.headers.pop("Authorization")


def test_rotating_ipv6_address_does_not_bypass_limit(client, account, client_ip):
    """Atakujacy zmienia adres przy kazdej probie, ale w obrebie swojej puli /64."""
    for i in range(LOGIN_FAILURES_PER_ACCOUNT_AND_IP):
        client_ip.value = f"2001:db8:aa:bb::{i + 1:x}"
        assert _login(client, WRONG).status_code == 400

    client_ip.value = "2001:db8:aa:bb::ffff"
    assert _login(client, WRONG).status_code == 429


def test_other_ipv6_network_not_blocked(client, account, client_ip):
    client_ip.value = "2001:db8:aa:bb::1"
    for _ in range(LOGIN_FAILURES_PER_ACCOUNT_AND_IP):
        _login(client, WRONG)

    client_ip.value = "2001:db8:aa:cc::1"  # inna siec /64 - np. wlasciciel konta
    assert _login(client).status_code == 200


def test_ipv4_mapped_counts_as_same_ipv4(client, account, client_ip):
    client_ip.value = "203.0.113.50"
    for _ in range(LOGIN_FAILURES_PER_ACCOUNT_AND_IP):
        _login(client, WRONG)

    client_ip.value = "::ffff:203.0.113.50"
    assert _login(client, WRONG).status_code == 429


# ---------- slady w logach ----------

def test_failed_login_is_logged_without_password(client, account, client_ip, caplog):
    client_ip.value = "198.51.100.23"
    with caplog.at_level(logging.WARNING, logger="app.services.auth"):
        _login(client, WRONG)

    assert "Failed login" in caplog.text
    assert EMAIL in caplog.text
    assert "198.51.100.23" in caplog.text
    assert WRONG not in caplog.text


def test_blocked_login_is_logged(client, account, caplog):
    for _ in range(LOGIN_FAILURES_PER_ACCOUNT_AND_IP):
        _login(client, WRONG)
    with caplog.at_level(logging.WARNING, logger="app.services.auth"):
        _login(client, WRONG)

    assert "Login blocked" in caplog.text


def test_successful_login_not_logged_as_failure(client, account, caplog):
    with caplog.at_level(logging.WARNING, logger="app.services.auth"):
        _login(client)
    assert "Failed login" not in caplog.text
