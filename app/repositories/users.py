from app.models import User
from app.repositories.base import Repository


class UserRepository(Repository):
    def get(self, user_id: int) -> User | None:
        return self.db.get(User, user_id)

    def get_by_email(self, email: str) -> User | None:
        return self.db.query(User).filter(User.email == email).first()

    def get_email(self, user_id: int) -> str | None:
        return self.db.query(User.email).filter(User.id == user_id).scalar()

    def add(self, user: User) -> User:
        self.db.add(user)
        self.db.flush()  # nadaje id bez commita
        return user
