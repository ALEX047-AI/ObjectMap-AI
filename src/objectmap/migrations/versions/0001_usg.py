"""Начальная схема USG

Revision ID: 0001_usg
Revises: —
"""

import sqlalchemy as sa
from alembic import op

revision = "0001_usg"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "app_user",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("token_hash", sa.String(length=64), nullable=False),
        sa.Column("is_admin", sa.Boolean(), nullable=False),
        sa.Column("disabled", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("name"),
        sa.UniqueConstraint("token_hash"),
    )
    op.create_table(
        "audit_record",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("space_id", sa.String(length=36), nullable=True),
        sa.Column("actor", sa.String(length=200), nullable=False),
        sa.Column("action", sa.String(length=80), nullable=False),
        sa.Column("target", sa.String(length=300), nullable=False),
        sa.Column("at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    with op.batch_alter_table("audit_record", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_audit_record_space_id"), ["space_id"], unique=False)

    op.create_table(
        "space",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("profile", sa.String(length=40), nullable=False),
        sa.Column("event_seq", sa.Integer(), nullable=False),
        sa.Column("is_demo", sa.Boolean(), nullable=False),
        sa.Column("legacy_id", sa.String(length=200), nullable=True),
        sa.Column("legacy_checksum", sa.String(length=64), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_table(
        "change_event",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("space_id", sa.String(length=36), nullable=False),
        sa.Column("seq", sa.Integer(), nullable=False),
        sa.Column("kind", sa.String(length=40), nullable=False),
        sa.Column("product_id", sa.String(length=36), nullable=True),
        sa.Column("instance_id", sa.String(length=36), nullable=True),
        sa.Column("before", sa.JSON(), nullable=False),
        sa.Column("after", sa.JSON(), nullable=False),
        sa.Column("evidence_id", sa.String(length=36), nullable=True),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("actor", sa.String(length=200), nullable=False),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("recorded_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["space_id"],
            ["space.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("space_id", "seq"),
    )
    with op.batch_alter_table("change_event", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_change_event_product_id"), ["product_id"], unique=False)

    op.create_table(
        "floor",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("space_id", sa.String(length=36), nullable=False),
        sa.Column("code", sa.String(length=60), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.ForeignKeyConstraint(
            ["space_id"],
            ["space.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("space_id", "code"),
    )
    op.create_table(
        "idempotency_record",
        sa.Column("space_id", sa.String(length=36), nullable=False),
        sa.Column("key", sa.String(length=100), nullable=False),
        sa.Column("request_hash", sa.String(length=64), nullable=False),
        sa.Column("response", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["space_id"],
            ["space.id"],
        ),
        sa.PrimaryKeyConstraint("space_id", "key"),
    )
    op.create_table(
        "media_asset",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("space_id", sa.String(length=36), nullable=False),
        sa.Column("file_name", sa.String(length=80), nullable=False),
        sa.Column("original_name", sa.String(length=200), nullable=False),
        sa.Column("sha256", sa.String(length=64), nullable=False),
        sa.Column("mime", sa.String(length=40), nullable=False),
        sa.Column("size", sa.Integer(), nullable=False),
        sa.Column("width", sa.Integer(), nullable=False),
        sa.Column("height", sa.Integer(), nullable=False),
        sa.Column("created_by", sa.String(length=200), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["space_id"],
            ["space.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    with op.batch_alter_table("media_asset", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_media_asset_space_id"), ["space_id"], unique=False)

    op.create_table(
        "membership",
        sa.Column("user_id", sa.String(length=36), nullable=False),
        sa.Column("space_id", sa.String(length=36), nullable=False),
        sa.Column("role", sa.String(length=12), nullable=False),
        sa.CheckConstraint("role IN ('viewer','operator','admin')", name="membership_role"),
        sa.ForeignKeyConstraint(
            ["space_id"],
            ["space.id"],
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["app_user.id"],
        ),
        sa.PrimaryKeyConstraint("user_id", "space_id"),
    )
    op.create_table(
        "passage_block",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("space_id", sa.String(length=36), nullable=False),
        sa.Column("relation_id", sa.String(length=36), nullable=False),
        sa.Column("reason", sa.String(length=300), nullable=False),
        sa.Column("actor", sa.String(length=200), nullable=False),
        sa.Column("blocked_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("lifted_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(
            ["space_id"],
            ["space.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    with op.batch_alter_table("passage_block", schema=None) as batch_op:
        batch_op.create_index(
            "uq_block_open",
            ["space_id", "relation_id"],
            unique=True,
            sqlite_where=sa.text("lifted_at IS NULL"),
            postgresql_where=sa.text("lifted_at IS NULL"),
        )

    op.create_table(
        "map_version",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("space_id", sa.String(length=36), nullable=False),
        sa.Column("floor_id", sa.String(length=36), nullable=False),
        sa.Column("number", sa.Integer(), nullable=False),
        sa.Column("state", sa.String(length=12), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("parent_version_id", sa.String(length=36), nullable=True),
        sa.Column("frame", sa.JSON(), nullable=False),
        sa.Column("note", sa.Text(), nullable=False),
        sa.Column("created_by", sa.String(length=200), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("published_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("state IN ('draft','published','archived')", name="map_state"),
        sa.ForeignKeyConstraint(
            ["floor_id"],
            ["floor.id"],
        ),
        sa.ForeignKeyConstraint(
            ["parent_version_id"],
            ["map_version.id"],
        ),
        sa.ForeignKeyConstraint(
            ["space_id"],
            ["space.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("floor_id", "number"),
    )
    with op.batch_alter_table("map_version", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_map_version_space_id"), ["space_id"], unique=False)
        batch_op.create_index(
            "uq_map_active",
            ["floor_id"],
            unique=True,
            sqlite_where=sa.text("state='published'"),
            postgresql_where=sa.text("state='published'"),
        )
        batch_op.create_index(
            "uq_map_draft", ["floor_id"], unique=True, sqlite_where=sa.text("state='draft'"), postgresql_where=sa.text("state='draft'")
        )

    op.create_table(
        "product_type",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("space_id", sa.String(length=36), nullable=False),
        sa.Column("sku", sa.String(length=80), nullable=False),
        sa.Column("sku_norm", sa.String(length=80), nullable=False),
        sa.Column("name", sa.String(length=300), nullable=False),
        sa.Column("category", sa.String(length=120), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("attributes", sa.JSON(), nullable=False),
        sa.Column("image_id", sa.String(length=36), nullable=True),
        sa.Column("search_text", sa.Text(), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["image_id"],
            ["media_asset.id"],
        ),
        sa.ForeignKeyConstraint(
            ["space_id"],
            ["space.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("space_id", "sku_norm"),
    )
    with op.batch_alter_table("product_type", schema=None) as batch_op:
        batch_op.create_index("ix_product_category", ["space_id", "category"], unique=False)

    op.create_table(
        "usg_entity",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("space_id", sa.String(length=36), nullable=False),
        sa.Column("floor_id", sa.String(length=36), nullable=False),
        sa.Column("kind", sa.String(length=20), nullable=False),
        sa.Column("legacy_id", sa.String(length=200), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["floor_id"],
            ["floor.id"],
        ),
        sa.ForeignKeyConstraint(
            ["space_id"],
            ["space.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    with op.batch_alter_table("usg_entity", schema=None) as batch_op:
        batch_op.create_index("ix_entity_space_kind", ["space_id", "kind"], unique=False)

    op.create_table(
        "item_instance",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("space_id", sa.String(length=36), nullable=False),
        sa.Column("product_id", sa.String(length=36), nullable=False),
        sa.Column("external_id", sa.String(length=120), nullable=True),
        sa.Column("label", sa.String(length=200), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["product_id"],
            ["product_type.id"],
        ),
        sa.ForeignKeyConstraint(
            ["space_id"],
            ["space.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("space_id", "external_id"),
    )
    with op.batch_alter_table("item_instance", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_item_instance_product_id"), ["product_id"], unique=False)

    op.create_table(
        "usg_entity_state",
        sa.Column("map_version_id", sa.String(length=36), nullable=False),
        sa.Column("entity_id", sa.String(length=36), nullable=False),
        sa.Column("parent_id", sa.String(length=36), nullable=True),
        sa.Column("code", sa.String(length=60), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("geometry", sa.JSON(none_as_null=True), nullable=True),
        sa.Column("props", sa.JSON(), nullable=False),
        sa.ForeignKeyConstraint(
            ["entity_id"],
            ["usg_entity.id"],
        ),
        sa.ForeignKeyConstraint(["map_version_id"], ["map_version.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["parent_id"],
            ["usg_entity.id"],
        ),
        sa.PrimaryKeyConstraint("map_version_id", "entity_id"),
    )
    op.create_table(
        "usg_relation_state",
        sa.Column("map_version_id", sa.String(length=36), nullable=False),
        sa.Column("relation_id", sa.String(length=36), nullable=False),
        sa.Column("type", sa.String(length=20), nullable=False),
        sa.Column("source_id", sa.String(length=36), nullable=False),
        sa.Column("target_id", sa.String(length=36), nullable=False),
        sa.Column("props", sa.JSON(), nullable=False),
        sa.ForeignKeyConstraint(["map_version_id"], ["map_version.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["source_id"],
            ["usg_entity.id"],
        ),
        sa.ForeignKeyConstraint(
            ["target_id"],
            ["usg_entity.id"],
        ),
        sa.PrimaryKeyConstraint("map_version_id", "relation_id"),
    )
    op.create_table(
        "observation",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("space_id", sa.String(length=36), nullable=False),
        sa.Column("product_id", sa.String(length=36), nullable=False),
        sa.Column("instance_id", sa.String(length=36), nullable=True),
        sa.Column("kind", sa.String(length=12), nullable=False),
        sa.Column("cell_id", sa.String(length=36), nullable=True),
        sa.Column("point", sa.JSON(none_as_null=True), nullable=True),
        sa.Column("map_version_id", sa.String(length=36), nullable=True),
        sa.Column("source", sa.String(length=100), nullable=False),
        sa.Column("external_id", sa.String(length=120), nullable=True),
        sa.Column("note", sa.Text(), nullable=False),
        sa.Column("media_id", sa.String(length=36), nullable=True),
        sa.Column("raw_score", sa.Float(), nullable=True),
        sa.Column("algorithm", sa.String(length=120), nullable=True),
        sa.Column("address_resolution", sa.JSON(none_as_null=True), nullable=True),
        sa.Column("association", sa.JSON(none_as_null=True), nullable=True),
        sa.Column("observed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("recorded_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("actor", sa.String(length=200), nullable=False),
        sa.Column("status", sa.String(length=12), nullable=False),
        sa.Column("reviewed_by", sa.String(length=200), nullable=True),
        sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("review_reason", sa.Text(), nullable=True),
        sa.Column("legacy_id", sa.String(length=200), nullable=True),
        sa.CheckConstraint("status IN ('pending','confirmed','rejected')", name="observation_status"),
        sa.ForeignKeyConstraint(
            ["cell_id"],
            ["usg_entity.id"],
        ),
        sa.ForeignKeyConstraint(
            ["instance_id"],
            ["item_instance.id"],
        ),
        sa.ForeignKeyConstraint(
            ["map_version_id"],
            ["map_version.id"],
        ),
        sa.ForeignKeyConstraint(
            ["media_id"],
            ["media_asset.id"],
        ),
        sa.ForeignKeyConstraint(
            ["product_id"],
            ["product_type.id"],
        ),
        sa.ForeignKeyConstraint(
            ["space_id"],
            ["space.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    with op.batch_alter_table("observation", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_observation_product_id"), ["product_id"], unique=False)
        batch_op.create_index("ix_observation_space", ["space_id", "recorded_at"], unique=False)

    op.create_table(
        "placement",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("space_id", sa.String(length=36), nullable=False),
        sa.Column("product_id", sa.String(length=36), nullable=False),
        sa.Column("instance_id", sa.String(length=36), nullable=True),
        sa.Column("cell_id", sa.String(length=36), nullable=False),
        sa.Column("map_version_id", sa.String(length=36), nullable=True),
        sa.Column("quantity", sa.Integer(), nullable=False),
        sa.Column("position", sa.String(length=12), nullable=True),
        sa.Column("source", sa.String(length=40), nullable=False),
        sa.Column("evidence_id", sa.String(length=36), nullable=True),
        sa.Column("valid_from", sa.DateTime(timezone=True), nullable=False),
        sa.Column("valid_to", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_verified_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("instance_id IS NULL OR quantity = 1", name="placement_instance_quantity"),
        sa.CheckConstraint("quantity > 0", name="placement_quantity"),
        sa.CheckConstraint("valid_to IS NULL OR valid_to >= valid_from", name="placement_interval"),
        sa.ForeignKeyConstraint(
            ["cell_id"],
            ["usg_entity.id"],
        ),
        sa.ForeignKeyConstraint(
            ["evidence_id"],
            ["observation.id"],
        ),
        sa.ForeignKeyConstraint(
            ["instance_id"],
            ["item_instance.id"],
        ),
        sa.ForeignKeyConstraint(
            ["map_version_id"],
            ["map_version.id"],
        ),
        sa.ForeignKeyConstraint(
            ["product_id"],
            ["product_type.id"],
        ),
        sa.ForeignKeyConstraint(
            ["space_id"],
            ["space.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    with op.batch_alter_table("placement", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_placement_cell_id"), ["cell_id"], unique=False)
        batch_op.create_index(batch_op.f("ix_placement_product_id"), ["product_id"], unique=False)
        batch_op.create_index("ix_placement_space_open", ["space_id", "valid_to"], unique=False)
        batch_op.create_index(
            "uq_placement_aggregate",
            ["product_id", "cell_id"],
            unique=True,
            sqlite_where=sa.text("valid_to IS NULL AND instance_id IS NULL"),
            postgresql_where=sa.text("valid_to IS NULL AND instance_id IS NULL"),
        )
        batch_op.create_index(
            "uq_placement_instance",
            ["instance_id"],
            unique=True,
            sqlite_where=sa.text("valid_to IS NULL AND instance_id IS NOT NULL"),
            postgresql_where=sa.text("valid_to IS NULL AND instance_id IS NOT NULL"),
        )

    # Журнал событий неизменяем на уровне БД, а не только по соглашению в коде.
    if op.get_bind().dialect.name == "sqlite":
        for action in ("UPDATE", "DELETE"):
            op.execute(
                f"CREATE TRIGGER change_event_no_{action.lower()} BEFORE {action} ON change_event "
                "BEGIN SELECT RAISE(ABORT, 'change_event is append-only'); END"
            )
    else:
        op.execute(
            "CREATE FUNCTION change_event_append_only() RETURNS trigger LANGUAGE plpgsql AS "
            "$$ BEGIN RAISE EXCEPTION 'change_event is append-only'; END $$"
        )
        op.execute(
            "CREATE TRIGGER change_event_append_only BEFORE UPDATE OR DELETE ON change_event "
            "FOR EACH ROW EXECUTE FUNCTION change_event_append_only()"
        )


def downgrade() -> None:
    with op.batch_alter_table("placement", schema=None) as batch_op:
        batch_op.drop_index(
            "uq_placement_instance",
            sqlite_where=sa.text("valid_to IS NULL AND instance_id IS NOT NULL"),
            postgresql_where=sa.text("valid_to IS NULL AND instance_id IS NOT NULL"),
        )
        batch_op.drop_index(
            "uq_placement_aggregate",
            sqlite_where=sa.text("valid_to IS NULL AND instance_id IS NULL"),
            postgresql_where=sa.text("valid_to IS NULL AND instance_id IS NULL"),
        )
        batch_op.drop_index("ix_placement_space_open")
        batch_op.drop_index(batch_op.f("ix_placement_product_id"))
        batch_op.drop_index(batch_op.f("ix_placement_cell_id"))

    op.drop_table("placement")
    with op.batch_alter_table("observation", schema=None) as batch_op:
        batch_op.drop_index("ix_observation_space")
        batch_op.drop_index(batch_op.f("ix_observation_product_id"))

    op.drop_table("observation")
    op.drop_table("usg_relation_state")
    op.drop_table("usg_entity_state")
    with op.batch_alter_table("item_instance", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_item_instance_product_id"))

    op.drop_table("item_instance")
    with op.batch_alter_table("usg_entity", schema=None) as batch_op:
        batch_op.drop_index("ix_entity_space_kind")

    op.drop_table("usg_entity")
    with op.batch_alter_table("product_type", schema=None) as batch_op:
        batch_op.drop_index("ix_product_category")

    op.drop_table("product_type")
    with op.batch_alter_table("map_version", schema=None) as batch_op:
        batch_op.drop_index("uq_map_draft", sqlite_where=sa.text("state='draft'"), postgresql_where=sa.text("state='draft'"))
        batch_op.drop_index("uq_map_active", sqlite_where=sa.text("state='published'"), postgresql_where=sa.text("state='published'"))
        batch_op.drop_index(batch_op.f("ix_map_version_space_id"))

    op.drop_table("map_version")
    with op.batch_alter_table("passage_block", schema=None) as batch_op:
        batch_op.drop_index("uq_block_open", sqlite_where=sa.text("lifted_at IS NULL"), postgresql_where=sa.text("lifted_at IS NULL"))

    op.drop_table("passage_block")
    op.drop_table("membership")
    with op.batch_alter_table("media_asset", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_media_asset_space_id"))

    op.drop_table("media_asset")
    op.drop_table("idempotency_record")
    op.drop_table("floor")
    with op.batch_alter_table("change_event", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_change_event_product_id"))

    op.drop_table("change_event")
    op.drop_table("space")
    with op.batch_alter_table("audit_record", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_audit_record_space_id"))

    op.drop_table("audit_record")
    op.drop_table("app_user")

    if op.get_bind().dialect.name != "sqlite":
        op.execute("DROP FUNCTION change_event_append_only()")
