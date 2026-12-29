from app.core.db import Base
from sqlalchemy import Column, Integer, String, Float, DateTime, ForeignKey,Boolean
from sqlalchemy.sql import false, func
from sqlalchemy.orm import relationship

class User(Base):
    __tablename__ = "users"
    id = Column(Integer, primary_key=True, index=True)
    email = Column(String, unique=True, index=True, nullable=False) 
    password = Column(String, nullable=False)
    is_verified = Column(Boolean, default=False)
    verification_code = Column(String, nullable=True)    
    verification_code_expires_at = Column(DateTime(timezone=True), nullable=True)
    verification_attempts = Column(Integer, nullable=False, default=0, server_default="0")
    verification_sent_at = Column(DateTime(timezone=True), nullable=True)
    verification_window_start = Column(DateTime(timezone=True), nullable=True)
    verification_send_count = Column(Integer, nullable=False, default=0, server_default="0")
    products = relationship("Product", back_populates="owner", cascade="all, delete-orphan")
    sessions = relationship("AuthSession", back_populates="user", cascade="all, delete-orphan")
    password_reset = relationship("PasswordReset", uselist=False, cascade="all, delete-orphan")

class Product(Base):
    __tablename__ = "products"
    id = Column(Integer, primary_key=True, index=True)
    name = Column(String, nullable=False)
    url = Column(String, nullable=False)
    target_price = Column(Float, nullable=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    user_id = Column(Integer, ForeignKey("users.id"))
    alert_sent = Column(Boolean, nullable=False, default=False, server_default=false())
    owner = relationship("User", back_populates="products")
    history = relationship("PriceHistory", back_populates="product", cascade="all, delete-orphan")
    alerts = relationship("PriceAlert", back_populates="product", cascade="all, delete-orphan")

class PriceHistory(Base):
    __tablename__ = "price_history"
    id = Column(Integer, primary_key=True, index=True)
    product_id = Column(Integer, ForeignKey("products.id", ondelete="CASCADE"))
    price = Column(Float, nullable=False)
    checked_at = Column(DateTime(timezone=True), server_default=func.now())

    product = relationship("Product", back_populates="history")

class PriceAlert(Base):
    __tablename__="price_alerts"
    id=Column(Integer,primary_key=True,index=True)
    product_id=Column(Integer, ForeignKey("products.id",ondelete="CASCADE")) 
    price=Column(Float, nullable=False)
    created_at=Column(DateTime(timezone=True), server_default=func.now())
    product=relationship("Product", back_populates="alerts")


class AuthSession(Base):
    """Sesja po zalogowaniu. W bazie tylko hash tokenu - wyciek bazy nie daje gotowych tokenow."""
    __tablename__ = "auth_sessions"
    id = Column(Integer, primary_key=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    token_hash = Column(String(64), nullable=False, unique=True, index=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    expires_at = Column(DateTime(timezone=True), nullable=False)
    user = relationship("User", back_populates="sessions")


class PasswordReset(Base):
    """Kod do resetu hasla - najwyzej jeden aktywny na uzytkownika (osobno od kodu weryfikacji konta).

    Wiersz zostaje po wygasnieciu/wyczerpaniu prob, zeby dzialaly limity wysylek; po udanym
    resecie jest usuwany.
    """
    __tablename__ = "password_resets"
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    code = Column(String(6), nullable=True)
    expires_at = Column(DateTime(timezone=True), nullable=True)
    attempts = Column(Integer, nullable=False, default=0, server_default="0")
    sent_at = Column(DateTime(timezone=True), nullable=True)
    window_start = Column(DateTime(timezone=True), nullable=True)
    send_count = Column(Integer, nullable=False, default=0, server_default="0")
