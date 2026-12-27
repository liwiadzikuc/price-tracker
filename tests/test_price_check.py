from app.models import PriceAlert, PriceHistory, Product


# ---------- GET /products/{id}/check-price ----------

def test_check_price_above_target_saves_history_without_alert(client, product, fake_scraper, sent_emails, db):
    fake_scraper.price = 150.0

    res = client.get(f"/products/{product['id']}/check-price")

    assert res.status_code == 200
    assert res.json()["current_price"] == 150.0
    assert fake_scraper.calls == ["https://example.com/buty"]
    assert db.query(PriceHistory).count() == 1
    assert db.query(PriceAlert).count() == 0
    assert sent_emails["alerts"] == []


def test_check_price_below_target_creates_alert_and_sends_email(client, product, fake_scraper, sent_emails, db):
    fake_scraper.price = 99.99

    res = client.get(f"/products/{product['id']}/check-price")

    assert res.status_code == 200
    assert db.query(PriceAlert).one().price == 99.99
    assert len(sent_emails["alerts"]) == 1
    alert = sent_emails["alerts"][0]
    assert alert["email"] == "jan@example.com"
    assert alert["price"] == 99.99
    assert alert["target_price"] == 100.0


def test_check_price_equal_to_target_triggers_alert(client, product, fake_scraper, sent_emails):
    fake_scraper.price = 100.0
    client.get(f"/products/{product['id']}/check-price")
    assert len(sent_emails["alerts"]) == 1


def test_check_price_when_scraper_fails(client, product, fake_scraper, db):
    fake_scraper.price = None

    res = client.get(f"/products/{product['id']}/check-price")

    assert res.status_code == 400
    assert db.query(PriceHistory).count() == 0


def test_check_price_missing_product(client, verified_user, fake_scraper):
    verified_user()
    assert client.get("/products/999/check-price").status_code == 404
    assert fake_scraper.calls == []


def test_history_and_alerts_endpoints(client, product, fake_scraper):
    for price in (120.0, 95.0):
        fake_scraper.price = price
        client.get(f"/products/{product['id']}/check-price")

    history = client.get(f"/products/{product['id']}/history").json()
    alerts = client.get(f"/products/{product['id']}/alerts").json()

    assert [h["price"] for h in history] == [120.0, 95.0]
    assert all(h["checked_at"] for h in history)
    assert [a["price"] for a in alerts] == [95.0]


# ---------- scheduler ----------

def test_scheduler_saves_history_for_every_product(client, run_scheduler, product, fake_scraper, db):
    fake_scraper.price = 150.0

    run_scheduler()

    assert db.query(PriceHistory).count() == 1


def test_scheduler_skips_product_when_scraper_fails(client, run_scheduler, product, fake_scraper, db):
    fake_scraper.price = None
    run_scheduler()
    assert db.query(PriceHistory).count() == 0


def test_scheduler_sends_alert_when_price_below_target(client, run_scheduler, product, fake_scraper, sent_emails, db):
    fake_scraper.price = 50.0

    run_scheduler()

    assert len(sent_emails["alerts"]) == 1
    assert sent_emails["alerts"][0]["email"] == "jan@example.com"
    assert db.query(PriceAlert).count() == 1


def _add_product(client, name, target_price):
    res = client.post(
        "/products",
        json={"name": name, "url": f"https://example.com/{name}", "target_price": target_price},
    )
    assert res.status_code == 200, res.text
    return res.json()


def test_scheduler_persists_alert_for_last_product(client, run_scheduler, product, fake_scraper, sent_emails, db):
    last = _add_product(client, "Kurtka", 95.0)
    fake_scraper.price = 90.0

    run_scheduler()

    alerts = {a.product_id for a in db.query(PriceAlert).all()}
    assert alerts == {product["id"], last["id"]}
    assert db.query(PriceHistory).count() == 2
    assert len(sent_emails["alerts"]) == 2


def test_scheduler_error_in_one_product_does_not_break_others(client, run_scheduler, product, fake_scraper, db):
    second = _add_product(client, "Kurtka", 50.0)

    def flaky_scrape(url):
        if url.endswith("/buty"):
            raise RuntimeError("strona nie odpowiada")
        return 70.0

    fake_scraper.handler = flaky_scrape

    run_scheduler()

    history = db.query(PriceHistory).all()
    assert [(h.product_id, h.price) for h in history] == [(second["id"], 70.0)]
    assert db.query(Product).count() == 2


# ---------- alert tylko przy przekroczeniu progu ----------

def _check(client, product_id, fake_scraper, price):
    fake_scraper.price = price
    res = client.get(f"/products/{product_id}/check-price")
    assert res.status_code == 200, res.text


def test_no_repeated_alert_while_price_stays_below_target(client, product, fake_scraper, sent_emails, db):
    for price in (90.0, 85.0, 90.0):
        _check(client, product["id"], fake_scraper, price)

    assert len(sent_emails["alerts"]) == 1
    assert sent_emails["alerts"][0]["price"] == 90.0
    assert [a.price for a in db.query(PriceAlert).all()] == [90.0]
    assert db.query(PriceHistory).count() == 3  # historia zapisuje sie zawsze


def test_alert_again_after_price_goes_back_above_target(client, product, fake_scraper, sent_emails):
    for price in (90.0, 120.0, 95.0):
        _check(client, product["id"], fake_scraper, price)

    assert [a["price"] for a in sent_emails["alerts"]] == [90.0, 95.0]


def test_price_equal_to_target_does_not_reset_alert(client, product, fake_scraper, sent_emails):
    for price in (90.0, 100.0, 95.0):
        _check(client, product["id"], fake_scraper, price)

    assert len(sent_emails["alerts"]) == 1


def test_scheduler_does_not_repeat_alert_every_run(client, run_scheduler, product, fake_scraper, sent_emails, db):
    fake_scraper.price = 50.0

    for _ in range(3):
        run_scheduler()

    assert len(sent_emails["alerts"]) == 1
    assert db.query(PriceAlert).count() == 1


def test_changing_target_price_rearms_alert(client, product, fake_scraper, sent_emails):
    _check(client, product["id"], fake_scraper, 90.0)

    client.put(f"/products/{product['id']}", json={"target_price": 80.0})
    _check(client, product["id"], fake_scraper, 90.0)  # powyzej nowego progu - cisza
    _check(client, product["id"], fake_scraper, 75.0)  # przekroczenie nowego progu - alert

    assert [a["price"] for a in sent_emails["alerts"]] == [90.0, 75.0]


def test_editing_other_fields_keeps_alert_state(client, product, fake_scraper, sent_emails):
    _check(client, product["id"], fake_scraper, 90.0)

    client.put(f"/products/{product['id']}", json={"name": "Nowe buty"})
    _check(client, product["id"], fake_scraper, 90.0)

    assert len(sent_emails["alerts"]) == 1


# ---------- mail z alertem nie blokuje petli zdarzen (#7) ----------

def _record_threads(monkeypatch, mailer, fake_scraper):
    """Zapisuje watek petli zdarzen (scraper jest async) i watek, w ktorym poszedl mail."""
    import threading

    threads = {}
    original_send = mailer.send_price_alert

    def handler(url):
        threads["loop"] = threading.get_ident()
        return 50.0

    def send(**kwargs):
        threads["mail"] = threading.get_ident()
        return original_send(**kwargs)

    fake_scraper.handler = handler
    monkeypatch.setattr(mailer, "send_price_alert", send)
    return threads


def test_check_price_sends_alert_mail_off_the_event_loop(client, product, fake_scraper, mailer, sent_emails, monkeypatch):
    threads = _record_threads(monkeypatch, mailer, fake_scraper)

    client.get(f"/products/{product['id']}/check-price")

    assert len(sent_emails["alerts"]) == 1
    assert threads["mail"] != threads["loop"]


def test_scheduler_sends_alert_mail_off_the_event_loop(client, run_scheduler, product, fake_scraper, mailer, sent_emails, monkeypatch):
    threads = _record_threads(monkeypatch, mailer, fake_scraper)

    run_scheduler()

    assert len(sent_emails["alerts"]) == 1
    assert threads["mail"] != threads["loop"]


def test_alert_is_saved_before_mail_is_sent(client, product, fake_scraper, mailer, db_sessionmaker, monkeypatch):
    seen = {}
    fake_scraper.price = 50.0

    def send(**kwargs):
        with db_sessionmaker() as other_session:  # inna sesja widzi tylko zacommitowane dane
            seen["alerts"] = other_session.query(PriceAlert).count()
        return True

    monkeypatch.setattr(mailer, "send_price_alert", send)
    client.get(f"/products/{product['id']}/check-price")

    assert seen["alerts"] == 1
