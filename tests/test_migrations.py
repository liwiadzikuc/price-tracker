"""Migracje Alembica uruchamiane na prawdziwej (plikowej) bazie SQLite."""
from pathlib import Path

import pytest
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.migration import MigrationContext
from sqlalchemy import create_engine, inspect, text

from app.database import Base

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture
def db_url(tmp_path):
    return f"sqlite:///{tmp_path / 'migrations.db'}"


@pytest.fixture
def alembic_cfg(db_url):
    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT / "migrations"))
    cfg.attributes["url"] = db_url
    cfg.attributes["configure_logger"] = False  # nie nadpisuj konfiguracji logowania pytesta
    return cfg


@pytest.fixture
def engine(db_url):
    eng = create_engine(db_url)
    yield eng
    eng.dispose()


def test_migrations_match_models(alembic_cfg, engine):
    """Jesli to padnie: zmieniono model bez migracji -> `alembic revision --autogenerate -m "..."`."""
    command.upgrade(alembic_cfg, "head")

    with engine.connect() as conn:
        diff = compare_metadata(MigrationContext.configure(conn), Base.metadata)

    assert diff == []


def test_price_history_fk_has_cascade_after_upgrade(alembic_cfg, engine):
    command.upgrade(alembic_cfg, "head")

    fks = inspect(engine).get_foreign_keys("price_history")

    assert [fk["options"].get("ondelete") for fk in fks] == ["CASCADE"]


def test_downgrade_to_base_and_back(alembic_cfg, engine):
    command.upgrade(alembic_cfg, "head")
    command.downgrade(alembic_cfg, "base")

    assert set(inspect(engine).get_table_names()) <= {"alembic_version"}

    command.upgrade(alembic_cfg, "head")
    assert {"users", "products", "price_history", "price_alerts"} <= set(inspect(engine).get_table_names())


def test_0002_keeps_existing_data(alembic_cfg, engine):
    """Na SQLite migracja przebudowuje tabele (batch) - dane nie moga zginac."""
    command.upgrade(alembic_cfg, "0001")
    with engine.begin() as conn:
        conn.execute(text("INSERT INTO users (id, email, password) VALUES (1, 'a@example.com', 'x')"))
        conn.execute(
            text("INSERT INTO products (id, name, url, target_price, user_id) VALUES (1, 'p', 'u', 10, 1)")
        )
        conn.execute(text("INSERT INTO price_history (product_id, price) VALUES (1, 9.5)"))

    command.upgrade(alembic_cfg, "0002")

    with engine.connect() as conn:
        rows = conn.execute(text("SELECT product_id, price FROM price_history")).all()
    assert [tuple(r) for r in rows] == [(1, 9.5)]


def test_0003_existing_products_get_alert_sent_false(alembic_cfg, engine):
    command.upgrade(alembic_cfg, "0002")
    with engine.begin() as conn:
        conn.execute(text("INSERT INTO users (id, email, password) VALUES (1, 'a@example.com', 'x')"))
        conn.execute(
            text("INSERT INTO products (id, name, url, target_price, user_id) VALUES (1, 'p', 'u', 10, 1)")
        )

    command.upgrade(alembic_cfg, "0003")

    with engine.connect() as conn:
        assert conn.execute(text("SELECT alert_sent FROM products")).scalar() in (False, 0)
