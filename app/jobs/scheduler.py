import asyncio
import logging
from datetime import datetime, timezone

from apscheduler.schedulers.background import BackgroundScheduler
from sqlalchemy.orm import Session, sessionmaker

from app.api.deps import build_auth_service, build_price_service, get_auth_throttle, get_mailer, get_scraper
from app.core.clock import Clock, utcnow
from app.integrations.mailer import EmailSender
from app.integrations.scraper import PriceScraper
from app.core.db import SessionLocal

logger = logging.getLogger(__name__)

JOB_ID = "price_checker"
SESSION_CLEANUP_JOB_ID = "session_cleanup"
SESSION_CLEANUP_INTERVAL_HOURS = 24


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


def run_session_cleanup(session_factory: sessionmaker[Session] = SessionLocal, clock: Clock = utcnow) -> None:
    """Usuwa wygasle sesje logowania (raz na dobe i przy starcie aplikacji)."""
    db = None
    try:
        db = session_factory()
        service = build_auth_service(db, mailer=get_mailer(), clock=clock, throttle=get_auth_throttle())
        deleted = service.purge_expired_sessions()
        logger.info("Session cleanup: removed %d expired sessions", deleted)
    except Exception:
        logger.exception("Error during session cleanup")
    finally:
        if db is not None:
            db.close()


def create_scheduler(interval_minutes: int) -> BackgroundScheduler:
    scheduler = BackgroundScheduler()
    scheduler.add_job(run_price_check, "interval", minutes=interval_minutes, id=JOB_ID, replace_existing=True)
    scheduler.add_job(
        run_session_cleanup,
        "interval",
        hours=SESSION_CLEANUP_INTERVAL_HOURS,
        id=SESSION_CLEANUP_JOB_ID,
        replace_existing=True,
        next_run_time=datetime.now(timezone.utc),
    )
    return scheduler
