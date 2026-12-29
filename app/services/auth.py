import logging
from dataclasses import dataclass
from datetime import timedelta, timezone

from app.core.clock import Clock
from app.core.security import hash_password, hash_token, new_session_token, verify_password
from app.integrations.mailer import EmailSender
from app.models import AuthSession, User
from app.repositories.sessions import SessionRepository
from app.repositories.users import UserRepository
from app.services import verification
from app.services.errors import DeliveryError, RateLimitedError, RejectedError, UnauthorizedError
from app.services.rate_limit import AuthThrottle
from app.services.verification import VerifyResult

logger = logging.getLogger(__name__)

INVALID_CREDENTIALS = "Invalid email or password"
SESSION_TTL = timedelta(days=7)


@dataclass
class RegisterResult:
    user: User
    email_sent: bool


@dataclass
class LoginResult:
    user: User
    access_token: str


class AuthService:
    def __init__(
        self,
        users: UserRepository,
        sessions: SessionRepository,
        mailer: EmailSender,
        clock: Clock,
        throttle: AuthThrottle,
    ):
        self.users = users
        self.sessions = sessions
        self.mailer = mailer
        self.clock = clock
        self.throttle = throttle

    def register(self, email: str, password: str, client_ip: str) -> RegisterResult:
        self._ensure_signup_allowed(client_ip)
        user = self.users.get_by_email(email)
        if user and user.is_verified:
            raise RejectedError("Email already registered")

        if user:
            self._ensure_can_send(user)
            user.password = hash_password(password)
        else:
            user = self.users.add(User(email=email, password=hash_password(password)))
        return RegisterResult(user=user, email_sent=self._send_new_code(user))

    def resend_code(self, email: str, client_ip: str) -> None:
        """Dla nieznanego maila i zweryfikowanego konta nic nie robi (bez bledu) - nie zdradzamy stanu kont."""
        self._ensure_signup_allowed(client_ip)
        user = self.users.get_by_email(email)
        if not user or user.is_verified:
            return

        self._ensure_can_send(user)
        if not self._send_new_code(user):
            raise DeliveryError("Nie udało się wysłać maila, spróbuj ponownie za chwilę.")

    def verify(self, email: str, code: str, password: str) -> None:
        user = self.users.get_by_email(email)
        password_ok = user is not None and verify_password(password, user.password)
        result = verification.check_code(user, code, password_ok, self.clock())
        self.users.commit()  # zapisuje licznik prob takze przy bledzie

        if result is VerifyResult.EXPIRED:
            raise RejectedError("Kod wygasł. Wyślij nowy kod.")
        if result is VerifyResult.TOO_MANY_ATTEMPTS:
            raise RejectedError("Za dużo błędnych prób. Wyślij nowy kod.")
        if result is not VerifyResult.OK:
            raise RejectedError("Invalid code or email")

    def login(self, email: str, password: str, client_ip: str) -> LoginResult:
        now = self.clock()
        # limit sprawdzamy PRZED baza i bcryptem: zablokowany atakujacy nie dostaje nawet odpowiedzi
        # "zle haslo", a serwer nie liczy kosztownych hashy dla kazdej jego proby
        wait = self.throttle.login_retry_after(email, client_ip, now)
        if wait:
            logger.warning("Login blocked (rate limit): email=%s ip=%s retry_after=%ss", email, client_ip, wait)
            raise RateLimitedError(
                f"Za dużo nieudanych prób logowania. Spróbuj ponownie za {wait} s.", retry_after=wait
            )

        user = self.users.get_by_email(email)
        if not user or not verify_password(password, user.password):
            # slad w logach: seria takich wpisow = ktos zgaduje hasla (bez hasla w logu!)
            logger.warning("Failed login: email=%s ip=%s", email, client_ip)
            self.throttle.login_failed(email, client_ip, now)
            raise RejectedError(INVALID_CREDENTIALS)
        self.throttle.login_succeeded(email, client_ip)
        if not user.is_verified:
            raise RejectedError("Account not verified")

        token = new_session_token()
        self.sessions.add(
            AuthSession(user_id=user.id, token_hash=hash_token(token), expires_at=self.clock() + SESSION_TTL)
        )
        self.sessions.commit()
        return LoginResult(user=user, access_token=token)

    def authenticate(self, token: str) -> User:
        """Uzytkownik zalogowany tym tokenem. Brak/zly/wygasly token -> UnauthorizedError."""
        session = self.sessions.get_by_token_hash(hash_token(token)) if token else None
        if session is None:
            raise UnauthorizedError("Not authenticated")

        expires_at = session.expires_at
        if expires_at.tzinfo is None:  # SQLite (testy) zwraca daty bez strefy
            expires_at = expires_at.replace(tzinfo=timezone.utc)
        if self.clock() >= expires_at:
            self.sessions.delete(session)
            self.sessions.commit()
            raise UnauthorizedError("Session expired")

        return session.user

    def purge_expired_sessions(self) -> int:
        """Sprzatanie (scheduler): wygasla sesja jest usuwana przy probie uzycia, ale tokenow,
        ktorych nikt juz nie uzyje, bez tego przybywaloby w bazie z kazdym logowaniem."""
        deleted = self.sessions.delete_expired(self.clock())
        self.sessions.commit()
        return deleted

    def logout(self, token: str | None) -> None:
        """Usuwa sesje. Brak albo nieznany token to nie blad - wylogowanie jest idempotentne."""
        session = self.sessions.get_by_token_hash(hash_token(token)) if token else None
        if session is not None:
            self.sessions.delete(session)
            self.sessions.commit()

    def _ensure_signup_allowed(self, client_ip: str) -> None:
        """Limit na IP dla /register i /resend-code - kazde wywolanie liczy sie jako proba."""
        now = self.clock()
        wait = self.throttle.signup_retry_after(client_ip, now)
        if wait:
            logger.warning("Signup blocked (rate limit): ip=%s retry_after=%ss", client_ip, wait)
            raise RateLimitedError(f"Za dużo prób z tego adresu. Spróbuj ponownie za {wait} s.", retry_after=wait)
        self.throttle.signup_attempted(client_ip, now)

    def _ensure_can_send(self, user: User) -> None:
        wait = verification.seconds_until_can_send(user, self.clock())
        if wait:
            raise RateLimitedError(f"Za dużo prób wysłania kodu. Spróbuj ponownie za {wait} s.", retry_after=wait)

    def _send_new_code(self, user: User) -> bool:
        """Nowy kod zapisany w bazie PRZED wysylka - mail nie moze zawierac kodu, ktorego nie ma w bazie."""
        code = verification.issue_code(user, self.clock())
        self.users.commit()
        return bool(self.mailer.send_verification_code(user.email, code))
