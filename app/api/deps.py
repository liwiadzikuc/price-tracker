from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.core.clock import Clock, utcnow
from app.core.config import get_settings
from app.core.db import get_db
from app.integrations.mailer import EmailSender, SmtpEmailSender
from app.integrations.scraper import DefaultPriceScraper, PriceScraper
from app.repositories.password_resets import PasswordResetRepository
from app.repositories.prices import PriceRepository
from app.repositories.products import ProductRepository
from app.repositories.sessions import SessionRepository
from app.repositories.users import UserRepository
from app.services.auth import AuthService
from app.services.errors import UnauthorizedError
from app.services.prices import PriceService
from app.services.rate_limit import AuthThrottle
from app.services.products import ProductService


# ---------- integracje ----------

def get_mailer() -> EmailSender:
    return SmtpEmailSender(get_settings())


def get_scraper() -> PriceScraper:
    settings = get_settings()
    return DefaultPriceScraper(
        settings.openai_api_key,
        headless=settings.selenium_headless,
        timeout=settings.selenium_timeout_seconds,
        browser_path=settings.chrome_binary_path,
        driver_path=settings.chromedriver_path,
    )


def get_clock() -> Clock:
    return utcnow


# jeden obiekt na caly proces - liczniki prob musza przetrwac miedzy zadaniami
_auth_throttle = AuthThrottle()


def get_auth_throttle() -> AuthThrottle:
    return _auth_throttle


def get_client_ip(request: Request) -> str:
    # Za reverse proxy (nginx, Docker) to bedzie IP proxy - wtedy uvicorn trzeba uruchomic z
    # --proxy-headers --forwarded-allow-ips=<ip proxy>, zeby request.client bral IP z X-Forwarded-For.
    return request.client.host if request.client else "unknown"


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


def build_auth_service(db: Session, mailer: EmailSender, clock: Clock, throttle: AuthThrottle) -> AuthService:
    return AuthService(
        users=UserRepository(db),
        sessions=SessionRepository(db),
        mailer=mailer,
        clock=clock,
        throttle=throttle,
        resets=PasswordResetRepository(db),
    )


def get_auth_service(
    db: Session = Depends(get_db),
    mailer: EmailSender = Depends(get_mailer),
    clock: Clock = Depends(get_clock),
    throttle: AuthThrottle = Depends(get_auth_throttle),
) -> AuthService:
    return build_auth_service(db, mailer, clock, throttle)


def get_product_service(db: Session = Depends(get_db)) -> ProductService:
    return ProductService(products=ProductRepository(db), prices=PriceRepository(db))


def get_price_service(
    db: Session = Depends(get_db),
    mailer: EmailSender = Depends(get_mailer),
    scraper: PriceScraper = Depends(get_scraper),
) -> PriceService:
    return build_price_service(db, mailer, scraper)


# ---------- zalogowany uzytkownik ----------

# auto_error=False: brak naglowka obslugujemy sami, zeby odpowiedz 401 miala ten sam format co inne bledy
bearer_scheme = HTTPBearer(auto_error=False)


def get_bearer_token(credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme)) -> str | None:
    return credentials.credentials if credentials else None


def get_current_user(
    token: str | None = Depends(get_bearer_token),
    auth: AuthService = Depends(get_auth_service),
):
    """Uzytkownik z naglowka Authorization: Bearer <token>. Bez waznego tokenu -> 401."""
    if not token:
        raise UnauthorizedError("Not authenticated")
    return auth.authenticate(token)

