"""Дополнительные фотографии предмета для узнавания без метки

Revision ID: 0003_photos
Revises: 0002_labels
"""

import sqlalchemy as sa
from alembic import op

revision = "0003_photos"
down_revision = "0002_labels"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "product_photo",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("space_id", sa.String(length=36), nullable=False),
        sa.Column("product_id", sa.String(length=36), nullable=False),
        sa.Column("media_id", sa.String(length=36), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["media_id"], ["media_asset.id"]),
        sa.ForeignKeyConstraint(["product_id"], ["product_type.id"]),
        sa.ForeignKeyConstraint(["space_id"], ["space.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("product_id", "media_id"),
    )
    op.create_index(op.f("ix_product_photo_product_id"), "product_photo", ["product_id"])
    op.create_index(op.f("ix_product_photo_space_id"), "product_photo", ["space_id"])


def downgrade() -> None:
    op.drop_index(op.f("ix_product_photo_space_id"), table_name="product_photo")
    op.drop_index(op.f("ix_product_photo_product_id"), table_name="product_photo")
    op.drop_table("product_photo")
