from app.jobs.scheduler import JOB_ID, create_scheduler, run_price_check
from app.models import PriceAlert, PriceHistory


def test_job_checks_all_products_with_own_session(product, db_sessionmaker, mailer, fake_scraper, db):
    fake_scraper.price = 80.0

    run_price_check(db_sessionmaker, mailer=mailer, scraper=fake_scraper)

    assert db.query(PriceHistory).count() == 1
    assert db.query(PriceAlert).count() == 1
    assert len(mailer.sent["alerts"]) == 1


def test_job_survives_unexpected_error(db_sessionmaker, mailer, fake_scraper):
    def broken_factory():
        raise RuntimeError("baza nie odpowiada")

    run_price_check(broken_factory, mailer=mailer, scraper=fake_scraper)  # nie rzuca wyjatku


def test_scheduler_registers_job_with_interval():
    scheduler = create_scheduler(interval_minutes=15)
    job = scheduler.get_job(JOB_ID)
    assert job.trigger.interval.total_seconds() == 15 * 60
