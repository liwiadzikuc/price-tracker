from app.services.verification import MAX_ATTEMPTS, MAX_SENDS_PER_WINDOW
from tests.conftest import PASSWORD

EMAIL = "jan@example.com"


def _verify(client, code):
    return client.post("/verify", json={"email": EMAIL, "code": code, "password": PASSWORD})


def _resend(client):
    return client.post("/resend-code", json={"email": EMAIL})


def _wrong(code):
    return "000000" if code != "000000" else "111111"


# ---------- wygasanie ----------

def test_code_valid_before_15_minutes(client, register_user, clock):
    code = register_user(EMAIL)
    clock.advance(minutes=14, seconds=59)
    assert _verify(client, code).status_code == 200


def test_code_expires_after_15_minutes(client, register_user, clock, sent_emails):
    code = register_user(EMAIL)
    clock.advance(minutes=15)

    res = _verify(client, code)

    assert res.status_code == 400
    assert "wygasł" in res.json()["detail"]
    # nowy kod dziala
    assert _resend(client).status_code == 200
    assert _verify(client, sent_emails["verification"][-1]["code"]).status_code == 200


# ---------- limit blednych prob ----------

def test_code_blocked_after_max_wrong_attempts(client, register_user):
    code = register_user(EMAIL)

    for _ in range(MAX_ATTEMPTS - 1):
        assert _verify(client, _wrong(code)).json()["detail"] == "Invalid code or email"
    last = _verify(client, _wrong(code))

    assert "Za dużo błędnych prób" in last.json()["detail"]
    # nawet poprawny kod juz nie przejdzie
    assert _verify(client, code).status_code == 400


def test_new_code_resets_attempts(client, register_user, clock, sent_emails):
    code = register_user(EMAIL)
    for _ in range(MAX_ATTEMPTS):
        _verify(client, _wrong(code))

    clock.advance(seconds=61)
    assert _resend(client).status_code == 200

    assert _verify(client, sent_emails["verification"][-1]["code"]).status_code == 200


def test_unknown_email_and_wrong_code_give_same_error(client, register_user):
    code = register_user(EMAIL)
    unknown = client.post("/verify", json={"email": "nikt@example.com", "code": code, "password": PASSWORD})
    wrong = _verify(client, _wrong(code))
    assert unknown.json() == wrong.json()


# ---------- limit wysylek ----------

def test_resend_too_soon_is_rejected(client, register_user, clock, sent_emails):
    register_user(EMAIL)
    clock.advance(seconds=30)

    res = _resend(client)

    assert res.status_code == 429
    assert res.headers["Retry-After"] == "30"
    assert len(sent_emails["verification"]) == 1  # tylko mail z rejestracji


def test_resend_allowed_after_cooldown(client, register_user, clock):
    register_user(EMAIL)
    clock.advance(seconds=60)
    assert _resend(client).status_code == 200


def test_hourly_send_limit(client, register_user, clock, sent_emails):
    register_user(EMAIL)  # wysylka nr 1
    for _ in range(MAX_SENDS_PER_WINDOW - 1):
        clock.advance(seconds=61)
        assert _resend(client).status_code == 200

    clock.advance(seconds=61)
    res = _resend(client)

    assert res.status_code == 429
    assert len(sent_emails["verification"]) == MAX_SENDS_PER_WINDOW
    # okno liczone od pierwszej wysylki: 5 x 61 s minelo, zostalo ~55 min
    assert 3200 < int(res.headers["Retry-After"]) <= 3600

    clock.advance(hours=1)
    assert _resend(client).status_code == 200


def test_limits_do_not_apply_to_unknown_or_verified(client, verified_user, sent_emails, client_ip):
    """Ogolna odpowiedz 200 bez maila - bez 429, ktore zdradzaloby stan konta."""
    verified_user(EMAIL)
    for i in range(10):
        client_ip.value = f"198.51.100.{i}"
        assert _resend(client).status_code == 200
        assert client.post("/resend-code", json={"email": "nikt@example.com"}).status_code == 200
