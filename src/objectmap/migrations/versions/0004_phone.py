"""Подключение телефонов: роль во всех помещениях, время последнего обращения, настройки программы

Revision ID: 0004_phone
Revises: 0003_photos
"""

import sqlalchemy as sa
from alembic import op

revision = "0004_phone"
down_revision = "0003_photos"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "app_setting",
        sa.Column("key", sa.String(length=60), nullable=False),
        sa.Column("value", sa.String(length=300), nullable=False),
        sa.PrimaryKeyConstraint("key"),
    )
    op.add_column("app_user", sa.Column("everywhere_role", sa.String(length=12), nullable=True))
    op.add_column("app_user", sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    op.drop_column("app_user", "last_seen_at")
    op.drop_column("app_user", "everywhere_role")
    op.drop_table("app_setting")
