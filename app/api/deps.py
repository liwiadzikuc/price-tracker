from fastapi import Depends
from sqlalchemy.orm import Session

from app.core.clock import Clock, utcnow
from app.core.config import get_settings
from app.core.db import get_db
from app.integrations.mailer import EmailSender, SmtpEmailSender
from app.integrations.scraper import DefaultPriceScraper, PriceScraper
from app.repositories.prices import PriceRepository
from app.repositories.products import ProductRepository
from app.repositories.users import UserRepository
from app.services.auth import AuthService
from app.services.prices import PriceService
from app.services.products import ProductService


# ---------- integracje ----------

def get_mailer() -> EmailSender:
    return SmtpEmailSender(get_settings())


def get_scraper() -> PriceScraper:
    return DefaultPriceScraper(get_settings().openai_api_key)


def get_clock() -> Clock:
    return utcnow


# ---------- serwisy ----------
# build_* to zwykle funkcje (uzywa ich tez scheduler, ktory dziala poza zadaniem HTTP);
# get_* to te same funkcje opakowane w Depends dla endpointow.

def build_price_service(db: Session, mailer: EmailSender, scraper: PriceScraper) -> PriceService:
    return PriceService(
        products=ProductRepository(db),
        prices=PriceRepository(db),
        users=UserRepository(db),
        mailer=mailer,
        scraper=scraper,
    )


def get_auth_service(
    db: Session = Depends(get_db),
    mailer: EmailSender = Depends(get_mailer),
    clock: Clock = Depends(get_clock),
) -> AuthService:
    return AuthService(users=UserRepository(db), mailer=mailer, clock=clock)


def get_product_service(db: Session = Depends(get_db)) -> ProductService:
    return ProductService(products=ProductRepository(db), users=UserRepository(db), prices=PriceRepository(db))


def get_price_service(
    db: Session = Depends(get_db),
    mailer: EmailSender = Depends(get_mailer),
    scraper: PriceScraper = Depends(get_scraper),
) -> PriceService:
    return build_price_service(db, mailer, scraper)
