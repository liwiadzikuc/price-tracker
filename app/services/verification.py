"""Reguly kodow weryfikacyjnych - czysta logika na obiekcie User, bez bazy i bez zegara.

Zabezpieczenia:
- kod wazny CODE_TTL,
- MAX_ATTEMPTS blednych prob na kod, potem trzeba poprosic o nowy,
- miedzy wysylkami co najmniej RESEND_COOLDOWN,
- najwyzej MAX_SENDS_PER_WINDOW wysylek na SEND_WINDOW (liczy sie tez mail z rejestracji).

Funkcje tylko zmieniaja pola obiektu; zapis do bazy robi AuthService.
"""
import math
import secrets
from datetime import datetime, timedelta, timezone
from enum import Enum

from app.models import User

CODE_TTL = timedelta(minutes=15)
MAX_ATTEMPTS = 5
RESEND_COOLDOWN = timedelta(seconds=60)
SEND_WINDOW = timedelta(hours=1)
MAX_SENDS_PER_WINDOW = 5


def _utc(dt: datetime | None) -> datetime | None:
    # SQLite (testy) zwraca daty bez strefy - traktujemy je jako UTC
    if dt is not None and dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt


class VerifyResult(Enum):
    OK = "ok"
    INVALID = "invalid"
    EXPIRED = "expired"
    TOO_MANY_ATTEMPTS = "too_many_attempts"


def seconds_until_can_send(user: User, now: datetime) -> int:
    """0 = mozna wyslac kod teraz; w przeciwnym razie ile sekund trzeba poczekac."""
    waits = []

    sent_at = _utc(user.verification_sent_at)
    if sent_at and now < sent_at + RESEND_COOLDOWN:
        waits.append(sent_at + RESEND_COOLDOWN - now)

    window_start = _utc(user.verification_window_start)
    if (
        window_start
        and now < window_start + SEND_WINDOW
        and user.verification_send_count >= MAX_SENDS_PER_WINDOW
    ):
        waits.append(window_start + SEND_WINDOW - now)

    return max((math.ceil(w.total_seconds()) for w in waits), default=0)


def issue_code(user: User, now: datetime) -> str:
    """Nowy kod (poprzedni przestaje dzialac) + zapis wysylki do limitow. Nie sprawdza limitow."""
    code = f"{secrets.randbelow(1_000_000):06d}"

    user.verification_code = code
    user.verification_code_expires_at = now + CODE_TTL
    user.verification_attempts = 0

    window_start = _utc(user.verification_window_start)
    if window_start is None or now >= window_start + SEND_WINDOW:
        user.verification_window_start = now
        user.verification_send_count = 0
    user.verification_send_count = (user.verification_send_count or 0) + 1
    user.verification_sent_at = now

    return code


def check_code(user: User | None, code: str, password_ok: bool, now: datetime) -> VerifyResult:
    """password_ok: czy podane haslo pasuje do konta. Zle haslo liczy sie jak bledna proba."""
    if not user or user.is_verified or not user.verification_code:
        return VerifyResult.INVALID

    if user.verification_attempts >= MAX_ATTEMPTS:
        return VerifyResult.TOO_MANY_ATTEMPTS

    expires_at = _utc(user.verification_code_expires_at)
    if expires_at is None or now >= expires_at:
        return VerifyResult.EXPIRED

    code_ok = secrets.compare_digest(user.verification_code, code)
    if not (code_ok and password_ok):
        user.verification_attempts += 1
        if user.verification_attempts >= MAX_ATTEMPTS:
            return VerifyResult.TOO_MANY_ATTEMPTS
        return VerifyResult.INVALID

    user.is_verified = True
    user.verification_code = None
    user.verification_code_expires_at = None
    user.verification_attempts = 0
    return VerifyResult.OK
