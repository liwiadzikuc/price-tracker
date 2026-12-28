from datetime import datetime, timedelta, timezone

import pytest

from app.services.rate_limit import (
    LOGIN_FAILURES_PER_ACCOUNT_AND_IP,
    LOGIN_FAILURES_PER_IP,
    SIGNUPS_PER_IP,
    SlidingWindowLimiter,
)
from tests.conftest import PASSWORD

EMAIL = "jan@example.com"
WRONG = "ZleHaslo123"


def _login(client, password=PASSWORD, email=EMAIL):
    return client.post("/login", json={"email": email, "password": password})


def _fail(client, times, email=EMAIL):
    for _ in range(times):
        assert _login(client, WRONG, email).status_code == 400


@pytest.fixture
def account(client, verified_user):
    verified_user(EMAIL)
    client.headers.pop("Authorization")


# ---------- logowanie: jedno konto ----------

def test_blocked_after_too_many_failures(client, account):
    _fail(client, LOGIN_FAILURES_PER_ACCOUNT_AND_IP)

    res = _login(client, WRONG)

    assert res.status_code == 429
    assert int(res.headers["Retry-After"]) == 15 * 60
    assert "Za dużo nieudanych prób logowania" in res.json()["detail"]


def test_blocked_even_with_correct_password(client, account):
    """Inaczej atakujacy po prostu zgadywalby dalej - 429 przy zlym, 200 przy dobrym hasle."""
    _fail(client, LOGIN_FAILURES_PER_ACCOUNT_AND_IP)
    assert _login(client).status_code == 429


def test_blocked_attempts_do_not_check_password(client, account, monkeypatch):
    _fail(client, LOGIN_FAILURES_PER_ACCOUNT_AND_IP)

    import app.services.auth as auth_service

    def must_not_be_called(*args):
        raise AssertionError("bcrypt nie powinien byc liczony dla zablokowanej proby")

    monkeypatch.setattr(auth_service, "verify_password", must_not_be_called)
    assert _login(client, WRONG).status_code == 429


def test_unblocked_after_window(client, account, clock):
    _fail(client, LOGIN_FAILURES_PER_ACCOUNT_AND_IP)
    clock.advance(minutes=15)
    assert _login(client).status_code == 200


def test_retry_after_counts_down(client, account, clock):
    _fail(client, LOGIN_FAILURES_PER_ACCOUNT_AND_IP)
    clock.advance(minutes=10)
    assert int(_login(client).headers["Retry-After"]) == 5 * 60


def test_success_resets_account_counter(client, account):
    _fail(client, LOGIN_FAILURES_PER_ACCOUNT_AND_IP - 1)
    assert _login(client).status_code == 200
    _fail(client, LOGIN_FAILURES_PER_ACCOUNT_AND_IP - 1)  # znow 4 proby, bez blokady
    assert _login(client).status_code == 200


def test_blocking_does_not_lock_owner_on_other_ip(client, account, client_ip):
    """Atakujacy nie moze zablokowac cudzego konta, wpisujac zle haslo ze swojego IP."""
    client_ip.value = "198.51.100.66"
    _fail(client, LOGIN_FAILURES_PER_ACCOUNT_AND_IP)
    assert _login(client, WRONG).status_code == 429

    client_ip.value = "203.0.113.200"  # wlasciciel, inny komputer
    assert _login(client).status_code == 200


def test_unknown_email_is_limited_the_same_way(client):
    """Ta sama odpowiedz co dla istniejacego konta - limit nie zdradza, ktore konta istnieja."""
    _fail(client, LOGIN_FAILURES_PER_ACCOUNT_AND_IP, email="nikt@example.com")
    assert _login(client, WRONG, email="nikt@example.com").status_code == 429


def test_email_case_does_not_bypass_limit(client, account):
    _fail(client, LOGIN_FAILURES_PER_ACCOUNT_AND_IP)
    assert _login(client, WRONG, email="JAN@Example.com").status_code == 429


def test_unverified_account_with_correct_password_is_not_a_failure(client, register_user):
    register_user(EMAIL)
    for _ in range(LOGIN_FAILURES_PER_ACCOUNT_AND_IP + 1):
        res = _login(client)
        assert res.status_code == 400
        assert res.json()["detail"] == "Account not verified"


# ---------- logowanie: jedno IP, wiele kont ----------

def test_ip_blocked_after_failures_across_many_accounts(client):
    per_account = LOGIN_FAILURES_PER_ACCOUNT_AND_IP - 1  # zadne konto nie dobija do swojego limitu
    emails = [f"ofiara{i}@example.com" for i in range(LOGIN_FAILURES_PER_IP // per_account + 1)]
    attempts = 0
    for email in emails:
        for _ in range(per_account):
            if attempts == LOGIN_FAILURES_PER_IP:
                break
            _fail(client, 1, email=email)
            attempts += 1

    res = _login(client, WRONG, email="kolejna@example.com")
    assert res.status_code == 429


def test_ip_limit_not_reset_by_own_successful_login(client, verified_user, client_ip):
    """Atakujacy nie wyzeruje licznika IP, logujac sie co jakis czas na wlasne konto."""
    verified_user("atakujacy@example.com")
    client.headers.pop("Authorization")
    for i in range(LOGIN_FAILURES_PER_IP):
        _fail(client, 1, email=f"ofiara{i}@example.com")
        if i % 3 == 0:
            assert _login(client, email="atakujacy@example.com").status_code == 200

    assert _login(client, WRONG, email="ktos@example.com").status_code == 429


def test_other_ip_not_affected(client, client_ip):
    for i in range(LOGIN_FAILURES_PER_IP):
        _fail(client, 1, email=f"ofiara{i}@example.com")
    client_ip.value = "198.51.100.7"
    assert _login(client, WRONG, email="ofiara0@example.com").status_code == 400


# ---------- rejestracja i ponowny kod: limit na IP ----------

def test_register_limited_per_ip(client, sent_emails, client_ip):
    for i in range(SIGNUPS_PER_IP):
        res = client.post("/register", json={"email": f"user{i}@example.com", "password": PASSWORD})
        assert res.status_code == 200

    res = client.post("/register", json={"email": "jeszcze@example.com", "password": PASSWORD})
    assert res.status_code == 429
    assert "Retry-After" in res.headers
    assert len(sent_emails["verification"]) == SIGNUPS_PER_IP  # zablokowana proba nie wysyla maila

    client_ip.value = "198.51.100.9"
    res = client.post("/register", json={"email": "jeszcze@example.com", "password": PASSWORD})
    assert res.status_code == 200


def test_resend_shares_limit_with_register(client):
    for i in range(SIGNUPS_PER_IP):
        client.post("/resend-code", json={"email": f"user{i}@example.com"})
    res = client.post("/register", json={"email": "nowy@example.com", "password": PASSWORD})
    assert res.status_code == 429


def test_signup_limit_resets_after_hour(client, clock):
    for i in range(SIGNUPS_PER_IP):
        client.post("/resend-code", json={"email": f"user{i}@example.com"})
    clock.advance(hours=1)
    assert client.post("/register", json={"email": "nowy@example.com", "password": PASSWORD}).status_code == 200


# ---------- SlidingWindowLimiter ----------

T0 = datetime(2026, 1, 1, tzinfo=timezone.utc)


def test_limiter_sliding_window():
    limiter = SlidingWindowLimiter(limit=2, window=timedelta(minutes=10))
    limiter.hit("k", T0)
    limiter.hit("k", T0 + timedelta(minutes=5))
    assert limiter.retry_after("k", T0 + timedelta(minutes=6)) == 4 * 60
    # po 10 min od pierwszego zdarzenia zwalnia sie jedno miejsce, choc drugie jest jeszcze w oknie
    assert limiter.retry_after("k", T0 + timedelta(minutes=10)) == 0


def test_limiter_keys_are_independent():
    limiter = SlidingWindowLimiter(limit=1, window=timedelta(minutes=1))
    limiter.hit("a", T0)
    assert limiter.retry_after("a", T0) == 60
    assert limiter.retry_after("b", T0) == 0


def test_limiter_cleans_up_old_keys(monkeypatch):
    monkeypatch.setattr(SlidingWindowLimiter, "MAX_KEYS", 3)
    limiter = SlidingWindowLimiter(limit=1, window=timedelta(minutes=1))
    for k in "abc":
        limiter.hit(k, T0)
    limiter.hit("d", T0 + timedelta(minutes=2))
    assert set(limiter._hits) == {"d"}


def test_limiter_is_thread_safe():
    import threading

    limiter = SlidingWindowLimiter(limit=10_000, window=timedelta(hours=1))
    threads = [threading.Thread(target=lambda: [limiter.hit("k", T0) for _ in range(500)]) for _ in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert len(limiter._hits["k"]) == 4000
