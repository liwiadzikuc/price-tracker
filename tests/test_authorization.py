"""Autoryzacja: token sesji z /login i dostep tylko do wlasnych produktow."""
import pytest

from app.models import Product
from tests.conftest import PASSWORD, auth

PROTECTED = [
    ("get", "/products"),
    ("post", "/products"),
    ("put", "/products/{id}"),
    ("delete", "/products/{id}"),
    ("get", "/products/{id}/check-price"),
    ("get", "/products/{id}/history"),
    ("get", "/products/{id}/alerts"),
]
NEW_PRODUCT = {"name": "Kurtka", "url": "https://example.com/k", "target_price": 50}


def _call(client, method, path, product_id, headers=None):
    kwargs = {"headers": headers} if headers is not None else {}
    if method in ("post", "put"):
        kwargs["json"] = NEW_PRODUCT
    return getattr(client, method)(path.format(id=product_id), **kwargs)


# ---------- logowanie, token, wylogowanie ----------

def test_login_returns_bearer_token(client, verified_user):
    user = verified_user()
    assert user["token_type"] == "bearer"
    assert len(user["access_token"]) >= 40
    assert user["email"] == "jan@example.com"


def test_each_login_gets_own_token(client, verified_user):
    """Kilka urzadzen naraz: kazde logowanie to osobna, rownolegle wazna sesja."""
    first = verified_user()
    second = client.post("/login", json={"email": "jan@example.com", "password": PASSWORD}).json()

    assert first["access_token"] != second["access_token"]
    assert client.get("/products", headers=auth(first)).status_code == 200
    assert client.get("/products", headers=auth(second)).status_code == 200


def test_token_is_not_stored_in_plain_text(client, verified_user, db):
    from app.models import AuthSession

    user = verified_user()
    stored = db.query(AuthSession).one()
    assert stored.token_hash != user["access_token"]
    assert user["access_token"] not in stored.token_hash


def test_logout_revokes_token(client, verified_user):
    user = verified_user()

    assert client.post("/logout", headers=auth(user)).status_code == 200

    res = client.get("/products", headers=auth(user))
    assert res.status_code == 401


def test_logout_without_token_is_harmless(client):
    client.headers.pop("Authorization", None)
    assert client.post("/logout").status_code == 200


def test_token_expires_after_7_days(client, verified_user, clock):
    user = verified_user()

    clock.advance(days=6, hours=23)
    assert client.get("/products", headers=auth(user)).status_code == 200

    clock.advance(hours=1)
    assert client.get("/products", headers=auth(user)).status_code == 401


# ---------- brak / zly token ----------

@pytest.mark.parametrize("method, path", PROTECTED)
def test_protected_endpoints_require_token(client, product, method, path):
    client.headers.pop("Authorization")

    res = _call(client, method, path, product["id"])

    assert res.status_code == 401
    assert res.headers["WWW-Authenticate"] == "Bearer"


@pytest.mark.parametrize("header", ["Bearer zly-token", "Bearer ", "Basic abc", "zly-token"])
def test_invalid_token_rejected(client, product, header):
    res = client.get("/products", headers={"Authorization": header})
    assert res.status_code == 401


# ---------- cudze produkty ----------

@pytest.mark.parametrize("method, path", [p for p in PROTECTED if "{id}" in p[1]])
def test_cannot_touch_someone_elses_product(client, product, verified_user, fake_scraper, method, path, db):
    fake_scraper.price = 1.0
    intruder = verified_user("intruz@example.com")

    res = _call(client, method, path, product["id"], headers=auth(intruder))

    assert res.status_code == 404  # 404, nie 403 - nie zdradzamy, ze produkt istnieje
    db.expire_all()
    stored = db.get(Product, product["id"])
    assert stored is not None and stored.name == "Buty"
    assert fake_scraper.calls == []


def test_product_is_created_for_logged_in_user_not_body_user_id(client, verified_user, db):
    """user_id w tresci zadania jest ignorowany - wlasciciel zawsze pochodzi z tokenu."""
    victim = verified_user("ofiara@example.com")
    attacker = verified_user("intruz@example.com")

    res = client.post("/products", json={**NEW_PRODUCT, "user_id": victim["user_id"]}, headers=auth(attacker))

    assert res.status_code == 200
    assert db.get(Product, res.json()["id"]).user_id == attacker["user_id"]
    assert client.get("/products", headers=auth(victim)).json() == []


def test_history_of_missing_product_is_404(client, verified_user):
    verified_user()
    assert client.get("/products/999/history").status_code == 404
    assert client.get("/products/999/alerts").status_code == 404


# ---------- usuniete endpointy ----------

def test_public_scheduler_trigger_removed(client):
    assert client.get("/run-scheduler-once").status_code == 404


def test_old_list_by_user_id_removed(client, product):
    """Dawne GET /products/{user_id} pozwalalo podejrzec produkty dowolnego uzytkownika."""
    assert client.get(f"/products/{product['user']['user_id']}").status_code in (404, 405)
