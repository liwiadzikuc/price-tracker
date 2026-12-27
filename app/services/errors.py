class ServiceError(Exception):
    def __init__(self, message: str):
        super().__init__(message)
        self.message = message


class NotFoundError(ServiceError):
    """Szukany obiekt nie istnieje."""


class RejectedError(ServiceError):
    """Zadanie poprawne skladniowo, ale niedozwolone (zle haslo, zajety email, zly kod...)."""


class RateLimitedError(ServiceError):
    def __init__(self, message: str, retry_after: int):
        super().__init__(message)
        self.retry_after = retry_after


class DeliveryError(ServiceError):
    """Nie udalo sie dostarczyc wiadomosci (np. maila)."""


class UnauthorizedError(ServiceError):
    """Brak, zly albo wygasly token sesji."""
