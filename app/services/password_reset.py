import secrets
from datetime import datetime

from app.models import PasswordReset
from app.services.verification import (
    CODE_TTL,
    MAX_ATTEMPTS,
    count_send,
    is_expired,
    new_code,
    send_wait_seconds,
)


def seconds_until_can_send(reset: PasswordReset | None, now: datetime) -> int:
    if reset is None:
        return 0
    return send_wait_seconds(reset.sent_at, reset.window_start, reset.send_count, now)


def issue_code(reset: PasswordReset, now: datetime) -> str:
    """Nowy kod (poprzedni przestaje dzialac) + zapis wysylki do limitow. Nie sprawdza limitow."""
    code = new_code()
    reset.code = code
    reset.expires_at = now + CODE_TTL
    reset.attempts = 0
    reset.window_start, reset.send_count = count_send(reset.window_start, reset.send_count, now)
    reset.sent_at = now
    return code


def check_code(reset: PasswordReset | None, code: str, now: datetime) -> bool:
    """True = kod poprawny. Bledna proba zwieksza licznik; po MAX_ATTEMPTS kod przestaje dzialac."""
    if reset is None or not reset.code or reset.attempts >= MAX_ATTEMPTS or is_expired(reset.expires_at, now):
        return False
    if not secrets.compare_digest(reset.code, code):
        reset.attempts += 1
        return False
    return True
