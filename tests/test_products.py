from app.models import PriceAlert, PriceHistory, Product
from tests.conftest import auth


def test_add_product(client, product):
    assert product["name"] == "Buty"
    assert product["url"] == "https://example.com/buty"
    assert product["target_price"] == 100.0
    assert "id" in product and "created_at" in product


def test_list_products_only_own(client, verified_user, product):
    verified_user("ola@example.com")  # od teraz klient dziala jako Ola
    client.post("/products", json={"name": "Kurtka", "url": "https://example.com/k", "target_price": 50})

    jan = client.get("/products", headers=auth(product["user"]))
    ola = client.get("/products")

    assert [p["name"] for p in jan.json()] == ["Buty"]
    assert [p["name"] for p in ola.json()] == ["Kurtka"]


def test_list_products_empty(client, verified_user):
    verified_user()
    res = client.get("/products")
    assert res.status_code == 200
    assert res.json() == []


def test_update_product_partial(client, product):
    res = client.put(f"/products/{product['id']}", json={"target_price": 80})

    assert res.status_code == 200
    body = res.json()
    assert body["target_price"] == 80
    assert body["name"] == "Buty"  # pola spoza zadania bez zmian


def test_update_missing_product_returns_404(client, verified_user):
    verified_user()
    assert client.put("/products/999", json={"name": "x"}).status_code == 404


def test_delete_product(client, product):
    res = client.delete(f"/products/{product['id']}")

    assert res.status_code == 200
    assert client.get("/products").json() == []


def test_delete_missing_product_returns_404(client, verified_user):
    verified_user()
    assert client.delete("/products/999").status_code == 404


def test_delete_product_removes_history_and_alerts(client, product, fake_scraper, db):
    fake_scraper.price = 90.0  # ponizej progu -> historia + alert
    client.get(f"/products/{product['id']}/check-price")

    client.delete(f"/products/{product['id']}")

    assert db.query(PriceHistory).count() == 0
    assert db.query(PriceAlert).count() == 0
    assert db.query(Product).count() == 0
