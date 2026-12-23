from collections.abc import Callable
from datetime import datetime, timezone

# Zegar jako zaleznosc: serwisy dostaja funkcje zwracajaca "teraz", testy podaja wlasna.
Clock = Callable[[], datetime]


def utcnow() -> datetime:
    return datetime.now(timezone.utc)
