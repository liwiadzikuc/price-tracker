import app.main as main
from tests.conftest import PASSWORD

GENERIC = "Jeśli konto istnieje i nie jest zweryfikowane, wysłaliśmy nowy kod."


def _verify(client, code, email="jan@example.com"):
    return client.post("/verify", json={"email": email, "code": code})


def test_resend_sends_new_code_and_invalidates_old(client, register_user, sent_emails, clock):
    old_code = register_user()
    clock.advance(seconds=61)

    res = client.post("/resend-code", json={"email": "jan@example.com"})

    assert res.status_code == 200
    assert res.json()["message"] == GENERIC
    assert len(sent_emails["verification"]) == 2
    new_code = sent_emails["verification"][-1]["code"]
    if new_code != old_code:  # 1 na milion, ze wylosuje sie ten sam
        assert _verify(client, old_code).status_code == 400
    assert _verify(client, new_code).status_code == 200


def test_resend_for_verified_account_sends_nothing(client, verified_user, sent_emails):
    verified_user()
    sent_before = len(sent_emails["verification"])

    res = client.post("/resend-code", json={"email": "jan@example.com"})

    assert res.status_code == 200
    assert res.json()["message"] == GENERIC  # ta sama odpowiedz - nie zdradzamy stanu konta
    assert len(sent_emails["verification"]) == sent_before


def test_resend_for_unknown_email_sends_nothing(client, sent_emails):
    res = client.post("/resend-code", json={"email": "nikt@example.com"})

    assert res.status_code == 200
    assert res.json()["message"] == GENERIC
    assert sent_emails["verification"] == []


def test_resend_reports_mail_failure(client, register_user, monkeypatch, clock):
    register_user()
    clock.advance(seconds=61)
    monkeypatch.setattr(main, "send_verification_email", lambda recipient_email, code: False)

    res = client.post("/resend-code", json={"email": "jan@example.com"})

    assert res.status_code == 503


def test_register_reports_when_email_was_not_sent(client, monkeypatch):
    monkeypatch.setattr(main, "send_verification_email", lambda recipient_email, code: False)

    res = client.post("/register", json={"email": "jan@example.com", "password": PASSWORD})

    assert res.status_code == 200  # konto powstalo
    assert res.json()["email_sent"] is False


def test_register_reports_email_sent(client):
    res = client.post("/register", json={"email": "jan@example.com", "password": PASSWORD})
    assert res.json()["email_sent"] is True


def test_account_not_stuck_when_first_email_failed(client, sent_emails, monkeypatch, clock):
    """Scenariusz z bledu #9: mail z kodem nie doszedl -> uzytkownik musi moc dokonczyc rejestracje."""
    working_sender = main.send_verification_email
    monkeypatch.setattr(main, "send_verification_email", lambda recipient_email, code: False)
    client.post("/register", json={"email": "jan@example.com", "password": PASSWORD})
    monkeypatch.setattr(main, "send_verification_email", working_sender)
    clock.advance(seconds=61)

    assert client.post("/resend-code", json={"email": "jan@example.com"}).status_code == 200
    assert _verify(client, sent_emails["verification"][-1]["code"]).status_code == 200
    res = client.post("/login", json={"email": "jan@example.com", "password": PASSWORD})
    assert res.status_code == 200


def test_verification_codes_are_6_digits(client, register_user, sent_emails):
    for i in range(20):
        register_user(f"user{i}@example.com")
    codes = [e["code"] for e in sent_emails["verification"]]
    assert all(len(c) == 6 and c.isdigit() for c in codes)
