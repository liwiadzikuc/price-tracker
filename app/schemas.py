import math
from datetime import datetime, timezone
from typing import Annotated, Optional
from urllib.parse import urlsplit

from pydantic import AfterValidator, BaseModel, ConfigDict, EmailStr, Field, StringConstraints, model_validator

from app.core.net import ALLOWED_PORTS, is_obviously_internal_host

EMAIL_MAX_LENGTH = 254
PASSWORD_MIN_LENGTH = 8
PASSWORD_MAX_BYTES = 72
NAME_MAX_LENGTH = 200
URL_MAX_LENGTH = 2048
PRICE_MAX = 10_000_000


# ---------- e-mail i haslo ----------

# Male litery, zeby Jan@x.pl i jan@x.pl to bylo jedno konto (w bazie adresy sa zawsze malymi).
Email = Annotated[EmailStr, Field(max_length=EMAIL_MAX_LENGTH), AfterValidator(str.lower)]


def _fits_bcrypt(password: str) -> str:
    if len(password.encode("utf-8")) > PASSWORD_MAX_BYTES:
        raise ValueError(f"Password is too long (max {PASSWORD_MAX_BYTES} bytes)")
    return password


Password = Annotated[str, Field(min_length=PASSWORD_MIN_LENGTH), AfterValidator(_fits_bcrypt)]

VerificationCode = Annotated[str, StringConstraints(strip_whitespace=True, pattern=r"^\d{6}$")]


# ---------- produkt ----------

def _http_url(url: str) -> str:
    if any(ch.isspace() for ch in url):
        raise ValueError("URL cannot contain spaces")
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise ValueError("URL must start with http:// or https:// and contain a domain")
    # Szybkie odrzucenie bez DNS (pelne sprawdzenie robi scraper przy kazdym pobraniu)
    if is_obviously_internal_host(parts.hostname):
        raise ValueError("URL must point to a public website, not a local or internal address")
    if parts.port is not None and parts.port not in ALLOWED_PORTS:
        raise ValueError("URL cannot use a custom port")
    if parts.username or parts.password:
        raise ValueError("URL cannot contain a username or password")
    return url


def _finite(value: float) -> float:
    if not math.isfinite(value):
        raise ValueError("Price must be a finite number")
    return value


ProductName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=NAME_MAX_LENGTH)]
ProductUrl = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=URL_MAX_LENGTH),
    AfterValidator(_http_url),
]
TargetPrice = Annotated[float, Field(gt=0, le=PRICE_MAX), AfterValidator(_finite)]


# ---------- odpowiedzi ----------

def _as_utc(value: datetime) -> datetime:
    # SQLite (testy) zwraca daty bez strefy, Postgres - w strefie sesji; w API zawsze UTC ("...Z")
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


UtcDatetime = Annotated[datetime, AfterValidator(_as_utc)]


# ---------- uzytkownik ----------

class UserBase(BaseModel):
    email: str


class UserCreate(BaseModel):
    email: Email
    password: Password


class UserRead(UserBase):
    id: int
    model_config = ConfigDict(from_attributes=True)


class UserLogin(BaseModel):
    email: Email
    password: Password


class VerifyCode(BaseModel):
    email: Email
    code: VerificationCode
    password: Password


class ResendCode(BaseModel):
    email: Email


class PasswordResetRequest(BaseModel):
    email: Email


class PasswordResetConfirm(BaseModel):
    email: Email
    code: VerificationCode
    new_password: Password


# ---------- produkt ----------

class ProductBase(BaseModel):
    name: str
    url: str
    target_price: float


class ProductCreate(BaseModel):
    name: ProductName
    url: ProductUrl
    target_price: TargetPrice


class ProductRead(ProductBase):
    id: int
    created_at: UtcDatetime

    model_config = ConfigDict(from_attributes=True)


class ProductUpdate(BaseModel):
    """Czesciowa edycja: pomijasz pole = bez zmian. Jawny null jest bledem (kolumny sa NOT NULL)."""

    name: Optional[ProductName] = None
    url: Optional[ProductUrl] = None
    target_price: Optional[TargetPrice] = None

    @model_validator(mode="after")
    def _no_explicit_nulls(self):
        nulls = sorted(field for field in self.model_fields_set if getattr(self, field) is None)
        if nulls:
            raise ValueError(f"Fields cannot be null: {', '.join(nulls)}")
        return self


# ---------- ceny ----------

class PriceHistoryRead(BaseModel):
    price: float
    checked_at: UtcDatetime

    model_config = ConfigDict(from_attributes=True)


class PriceAlertRead(BaseModel):
    id: int
    price: float
    created_at: UtcDatetime

    model_config = ConfigDict(from_attributes=True)


class PriceCheckRead(BaseModel):
    product_id: int
    name: str
    url: str
    current_price: float
