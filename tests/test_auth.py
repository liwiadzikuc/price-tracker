import bcrypt

from app.models import User
from tests.conftest import PASSWORD


def test_root(client):
    assert client.get("/").json() == {"status": "ok"}


def test_register_sends_6_digit_code(client, sent_emails):
    res = client.post("/register", json={"email": "jan@example.com", "password": PASSWORD})

    assert res.status_code == 200
    assert len(sent_emails["verification"]) == 1
    sent = sent_emails["verification"][0]
    assert sent["email"] == "jan@example.com"
    assert sent["code"].isdigit() and len(sent["code"]) == 6


def test_register_stores_hashed_password(client, db):
    client.post("/register", json={"email": "jan@example.com", "password": PASSWORD})

    user = db.query(User).filter_by(email="jan@example.com").one()
    assert user.password != PASSWORD
    assert bcrypt.checkpw(PASSWORD.encode(), user.password.encode())
    assert user.is_verified is False


def test_register_duplicate_verified_email_rejected(client, verified_user):
    verified_user("jan@example.com")

    res = client.post("/register", json={"email": "jan@example.com", "password": "InneHaslo1"})

    assert res.status_code == 400
    assert res.json()["detail"] == "Email already registered"


def test_login_before_verification_rejected(client, register_user):
    register_user()

    res = client.post("/login", json={"email": "jan@example.com", "password": PASSWORD})

    assert res.status_code == 400
    assert res.json()["detail"] == "Account not verified"


def test_verify_with_wrong_code_rejected(client, register_user):
    code = register_user()
    wrong = "000000" if code != "000000" else "111111"

    res = client.post("/verify", json={"email": "jan@example.com", "code": wrong, "password": PASSWORD})

    assert res.status_code == 400


def test_verify_unknown_email_rejected(client):
    res = client.post("/verify", json={"email": "nikt@example.com", "code": "123456", "password": PASSWORD})
    assert res.status_code == 400


def test_full_flow_register_verify_login(client, register_user):
    code = register_user()

    assert client.post("/verify", json={"email": "jan@example.com", "code": code, "password": PASSWORD}).status_code == 200
    res = client.post("/login", json={"email": "jan@example.com", "password": PASSWORD})

    assert res.status_code == 200
    body = res.json()
    assert body["email"] == "jan@example.com"
    assert isinstance(body["user_id"], int)


def test_verification_code_is_single_use(client, register_user):
    code = register_user()
    client.post("/verify", json={"email": "jan@example.com", "code": code, "password": PASSWORD})

    res = client.post("/verify", json={"email": "jan@example.com", "code": code, "password": PASSWORD})

    assert res.status_code == 400


def test_login_wrong_password(client, verified_user):
    verified_user()

    res = client.post("/login", json={"email": "jan@example.com", "password": "ZleHaslo1"})

    assert res.status_code == 400
    assert res.json()["detail"] == "Invalid email or password"


def test_login_unknown_email(client):
    res = client.post("/login", json={"email": "nikt@example.com", "password": "ZleHaslo1"})
    assert res.status_code == 400
    assert res.json()["detail"] == "Invalid email or password"
