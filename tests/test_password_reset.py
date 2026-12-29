"""Reset hasla: kod mailem -> nowe haslo. Bez zdradzania, ktore konta istnieja."""

import pytest

from app.models import AuthSession, PasswordReset
from app.services.rate_limit import SIGNUPS_PER_IP
from app.services.verification import MAX_ATTEMPTS, MAX_SENDS_PER_WINDOW
from tests.conftest import PASSWORD

EMAIL = "jan@example.com"
NEW_PASSWORD = "NoweHaslo456"
GENERIC = "Jeśli konto z tym adresem istnieje, wysłaliśmy na nie kod do zmiany hasła."


def _request(client, email=EMAIL):
    return client.post("/password-reset/request", json={"email": email})


def _confirm(client, code, new_password=NEW_PASSWORD, email=EMAIL):
    return client.post("/password-reset/confirm", json={"email": email, "code": code, "new_password": new_password})


def _login(client, password, email=EMAIL):
    return client.post("/login", json={"email": email, "password": password})


def _last_code(sent_emails):
    return sent_emails["reset"][-1]["code"]


def _wrong(code):
    return "000000" if code != "000000" else "111111"


@pytest.fixture
def account(client, verified_user):
    user = verified_user(EMAIL)
    client.headers.pop("Authorization")
    return user


# ---------- szczesliwa sciezka ----------

def test_full_reset_flow(client, account, sent_emails):
    res = _request(client)
    assert res.status_code == 200
    assert res.json()["message"] == GENERIC
    assert sent_emails["reset"][0]["email"] == EMAIL

    res = _confirm(client, _last_code(sent_emails))
    assert res.status_code == 200

    assert _login(client, NEW_PASSWORD).status_code == 200
    assert _login(client, PASSWORD).status_code == 400  # stare haslo nie dziala


def test_reset_logs_out_everywhere(client, account, sent_emails, db):
    """Kto przejal sesje (np. ukradziony token), traci ja razem ze starym haslem."""
    old_token = account["access_token"]
    _request(client)
    _confirm(client, _last_code(sent_emails))

    assert client.get("/products", headers={"Authorization": f"Bearer {old_token}"}).status_code == 401
    assert db.query(AuthSession).count() == 0


def test_code_is_single_use(client, account, sent_emails):
    _request(client)
    code = _last_code(sent_emails)
    assert _confirm(client, code).status_code == 200
    assert _confirm(client, code, new_password="InneHaslo789").status_code == 400
    assert _login(client, NEW_PASSWORD).status_code == 200


def test_reset_code_does_not_verify_or_mix_with_verification_code(client, register_user, sent_emails):
    """Konto niezweryfikowane nie dostaje kodu resetu (moze sie po prostu zarejestrowac ponownie)."""
    register_user(EMAIL)
    assert _request(client).status_code == 200
    assert sent_emails["reset"] == []
    verification_code = sent_emails["verification"][-1]["code"]
    assert _confirm(client, verification_code).status_code == 400  # kod weryfikacji nie resetuje hasla


# ---------- bez zdradzania kont ----------

def test_unknown_email_gets_same_response_and_no_mail(client, sent_emails):
    res = _request(client, "nikt@example.com")
    assert res.status_code == 200
    assert res.json()["message"] == GENERIC
    assert sent_emails["reset"] == []


def test_all_confirm_errors_look_the_same(client, account, sent_emails, clock):
    _request(client)
    code = _last_code(sent_emails)

    unknown = _confirm(client, "123456", email="nikt@example.com")
    wrong = _confirm(client, _wrong(code))
    clock.advance(minutes=15)
    expired = _confirm(client, code)

    for res in (unknown, wrong, expired):
        assert res.status_code == 400
        assert res.json()["detail"] == "Invalid or expired code"


def test_send_limit_is_silent(client, account, sent_emails, clock):
    """Limit wysylek nie daje 429 - inaczej odpowiedz zdradzalaby, ze konto istnieje."""
    _request(client)
    res = _request(client)  # przed uplywem 60 s
    assert res.status_code == 200
    assert res.json()["message"] == GENERIC
    assert len(sent_emails["reset"]) == 1


def test_smtp_failure_is_silent(client, account, mailer):
    mailer.deliver = False
    res = _request(client)
    assert res.status_code == 200
    assert res.json()["message"] == GENERIC


# ---------- limity ----------

def test_code_still_valid_just_before_15_minutes(client, account, sent_emails, clock):
    _request(client)
    clock.advance(minutes=14, seconds=59)
    assert _confirm(client, _last_code(sent_emails)).status_code == 200


def test_code_blocked_after_max_wrong_attempts(client, account, sent_emails):
    _request(client)
    code = _last_code(sent_emails)
    for _ in range(MAX_ATTEMPTS):
        assert _confirm(client, _wrong(code)).status_code == 400
    assert _confirm(client, code).status_code == 400  # nawet poprawny kod juz nie dziala
    assert _login(client, PASSWORD).status_code == 200  # haslo bez zmian


def test_new_code_replaces_old_and_resets_attempts(client, account, sent_emails, clock):
    _request(client)
    old = _last_code(sent_emails)
    for _ in range(MAX_ATTEMPTS):
        _confirm(client, _wrong(old))

    clock.advance(seconds=60)
    _request(client)
    new = _last_code(sent_emails)

    if new != old:
        assert _confirm(client, old).status_code == 400
    assert _confirm(client, new).status_code == 200


def test_hourly_send_limit(client, account, sent_emails, clock):
    for _ in range(MAX_SENDS_PER_WINDOW + 2):
        _request(client)
        clock.advance(seconds=61)
    assert len(sent_emails["reset"]) == MAX_SENDS_PER_WINDOW

    clock.advance(hours=1)
    _request(client)
    assert len(sent_emails["reset"]) == MAX_SENDS_PER_WINDOW + 1


def test_request_limited_per_ip(client, client_ip):
    for i in range(SIGNUPS_PER_IP):
        assert _request(client, f"user{i}@example.com").status_code == 200
    assert _request(client, "kolejny@example.com").status_code == 429  # ten sam limit IP co rejestracja

    client_ip.value = "198.51.100.77"
    assert _request(client, "kolejny@example.com").status_code == 200


# ---------- walidacja ----------

@pytest.mark.parametrize("new_password", ["krotkie", "a" * 73])
def test_new_password_must_be_valid(client, account, sent_emails, new_password):
    _request(client)
    assert _confirm(client, _last_code(sent_emails), new_password=new_password).status_code == 422
    assert _login(client, PASSWORD).status_code == 200


@pytest.mark.parametrize("code", ["12345", "abcdef", ""])
def test_malformed_code_rejected(client, account, code):
    assert _confirm(client, code).status_code == 422


def test_reset_row_removed_after_success(client, account, sent_emails, db):
    _request(client)
    assert db.query(PasswordReset).count() == 1
    _confirm(client, _last_code(sent_emails))
    assert db.query(PasswordReset).count() == 0
