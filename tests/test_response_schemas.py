import threading

import pytest
from sqlalchemy import event
from sqlalchemy.engine import Engine

from app.models import Product

# ---------- schematy odpowiedzi ----------


def test_history_shape_and_utc_dates(client, product, fake_scraper):
    fake_scraper.price = 150.0
    client.get(f"/products/{product['id']}/check-price")

    history = client.get(f"/products/{product['id']}/history").json()

    assert len(history) == 1
    assert set(history[0]) == {"price", "checked_at"}
    assert history[0]["price"] == 150.0
    assert history[0]["checked_at"].endswith("Z")  # zawsze UTC, niezaleznie od bazy


def test_alerts_shape_and_utc_dates(client, product, fake_scraper):
    fake_scraper.price = 50.0
    client.get(f"/products/{product['id']}/check-price")

    alerts = client.get(f"/products/{product['id']}/alerts").json()

    assert len(alerts) == 1
    assert set(alerts[0]) == {"id", "price", "created_at"}
    assert alerts[0]["created_at"].endswith("Z")


def test_product_created_at_is_utc(product):
    assert product["created_at"].endswith("Z")


def test_check_price_shape(client, product, fake_scraper):
    fake_scraper.price = 120.0
    res = client.get(f"/products/{product['id']}/check-price")
    assert res.json() == {
        "product_id": product["id"],
        "name": "Buty",
        "url": "https://example.com/buty",
        "current_price": 120.0,
    }


@pytest.mark.parametrize(
    "path, schema",
    [
        ("/products/{id}/history", "PriceHistoryRead"),
        ("/products/{id}/alerts", "PriceAlertRead"),
        ("/products/{id}/check-price", "PriceCheckRead"),
    ],
)
def test_responses_documented_in_openapi(client, path, schema):
    spec = client.get("/openapi.json").json()
    response = spec["paths"][path]["get"]["responses"]["200"]["content"]["application/json"]["schema"]
    assert schema in str(response)


# ---------- baza nie blokuje petli zdarzen ----------


@pytest.fixture
def query_threads():
    """Zbiera ID watkow, z ktorych poszlo jakiekolwiek zapytanie SQL."""
    threads = []

    def record(*args):
        threads.append(threading.get_ident())

    event.listen(Engine, "before_cursor_execute", record)
    yield threads
    event.remove(Engine, "before_cursor_execute", record)


@pytest.fixture
def loop_thread(fake_scraper):
    """ID watku petli zdarzen - zapisuje je scraper, bo jest async i dziala w petli."""
    seen = {}

    def handler(url):
        seen["id"] = threading.get_ident()
        return 50.0  # ponizej progu -> zapis historii, alertu i mail

    fake_scraper.handler = handler
    return seen


def test_check_price_makes_no_queries_on_event_loop(client, product, loop_thread, query_threads, sent_emails):
    res = client.get(f"/products/{product['id']}/check-price")

    assert res.status_code == 200
    assert len(sent_emails["alerts"]) == 1
    assert query_threads  # zapytania byly...
    assert loop_thread["id"] not in query_threads  # ...ale zadne w watku petli


def test_scheduler_makes_no_queries_on_event_loop(client, product, run_scheduler, loop_thread, query_threads):
    run_scheduler()

    assert query_threads
    assert loop_thread["id"] not in query_threads


# ---------- produkt usuniety w trakcie sprawdzania ----------


def test_product_deleted_while_scraping(client, product, fake_scraper, db_sessionmaker):
    def delete_then_return_price(url):
        with db_sessionmaker() as other:
            other.delete(other.get(Product, product["id"]))
            other.commit()
        return 50.0

    fake_scraper.handler = delete_then_return_price

    res = client.get(f"/products/{product['id']}/check-price")

    assert res.status_code == 404
