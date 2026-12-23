import asyncio
import logging

from apscheduler.schedulers.background import BackgroundScheduler
from sqlalchemy.orm import Session, sessionmaker

from app.api.deps import build_price_service, get_mailer, get_scraper
from app.integrations.mailer import EmailSender
from app.integrations.scraper import PriceScraper
from app.core.db import SessionLocal

logger = logging.getLogger(__name__)

JOB_ID = "price_checker"


def run_price_check(
    session_factory: sessionmaker[Session] = SessionLocal,
    mailer: EmailSender | None = None,
    scraper: PriceScraper | None = None,
) -> None:
    """Jeden przebieg: wlasna sesja bazy (poza zadaniem HTTP), wszystkie produkty.

    Bez argumentow uzywa prawdziwej bazy, SMTP i scrapera; testy podaja wlasne.
    """
    logger.info("Starting scheduled price check...")
    db = None
    try:
        db = session_factory()
        service = build_price_service(db, mailer=mailer or get_mailer(), scraper=scraper or get_scraper())
        # job dziala w osobnym watku APSchedulera - wlasna petla zdarzen
        asyncio.run(service.check_all())
    except Exception:
        logger.exception("Error during scheduled price check")
    finally:
        if db is not None:
            db.close()
        logger.info("Scheduled price check finished.")


def create_scheduler(interval_minutes: int) -> BackgroundScheduler:
    scheduler = BackgroundScheduler()
    scheduler.add_job(run_price_check, "interval", minutes=interval_minutes, id=JOB_ID, replace_existing=True)
    return scheduler
