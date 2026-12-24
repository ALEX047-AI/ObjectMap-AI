"""Торговые коды предметов и происхождение прочитанной метки

Revision ID: 0002_labels
Revises: 0001_usg
"""

import sqlalchemy as sa
from alembic import op

revision = "0002_labels"
down_revision = "0001_usg"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "product_barcode",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("space_id", sa.String(length=36), nullable=False),
        sa.Column("product_id", sa.String(length=36), nullable=False),
        sa.Column("code", sa.String(length=14), nullable=False),
        sa.ForeignKeyConstraint(["product_id"], ["product_type.id"]),
        sa.ForeignKeyConstraint(["space_id"], ["space.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("space_id", "code"),
    )
    op.create_index(op.f("ix_product_barcode_product_id"), "product_barcode", ["product_id"])
    # Обычный ALTER TABLE ADD COLUMN: таблица наблюдений не пересоздаётся, прежние записи не меняются.
    op.add_column("observation", sa.Column("decoded", sa.JSON(none_as_null=True), nullable=True))


def downgrade() -> None:
    op.drop_column("observation", "decoded")
    op.drop_index(op.f("ix_product_barcode_product_id"), table_name="product_barcode")
    op.drop_table("product_barcode")
