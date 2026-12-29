"""Limity prob dla logowania i rejestracji (ochrona przed zgadywaniem hasel i zasypywaniem mailami).

Liczniki sa w pamieci procesu: aplikacja dziala jako jeden proces (scheduler tez jest w nim),
wiec to wystarcza. Restart serwera zeruje liczniki. Przy kilku workerach/serwerach trzeba by je
przeniesc do wspolnego miejsca (Redis albo tabela w bazie) - interfejs AuthThrottle moze zostac.
"""

import ipaddress
import math
import threading
from collections import deque
from datetime import datetime, timedelta

from app.core.net import parse_ip


class SlidingWindowLimiter:
    """Najwyzej `limit` zdarzen na klucz w ruchomym oknie czasu `window`.

    Thread-safe: synchroniczne endpointy FastAPI dzialaja rownolegle w puli watkow.
    """

    # powyzej tylu kluczy czyscimy stare wpisy - atakujacy z tysiacami adresow nie zapcha pamieci
    MAX_KEYS = 10_000

    def __init__(self, limit: int, window: timedelta):
        self.limit = limit
        self.window = window
        self._hits: dict[str, deque[datetime]] = {}
        self._lock = threading.Lock()

    def retry_after(self, key: str, now: datetime) -> int:
        """0 = mozna; inaczej liczba sekund do zwolnienia sie miejsca w oknie."""
        with self._lock:
            hits = self._fresh(key, now)
            if len(hits) < self.limit:
                return 0
            # miejsce zwolni sie, gdy z okna wypadnie zdarzenie, ktore "przepelnilo" limit
            oldest_blocking = hits[len(hits) - self.limit]
            return max(1, math.ceil((oldest_blocking + self.window - now).total_seconds()))

    def hit(self, key: str, now: datetime) -> None:
        with self._lock:
            if len(self._hits) >= self.MAX_KEYS:
                for k in list(self._hits):
                    self._fresh(k, now)
            self._hits.setdefault(key, deque()).append(now)

    def reset(self, key: str) -> None:
        with self._lock:
            self._hits.pop(key, None)

    def _fresh(self, key: str, now: datetime) -> deque[datetime]:
        hits = self._hits.get(key)
        if hits is None:
            return deque()
        while hits and hits[0] <= now - self.window:
            hits.popleft()
        if not hits:
            del self._hits[key]
        return hits


LOGIN_WINDOW = timedelta(minutes=15)
LOGIN_FAILURES_PER_ACCOUNT_AND_IP = 5  # zgadywanie hasla do jednego konta
LOGIN_FAILURES_PER_IP = 20  # jeden adres IP probuje wielu kont (credential stuffing)

SIGNUP_WINDOW = timedelta(hours=1)
SIGNUPS_PER_IP = 20  # /register + /resend-code: wysylaja maile, wiec limit tez na IP


IPV6_PREFIX = 64


def client_key(ip: str) -> str:
    """Klucz limitu dla adresu klienta.

    IPv4: sam adres. IPv6: cala siec /64 - dostawca daje zwykle jednemu klientowi cala pule /64
    (miliardy adresow), wiec liczac kazdy adres osobno, atakujacy moglby zmieniac go przy kazdej
    probie i nigdy nie trafic na limit. IPv4 zapisane w IPv6 (::ffff:1.2.3.4) traktujemy jak IPv4.
    """
    addr = parse_ip(ip)
    if addr is None:
        return ip  # nie-IP (np. "unknown") - bez zmian
    if isinstance(addr, ipaddress.IPv6Address):
        if addr.ipv4_mapped:
            return str(addr.ipv4_mapped)
        return str(ipaddress.IPv6Network(f"{addr}/{IPV6_PREFIX}", strict=False))
    return str(addr)


class AuthThrottle:
    """Decyzje "czy wpuscic" dla AuthService. Sama nie rzuca bledow - zwraca sekundy do odczekania."""

    def __init__(self):
        self._login_account_ip = SlidingWindowLimiter(LOGIN_FAILURES_PER_ACCOUNT_AND_IP, LOGIN_WINDOW)
        self._login_ip = SlidingWindowLimiter(LOGIN_FAILURES_PER_IP, LOGIN_WINDOW)
        self._signup_ip = SlidingWindowLimiter(SIGNUPS_PER_IP, SIGNUP_WINDOW)

    # Klucz konta to (e-mail, IP), a nie sam e-mail: inaczej kazdy moglby zablokowac cudze konto,
    # wpisujac kilka razy zle haslo. Wlasciciel z innego IP dalej sie zaloguje.
    @staticmethod
    def _account_key(email: str, ip: str) -> str:
        return f"{ip}|{email}"

    def login_retry_after(self, email: str, ip: str, now: datetime) -> int:
        ip = client_key(ip)
        return max(
            self._login_account_ip.retry_after(self._account_key(email, ip), now),
            self._login_ip.retry_after(ip, now),
        )

    def login_failed(self, email: str, ip: str, now: datetime) -> None:
        ip = client_key(ip)
        self._login_account_ip.hit(self._account_key(email, ip), now)
        self._login_ip.hit(ip, now)

    def login_succeeded(self, email: str, ip: str) -> None:
        ip = client_key(ip)
        # zerujemy tylko licznik tego konta; licznik IP zostaje - inaczej atakujacy zerowalby go,
        # logujac sie co kilka prob na wlasne konto
        self._login_account_ip.reset(self._account_key(email, ip))

    def signup_retry_after(self, ip: str, now: datetime) -> int:
        ip = client_key(ip)
        return self._signup_ip.retry_after(ip, now)

    def signup_attempted(self, ip: str, now: datetime) -> None:
        ip = client_key(ip)
        self._signup_ip.hit(ip, now)
