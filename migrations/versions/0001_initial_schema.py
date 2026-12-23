"""initial schema - stan bazy sprzed wprowadzenia Alembica

Revision ID: 0001
Revises:
Create Date: 2026-12-23
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0001"
down_revision: Union[str, Sequence[str], None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "users",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("email", sa.String(), nullable=False),
        sa.Column("password", sa.String(), nullable=False),
        sa.Column("is_verified", sa.Boolean(), nullable=True),
        sa.Column("verification_code", sa.String(), nullable=True),
        sa.PrimaryKeyConstraint("id", name="users_pkey"),
    )
    op.create_index("ix_users_email", "users", ["email"], unique=True)
    op.create_index("ix_users_id", "users", ["id"], unique=False)

    op.create_table(
        "products",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(), nullable=False),
        sa.Column("url", sa.String(), nullable=False),
        sa.Column("target_price", sa.Float(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=True),
        sa.Column("user_id", sa.Integer(), nullable=True),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], name="products_user_id_fkey"),
        sa.PrimaryKeyConstraint("id", name="products_pkey"),
    )
    op.create_index("ix_products_id", "products", ["id"], unique=False)

    op.create_table(
        "price_alerts",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("product_id", sa.Integer(), nullable=True),
        sa.Column("price", sa.Float(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=True),
        sa.ForeignKeyConstraint(
            ["product_id"], ["products.id"], name="price_alerts_product_id_fkey", ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id", name="price_alerts_pkey"),
    )
    op.create_index("ix_price_alerts_id", "price_alerts", ["id"], unique=False)

    op.create_table(
        "price_history",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("product_id", sa.Integer(), nullable=True),
        sa.Column("price", sa.Float(), nullable=False),
        sa.Column("checked_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=True),
        # celowo BEZ ondelete - tak wygladala baza przed poprawka (naprawia to migracja 0002)
        sa.ForeignKeyConstraint(["product_id"], ["products.id"], name="price_history_product_id_fkey"),
        sa.PrimaryKeyConstraint("id", name="price_history_pkey"),
    )
    op.create_index("ix_price_history_id", "price_history", ["id"], unique=False)


def downgrade() -> None:
    op.drop_index("ix_price_history_id", table_name="price_history")
    op.drop_table("price_history")
    op.drop_index("ix_price_alerts_id", table_name="price_alerts")
    op.drop_table("price_alerts")
    op.drop_index("ix_products_id", table_name="products")
    op.drop_table("products")
    op.drop_index("ix_users_id", table_name="users")
    op.drop_index("ix_users_email", table_name="users")
    op.drop_table("users")
