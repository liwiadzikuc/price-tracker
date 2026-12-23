from app.models import PriceAlert, PriceHistory, Product


def test_add_product(client, product):
    assert product["name"] == "Buty"
    assert product["url"] == "https://example.com/buty"
    assert product["target_price"] == 100.0
    assert "id" in product and "created_at" in product


def test_add_product_for_unknown_user_returns_404(client):
    res = client.post(
        "/products",
        json={"name": "X", "url": "https://example.com", "target_price": 1, "user_id": 999},
    )
    assert res.status_code == 404


def test_list_products_only_for_given_user(client, verified_user, product):
    other = verified_user("ola@example.com")
    client.post(
        "/products",
        json={"name": "Kurtka", "url": "https://example.com/k", "target_price": 50, "user_id": other["user_id"]},
    )

    res = client.get(f"/products/{product['user']['user_id']}")

    assert res.status_code == 200
    assert [p["name"] for p in res.json()] == ["Buty"]


def test_list_products_empty(client):
    res = client.get("/products/12345")
    assert res.status_code == 200
    assert res.json() == []


def test_update_product_partial(client, product):
    res = client.put(f"/products/{product['id']}", json={"target_price": 80})

    assert res.status_code == 200
    body = res.json()
    assert body["target_price"] == 80
    assert body["name"] == "Buty"  # pola spoza zadania bez zmian


def test_update_missing_product_returns_404(client):
    assert client.put("/products/999", json={"name": "x"}).status_code == 404


def test_delete_product(client, product):
    res = client.delete(f"/products/{product['id']}")

    assert res.status_code == 200
    assert client.get(f"/products/{product['user']['user_id']}").json() == []


def test_delete_missing_product_returns_404(client):
    assert client.delete("/products/999").status_code == 404


def test_delete_product_removes_history_and_alerts(client, product, fake_scraper, db):
    fake_scraper.price = 90.0  # ponizej progu -> historia + alert
    client.get(f"/products/{product['id']}/check-price")

    client.delete(f"/products/{product['id']}")

    assert db.query(PriceHistory).count() == 0
    assert db.query(PriceAlert).count() == 0
    assert db.query(Product).count() == 0
