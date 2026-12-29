from app.models import PasswordReset
from app.repositories.base import Repository


class PasswordResetRepository(Repository):
    def get(self, user_id: int) -> PasswordReset | None:
        return self.db.get(PasswordReset, user_id)

    def add(self, reset: PasswordReset) -> PasswordReset:
        self.db.add(reset)
        return reset

    def delete(self, reset: PasswordReset) -> None:
        self.db.delete(reset)
