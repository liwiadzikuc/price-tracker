"""price_history.product_id: ON DELETE CASCADE

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-23
"""
from typing import Sequence, Union

from alembic import op

revision: str = "0002"
down_revision: Union[str, Sequence[str], None] = "0001"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

FK_NAME = "price_history_product_id_fkey"


def upgrade() -> None:
    with op.batch_alter_table("price_history") as batch_op:
        batch_op.drop_constraint(FK_NAME, type_="foreignkey")
        batch_op.create_foreign_key(FK_NAME, "products", ["product_id"], ["id"], ondelete="CASCADE")


def downgrade() -> None:
    with op.batch_alter_table("price_history") as batch_op:
        batch_op.drop_constraint(FK_NAME, type_="foreignkey")
        batch_op.create_foreign_key(FK_NAME, "products", ["product_id"], ["id"])
