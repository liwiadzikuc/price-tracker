from datetime import datetime

from app.models import AuthSession
from app.repositories.base import Repository


class SessionRepository(Repository):
    def add(self, session: AuthSession) -> AuthSession:
        self.db.add(session)
        return session

    def get_by_token_hash(self, token_hash: str) -> AuthSession | None:
        return self.db.query(AuthSession).filter(AuthSession.token_hash == token_hash).first()

    def delete(self, session: AuthSession) -> None:
        self.db.delete(session)

    def delete_expired(self, now: datetime) -> int:
        return (
            self.db.query(AuthSession)
            .filter(AuthSession.expires_at <= now)
            .delete(synchronize_session=False)
        )

    def delete_all_for_user(self, user_id: int) -> int:
        return self.db.query(AuthSession).filter(AuthSession.user_id == user_id).delete(synchronize_session=False)
