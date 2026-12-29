import logging
import smtplib
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from typing import Protocol

from app.core.config import Settings

logger = logging.getLogger(__name__)


class EmailSender(Protocol):
    def send_verification_code(self, recipient_email: str, code: str) -> bool: ...

    def send_password_reset_code(self, recipient_email: str, code: str) -> bool: ...

    def send_price_alert(
        self, recipient_email: str, product_name: str, price: float, target_price: float, product_url: str
    ) -> bool: ...


class SmtpEmailSender:
    def __init__(self, settings: Settings):
        self.server = settings.smtp_server
        self.port = settings.smtp_port
        self.user = settings.smtp_user
        self.password = settings.smtp_password
        self.timeout = settings.smtp_timeout_seconds

    def send_verification_code(self, recipient_email: str, code: str) -> bool:
        body = f"""
    Twój kod weryfikacyjny to: {code}

    Wpisz go na stronie, aby aktywować konto.
    """
        if self._send(recipient_email, "Kod weryfikacyjny - Price Tracker", body):
            logger.info(f"Wysłano kod weryfikacyjny na {recipient_email}")
            return True
        return False

    def send_password_reset_code(self, recipient_email: str, code: str) -> bool:
        body = f"""
    Ktoś (mamy nadzieję, że Ty) poprosił o zmianę hasła do konta Price Tracker.

    Kod do ustawienia nowego hasła: {code}
    Kod jest ważny 15 minut.

    Jeśli to nie Ty - zignoruj tę wiadomość, Twoje hasło się nie zmieni.
    """
        if self._send(recipient_email, "Reset hasła - Price Tracker", body):
            logger.info(f"Wysłano kod resetu hasła na {recipient_email}")
            return True
        return False

    def send_price_alert(
        self, recipient_email: str, product_name: str, price: float, target_price: float, product_url: str
    ) -> bool:
        subject = f"🚨 ALERT CENOWY: {product_name} za {price} zł!"
        body = f"""
    Cena produktu spadła poniżej Twojego progu docelowego!

    Nazwa produktu: {product_name}
    Aktualna cena: {price:.2f} zł
    Cena docelowa: {target_price:.2f} zł

    Sprawdź ofertę tutaj: {product_url}

    Pozdrawiamy,
    Price Tracker Bot
    """
        if self._send(recipient_email, subject, body):
            logger.info(f"Wysłano alert e-mail dla {product_name}")
            return True
        return False

    def _send(self, recipient_email: str, subject: str, body: str) -> bool:
        if not all([self.server, self.user, self.password]):
            logger.error("Brak pełnej konfiguracji SMTP. Nie można wysłać e-maila.")
            return False

        msg = MIMEMultipart()
        msg["From"] = self.user
        msg["To"] = recipient_email
        msg["Subject"] = subject
        msg.attach(MIMEText(body, "plain"))

        try:
            # timeout dotyczy polaczenia i kazdej operacji (TLS, logowanie, wysylka)
            with smtplib.SMTP(self.server, self.port, timeout=self.timeout) as server:
                server.starttls()
                server.login(self.user, self.password)
                server.sendmail(self.user, recipient_email, msg.as_string())
            return True
        except Exception as e:
            logger.error(f"Błąd wysyłania maila do {recipient_email}: {e}")
            return False
