from app.models import User
from app.services.verification import MAX_ATTEMPTS

VICTIM = "ofiara@example.com"
ATTACKER_PW = "haslo-napastnika"
VICTIM_PW = "haslo-ofiary"


def _register(client, password, email=VICTIM):
    return client.post("/register", json={"email": email, "password": password})


def _verify(client, code, password, email=VICTIM):
    return client.post("/verify", json={"email": email, "code": code, "password": password})


def _login(client, password, email=VICTIM):
    return client.post("/login", json={"email": email, "password": password})


def _last_code(sent_emails):
    return sent_emails["verification"][-1]["code"]


# ---------- ponowna rejestracja niezweryfikowanego adresu ----------

def test_reregister_unverified_sets_new_password_and_code(client, sent_emails, clock):
    _register(client, "pierwsze-haslo")
    first_code = _last_code(sent_emails)
    clock.advance(seconds=61)

    res = _register(client, "drugie-haslo")

    assert res.status_code == 200
    assert res.json()["email_sent"] is True
    new_code = _last_code(sent_emails)
    if new_code != first_code:
        assert _verify(client, first_code, "drugie-haslo").status_code == 400  # stary kod juz nie dziala
    assert _verify(client, new_code, "drugie-haslo").status_code == 200
    assert _login(client, "drugie-haslo").status_code == 200
    assert _login(client, "pierwsze-haslo").status_code == 400


def test_reregister_does_not_create_second_account(client, sent_emails, clock, db):
    _register(client, "pierwsze-haslo")
    clock.advance(seconds=61)
    _register(client, "drugie-haslo")

    assert db.query(User).filter_by(email=VICTIM).count() == 1


def test_reregister_respects_send_limits_and_keeps_old_password(client, sent_emails, clock):
    _register(client, "pierwsze-haslo")
    code = _last_code(sent_emails)
    clock.advance(seconds=10)

    res = _register(client, "drugie-haslo")

    assert res.status_code == 429
    assert "Retry-After" in res.headers
    # nic sie nie zmienilo: dalej obowiazuje pierwsze haslo i pierwszy kod
    assert _verify(client, code, "pierwsze-haslo").status_code == 200


def test_reregister_verified_email_still_rejected(client, verified_user):
    verified_user(VICTIM, VICTIM_PW)

    res = _register(client, ATTACKER_PW)

    assert res.status_code == 400
    assert res.json()["detail"] == "Email already registered"
    assert _login(client, VICTIM_PW).status_code == 200


# ---------- /verify wymaga hasla ----------

def test_verify_with_wrong_password_rejected(client, sent_emails):
    _register(client, VICTIM_PW)

    res = _verify(client, _last_code(sent_emails), "zle-haslo")

    assert res.status_code == 400
    assert res.json()["detail"] == "Invalid code or email"  # bez zdradzania, co sie nie zgadza


def test_wrong_password_counts_as_failed_attempt(client, sent_emails):
    _register(client, VICTIM_PW)
    code = _last_code(sent_emails)

    for _ in range(MAX_ATTEMPTS):
        _verify(client, code, "zle-haslo")

    assert "Za dużo błędnych prób" in _verify(client, code, VICTIM_PW).json()["detail"]


def test_verify_without_password_is_validation_error(client, sent_emails):
    _register(client, VICTIM_PW)
    res = client.post("/verify", json={"email": VICTIM, "code": _last_code(sent_emails)})
    assert res.status_code == 422


# ---------- scenariusze ataku ----------

def test_victim_cannot_be_tricked_into_verifying_attackers_account(client, sent_emails, clock):
    _register(client, ATTACKER_PW)  # napastnik zajmuje adres
    clock.advance(seconds=61)
    client.post("/resend-code", json={"email": VICTIM})  # ofiara prosi o kod

    # ofiara wpisuje kod ze swojej skrzynki i SWOJE haslo -> odmowa, konto nie zostaje zweryfikowane
    assert _verify(client, _last_code(sent_emails), VICTIM_PW).status_code == 400
    assert _login(client, ATTACKER_PW).json()["detail"] == "Account not verified"


def test_victim_reclaims_address_registered_by_attacker(client, sent_emails, clock):
    _register(client, ATTACKER_PW)
    clock.advance(seconds=61)

    assert _register(client, VICTIM_PW).status_code == 200  # ofiara rejestruje sie mimo zajetego adresu
    assert _verify(client, _last_code(sent_emails), VICTIM_PW).status_code == 200

    assert _login(client, VICTIM_PW).status_code == 200
    assert _login(client, ATTACKER_PW).status_code == 400


def test_attacker_without_mailbox_cannot_verify(client, sent_emails, clock):
    """Napastnik zna swoje haslo, ale kod trafia tylko do skrzynki ofiary."""
    _register(client, ATTACKER_PW)
    real_code = _last_code(sent_emails)
    guess = "000000" if real_code != "000000" else "111111"

    assert _verify(client, guess, ATTACKER_PW).status_code == 400
    assert _login(client, ATTACKER_PW).json()["detail"] == "Account not verified"
