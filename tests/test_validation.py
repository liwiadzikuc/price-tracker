import pytest

from app.models import Product, User
from tests.conftest import PASSWORD


def _errors(res):
    assert res.status_code == 422, res.text
    return " | ".join(e["msg"] for e in res.json()["detail"])


# ---------- rejestracja ----------

@pytest.mark.parametrize("email", ["", "jan", "jan@", "@example.com", "jan@example", "jan @example.com"])
def test_register_rejects_invalid_email(client, sent_emails, db, email):
    res = client.post("/register", json={"email": email, "password": PASSWORD})
    _errors(res)
    assert db.query(User).count() == 0
    assert sent_emails["verification"] == []


def test_register_rejects_too_long_email(client):
    email = "a" * 250 + "@example.com"
    _errors(client.post("/register", json={"email": email, "password": PASSWORD}))


def test_register_normalizes_email(client, db, register_user):
    register_user("  Jan.Kowalski@Example.COM ")
    assert db.query(User).one().email == "jan.kowalski@example.com"


def test_email_is_case_insensitive_for_whole_flow(client, verified_user):
    verified_user("Jan@Example.com")
    res = client.post("/login", json={"email": "JAN@example.COM", "password": PASSWORD})
    assert res.status_code == 200
    assert res.json()["email"] == "jan@example.com"


def test_cannot_register_same_email_with_different_case(client, verified_user):
    verified_user("jan@example.com")
    res = client.post("/register", json={"email": "JAN@example.com", "password": PASSWORD})
    assert res.status_code == 400
    assert res.json()["detail"] == "Email already registered"


def test_register_rejects_short_password(client, db):
    msg = _errors(client.post("/register", json={"email": "jan@example.com", "password": "1234567"}))
    assert "8" in msg
    assert db.query(User).count() == 0


def test_register_rejects_password_over_72_bytes(client):
    msg = _errors(client.post("/register", json={"email": "jan@example.com", "password": "a" * 73}))
    assert "72" in msg


def test_password_limit_counts_bytes_not_characters(client, register_user):
    register_user(password="ą" * 36)  # 36 znakow = 72 bajty w UTF-8: jeszcze OK
    res = client.post("/register", json={"email": "ola@example.com", "password": "ą" * 37})
    _errors(res)


# ---------- logowanie / weryfikacja ----------

def test_login_with_too_long_password_is_422_not_500(client, verified_user):
    verified_user()
    client.headers.pop("Authorization")
    _errors(client.post("/login", json={"email": "jan@example.com", "password": "a" * 100}))


@pytest.mark.parametrize("endpoint", ["/login", "/resend-code", "/verify"])
def test_other_auth_endpoints_validate_email(client, endpoint):
    body = {"email": "jan", "password": PASSWORD, "code": "123456"}
    _errors(client.post(endpoint, json=body))


@pytest.mark.parametrize("code", ["12345", "1234567", "abcdef", "12 456", ""])
def test_verify_rejects_malformed_code(client, register_user, code):
    register_user()
    _errors(client.post("/verify", json={"email": "jan@example.com", "code": code, "password": PASSWORD}))


def test_verify_accepts_code_with_surrounding_spaces(client, register_user):
    code = register_user()
    res = client.post("/verify", json={"email": "jan@example.com", "code": f" {code} ", "password": PASSWORD})
    assert res.status_code == 200


# ---------- produkt: dodawanie ----------

VALID_PRODUCT = {"name": "Buty", "url": "https://example.com/buty", "target_price": 100.0}


@pytest.mark.parametrize(
    "field, value",
    [
        ("target_price", 0),
        ("target_price", -5),
        ("target_price", 10_000_001),
        ("target_price", "sto"),
        ("target_price", None),
        ("name", ""),
        ("name", "   "),
        ("name", "x" * 201),
        ("url", "example.com/buty"),
        ("url", "ftp://example.com/buty"),
        ("url", "javascript:alert(1)"),
        ("url", "file:///etc/passwd"),
        ("url", "https://"),
        ("url", "https://example.com/bu ty"),
        ("url", "https://example.com/" + "a" * 2048),
    ],
)
def test_add_product_rejects_invalid_data(client, verified_user, db, field, value):
    verified_user()
    res = client.post("/products", json={**VALID_PRODUCT, field: value})
    _errors(res)
    assert db.query(Product).count() == 0


@pytest.mark.parametrize("missing", ["name", "url", "target_price"])
def test_add_product_requires_all_fields(client, verified_user, missing):
    verified_user()
    data = {k: v for k, v in VALID_PRODUCT.items() if k != missing}
    _errors(client.post("/products", json=data))


def test_add_product_rejects_infinite_price(client, verified_user):
    verified_user()
    body = '{"name": "Buty", "url": "https://example.com/buty", "target_price": 1e999}'
    res = client.post("/products", content=body, headers={"Content-Type": "application/json"})
    _errors(res)  # wczesniej 500: odpowiedz 422 powtarzala "inf", ktorego nie da sie zapisac w JSON


def test_validation_errors_do_not_echo_input(client):
    """422 nie odsyla wpisanych wartosci (tu: hasla) - tylko gdzie i co jest zle."""
    res = client.post("/register", json={"email": "jan@example.com", "password": "tajne12"})
    assert res.status_code == 422
    assert "tajne12" not in res.text
    error = res.json()["detail"][0]
    assert error["loc"] == ["body", "password"]
    assert set(error) == {"loc", "msg", "type"}


def test_add_product_strips_whitespace(client, verified_user):
    verified_user()
    res = client.post("/products", json={"name": "  Buty  ", "url": " https://example.com/buty ", "target_price": 99.5})
    assert res.status_code == 200
    assert res.json()["name"] == "Buty"
    assert res.json()["url"] == "https://example.com/buty"


def test_add_product_accepts_http_and_uppercase_scheme(client, verified_user):
    verified_user()
    for url in ["http://sklep.pl/p/1", "HTTPS://sklep.pl/p/2?kolor=czarny#opis"]:
        res = client.post("/products", json={**VALID_PRODUCT, "url": url})
        assert res.status_code == 200, res.text


# ---------- produkt: edycja ----------

@pytest.mark.parametrize("field", ["name", "url", "target_price"])
def test_update_with_null_is_422_not_500(client, product, field):
    res = client.put(f"/products/{product['id']}", json={field: None})
    msg = _errors(res)
    assert field in msg


def test_update_rejects_invalid_values(client, product):
    _errors(client.put(f"/products/{product['id']}", json={"target_price": -1}))
    _errors(client.put(f"/products/{product['id']}", json={"url": "nie-url"}))
    _errors(client.put(f"/products/{product['id']}", json={"name": ""}))


def test_failed_update_changes_nothing(client, product, db):
    client.put(f"/products/{product['id']}", json={"name": "Nowa nazwa", "target_price": -1})
    db.expire_all()
    stored = db.get(Product, product["id"])
    assert stored.name == "Buty"
    assert stored.target_price == 100.0


def test_partial_update_still_works(client, product):
    res = client.put(f"/products/{product['id']}", json={"target_price": 80})
    assert res.status_code == 200
    assert res.json()["target_price"] == 80
    assert res.json()["name"] == "Buty"

