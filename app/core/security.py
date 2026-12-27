import hashlib
import secrets

import bcrypt


def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")


def verify_password(password: str, password_hash: str) -> bool:
    return bcrypt.checkpw(password.encode("utf-8"), password_hash.encode("utf-8"))


def new_session_token() -> str:
    """Losowy token sesji (256 bitow). Uzytkownik dostaje go raz, w bazie trzymamy tylko hash."""
    return secrets.token_urlsafe(32)


def hash_token(token: str) -> str:
    # SHA-256 wystarcza: token jest losowy i dlugi, wiec nie da sie go zgadnac slownikiem jak hasla
    return hashlib.sha256(token.encode("utf-8")).hexdigest()
