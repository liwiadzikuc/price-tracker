"""users: wygasanie kodu weryfikacyjnego i limity prob/wysylek

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-23
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "0004"
down_revision: Union[str, Sequence[str], None] = "0003"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table("users") as batch_op:
        # NULL = istniejace niezweryfikowane kody traktujemy jako wygasle -> trzeba wyslac nowy
        batch_op.add_column(sa.Column("verification_code_expires_at", sa.DateTime(timezone=True), nullable=True))
        batch_op.add_column(sa.Column("verification_attempts", sa.Integer(), nullable=False, server_default="0"))
        batch_op.add_column(sa.Column("verification_sent_at", sa.DateTime(timezone=True), nullable=True))
        batch_op.add_column(sa.Column("verification_window_start", sa.DateTime(timezone=True), nullable=True))
        batch_op.add_column(sa.Column("verification_send_count", sa.Integer(), nullable=False, server_default="0"))


def downgrade() -> None:
    with op.batch_alter_table("users") as batch_op:
        batch_op.drop_column("verification_send_count")
        batch_op.drop_column("verification_window_start")
        batch_op.drop_column("verification_sent_at")
        batch_op.drop_column("verification_attempts")
        batch_op.drop_column("verification_code_expires_at")
