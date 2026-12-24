"""Схема хранения и подключение. Один набор таблиц для SQLite и PostgreSQL."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

from alembic import command
from alembic.config import Config
from sqlalchemy import (
    JSON,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    String,
    Text,
    UniqueConstraint,
    create_engine,
    event,
    text,
)
from sqlalchemy.engine import Dialect, Engine, make_url
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, sessionmaker
from sqlalchemy.types import TypeDecorator


def new_id() -> str:
    return str(uuid4())


def utcnow() -> datetime:
    return datetime.now(UTC)


class UTCDateTime(TypeDecorator[datetime]):
    """Время всегда в UTC и всегда с часовым поясом, в том числе в SQLite, который его не хранит."""

    impl = DateTime(timezone=True)
    cache_ok = True

    def process_bind_param(self, value: datetime | None, dialect: Dialect) -> datetime | None:
        if value is None:
            return None
        if value.tzinfo is None:
            raise ValueError("Время без часового пояса не допускается")
        return value.astimezone(UTC)

    def process_result_value(self, value: datetime | None, dialect: Dialect) -> datetime | None:
        if value is None:
            return None
        return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


ID = String(36)


class Base(DeclarativeBase):
    type_annotation_map = {datetime: UTCDateTime, dict[str, Any]: JSON, list[Any]: JSON}  # noqa: RUF012


class Space(Base):
    __tablename__ = "space"
    id: Mapped[str] = mapped_column(ID, primary_key=True, default=new_id)
    name: Mapped[str] = mapped_column(String(200))
    description: Mapped[str] = mapped_column(Text, default="")
    profile: Mapped[str] = mapped_column(String(40), default="warehouse")
    # Счётчик журнала событий; его увеличение заодно упорядочивает записи внутри пространства.
    event_seq: Mapped[int] = mapped_column(default=0)
    is_demo: Mapped[bool] = mapped_column(default=False)
    legacy_id: Mapped[str | None] = mapped_column(String(200))
    legacy_checksum: Mapped[str | None] = mapped_column(String(64))
    created_at: Mapped[datetime] = mapped_column(default=utcnow)


class Floor(Base):
    __tablename__ = "floor"
    __table_args__ = (UniqueConstraint("space_id", "code"),)
    id: Mapped[str] = mapped_column(ID, primary_key=True, default=new_id)
    space_id: Mapped[str] = mapped_column(ForeignKey("space.id"))
    code: Mapped[str] = mapped_column(String(60))
    name: Mapped[str] = mapped_column(String(200), default="")


class MapVersion(Base):
    __tablename__ = "map_version"
    __table_args__ = (
        UniqueConstraint("floor_id", "number"),
        CheckConstraint("state IN ('draft','published','archived')", name="map_state"),
        Index("uq_map_draft", "floor_id", unique=True, sqlite_where=text("state='draft'"), postgresql_where=text("state='draft'")),
        Index("uq_map_active", "floor_id", unique=True, sqlite_where=text("state='published'"), postgresql_where=text("state='published'")),
    )
    id: Mapped[str] = mapped_column(ID, primary_key=True, default=new_id)
    space_id: Mapped[str] = mapped_column(ForeignKey("space.id"), index=True)
    floor_id: Mapped[str] = mapped_column(ForeignKey("floor.id"))
    number: Mapped[int]
    state: Mapped[str] = mapped_column(String(12), default="draft")
    revision: Mapped[int] = mapped_column(default=1)
    parent_version_id: Mapped[str | None] = mapped_column(ForeignKey("map_version.id"))
    frame: Mapped[dict[str, Any]]
    note: Mapped[str] = mapped_column(Text, default="")
    created_by: Mapped[str] = mapped_column(String(200))
    created_at: Mapped[datetime] = mapped_column(default=utcnow)
    published_at: Mapped[datetime | None]
    archived_at: Mapped[datetime | None]


class UsgEntity(Base):
    """Реестр стабильных идентификаторов: сущность одна, её состояния — в версиях карты."""

    __tablename__ = "usg_entity"
    __table_args__ = (Index("ix_entity_space_kind", "space_id", "kind"),)
    id: Mapped[str] = mapped_column(ID, primary_key=True)
    space_id: Mapped[str] = mapped_column(ForeignKey("space.id"))
    floor_id: Mapped[str] = mapped_column(ForeignKey("floor.id"))
    kind: Mapped[str] = mapped_column(String(20))
    legacy_id: Mapped[str | None] = mapped_column(String(200))
    created_at: Mapped[datetime] = mapped_column(default=utcnow)


class UsgEntityState(Base):
    __tablename__ = "usg_entity_state"
    map_version_id: Mapped[str] = mapped_column(ForeignKey("map_version.id", ondelete="CASCADE"), primary_key=True)
    entity_id: Mapped[str] = mapped_column(ForeignKey("usg_entity.id"), primary_key=True)
    parent_id: Mapped[str | None] = mapped_column(ForeignKey("usg_entity.id"))
    code: Mapped[str] = mapped_column(String(60))
    name: Mapped[str] = mapped_column(String(200), default="")
    geometry: Mapped[dict[str, Any] | None] = mapped_column(JSON(none_as_null=True))
    props: Mapped[dict[str, Any]]


class UsgRelationState(Base):
    __tablename__ = "usg_relation_state"
    map_version_id: Mapped[str] = mapped_column(ForeignKey("map_version.id", ondelete="CASCADE"), primary_key=True)
    relation_id: Mapped[str] = mapped_column(ID, primary_key=True)
    type: Mapped[str] = mapped_column(String(20))
    source_id: Mapped[str] = mapped_column(ForeignKey("usg_entity.id"))
    target_id: Mapped[str] = mapped_column(ForeignKey("usg_entity.id"))
    props: Mapped[dict[str, Any]]


class PassageBlock(Base):
    """Оперативное закрытие прохода. Не требует новой версии карты и сохраняет историю."""

    __tablename__ = "passage_block"
    __table_args__ = (
        Index(
            "uq_block_open",
            "space_id",
            "relation_id",
            unique=True,
            sqlite_where=text("lifted_at IS NULL"),
            postgresql_where=text("lifted_at IS NULL"),
        ),
    )
    id: Mapped[str] = mapped_column(ID, primary_key=True, default=new_id)
    space_id: Mapped[str] = mapped_column(ForeignKey("space.id"))
    relation_id: Mapped[str] = mapped_column(ID)
    reason: Mapped[str] = mapped_column(String(300))
    actor: Mapped[str] = mapped_column(String(200))
    blocked_at: Mapped[datetime]
    lifted_at: Mapped[datetime | None]


class MediaAsset(Base):
    __tablename__ = "media_asset"
    id: Mapped[str] = mapped_column(ID, primary_key=True, default=new_id)
    space_id: Mapped[str] = mapped_column(ForeignKey("space.id"), index=True)
    file_name: Mapped[str] = mapped_column(String(80))
    original_name: Mapped[str] = mapped_column(String(200))
    sha256: Mapped[str] = mapped_column(String(64))
    mime: Mapped[str] = mapped_column(String(40))
    size: Mapped[int]
    width: Mapped[int]
    height: Mapped[int]
    created_by: Mapped[str] = mapped_column(String(200))
    created_at: Mapped[datetime] = mapped_column(default=utcnow)


class ProductType(Base):
    __tablename__ = "product_type"
    __table_args__ = (UniqueConstraint("space_id", "sku_norm"), Index("ix_product_category", "space_id", "category"))
    id: Mapped[str] = mapped_column(ID, primary_key=True, default=new_id)
    space_id: Mapped[str] = mapped_column(ForeignKey("space.id"))
    sku: Mapped[str] = mapped_column(String(80))
    sku_norm: Mapped[str] = mapped_column(String(80))
    name: Mapped[str] = mapped_column(String(300))
    category: Mapped[str] = mapped_column(String(120), default="")
    description: Mapped[str] = mapped_column(Text, default="")
    attributes: Mapped[dict[str, Any]]
    image_id: Mapped[str | None] = mapped_column(ForeignKey("media_asset.id"))
    search_text: Mapped[str] = mapped_column(Text)
    # Растёт при любом изменении карточки или размещений товара; основа expected_revision.
    revision: Mapped[int] = mapped_column(default=1)
    created_at: Mapped[datetime] = mapped_column(default=utcnow)


class ProductPhoto(Base):
    """Дополнительный вид предмета для узнавания: другая сторона коробки, другой ракурс."""

    __tablename__ = "product_photo"
    __table_args__ = (UniqueConstraint("product_id", "media_id"),)
    id: Mapped[str] = mapped_column(ID, primary_key=True, default=new_id)
    space_id: Mapped[str] = mapped_column(ForeignKey("space.id"), index=True)
    product_id: Mapped[str] = mapped_column(ForeignKey("product_type.id"), index=True)
    media_id: Mapped[str] = mapped_column(ForeignKey("media_asset.id"))
    created_at: Mapped[datetime] = mapped_column(default=utcnow)


class ProductBarcode(Base):
    """Торговый код вида предмета. Код указывает на вид, а не на отдельную вещь."""

    __tablename__ = "product_barcode"
    __table_args__ = (UniqueConstraint("space_id", "code"),)
    id: Mapped[str] = mapped_column(ID, primary_key=True, default=new_id)
    space_id: Mapped[str] = mapped_column(ForeignKey("space.id"))
    product_id: Mapped[str] = mapped_column(ForeignKey("product_type.id"), index=True)
    code: Mapped[str] = mapped_column(String(14))


class ItemInstance(Base):
    __tablename__ = "item_instance"
    __table_args__ = (UniqueConstraint("space_id", "external_id"),)
    id: Mapped[str] = mapped_column(ID, primary_key=True, default=new_id)
    space_id: Mapped[str] = mapped_column(ForeignKey("space.id"))
    product_id: Mapped[str] = mapped_column(ForeignKey("product_type.id"), index=True)
    external_id: Mapped[str | None] = mapped_column(String(120))
    label: Mapped[str] = mapped_column(String(200), default="")
    created_at: Mapped[datetime] = mapped_column(default=utcnow)


class Placement(Base):
    """Подтверждённое размещение с полуоткрытым интервалом действия [valid_from, valid_to)."""

    __tablename__ = "placement"
    __table_args__ = (
        CheckConstraint("quantity > 0", name="placement_quantity"),
        CheckConstraint("instance_id IS NULL OR quantity = 1", name="placement_instance_quantity"),
        CheckConstraint("valid_to IS NULL OR valid_to >= valid_from", name="placement_interval"),
        Index(
            "uq_placement_instance",
            "instance_id",
            unique=True,
            sqlite_where=text("valid_to IS NULL AND instance_id IS NOT NULL"),
            postgresql_where=text("valid_to IS NULL AND instance_id IS NOT NULL"),
        ),
        Index(
            "uq_placement_aggregate",
            "product_id",
            "cell_id",
            unique=True,
            sqlite_where=text("valid_to IS NULL AND instance_id IS NULL"),
            postgresql_where=text("valid_to IS NULL AND instance_id IS NULL"),
        ),
        Index("ix_placement_space_open", "space_id", "valid_to"),
    )
    id: Mapped[str] = mapped_column(ID, primary_key=True, default=new_id)
    space_id: Mapped[str] = mapped_column(ForeignKey("space.id"))
    product_id: Mapped[str] = mapped_column(ForeignKey("product_type.id"), index=True)
    instance_id: Mapped[str | None] = mapped_column(ForeignKey("item_instance.id"))
    cell_id: Mapped[str] = mapped_column(ForeignKey("usg_entity.id"), index=True)
    map_version_id: Mapped[str | None] = mapped_column(ForeignKey("map_version.id"))
    quantity: Mapped[int]
    position: Mapped[str | None] = mapped_column(String(12))
    source: Mapped[str] = mapped_column(String(40))
    evidence_id: Mapped[str | None] = mapped_column(ForeignKey("observation.id"))
    valid_from: Mapped[datetime]
    valid_to: Mapped[datetime | None]
    last_verified_at: Mapped[datetime]


class Observation(Base):
    """Свидетельство. Само по себе никогда не меняет подтверждённое размещение."""

    __tablename__ = "observation"
    __table_args__ = (
        CheckConstraint("status IN ('pending','confirmed','rejected')", name="observation_status"),
        Index("ix_observation_space", "space_id", "recorded_at"),
    )
    id: Mapped[str] = mapped_column(ID, primary_key=True, default=new_id)
    space_id: Mapped[str] = mapped_column(ForeignKey("space.id"))
    product_id: Mapped[str] = mapped_column(ForeignKey("product_type.id"), index=True)
    instance_id: Mapped[str | None] = mapped_column(ForeignKey("item_instance.id"))
    kind: Mapped[str] = mapped_column(String(12), default="seen")
    cell_id: Mapped[str | None] = mapped_column(ForeignKey("usg_entity.id"))
    point: Mapped[dict[str, Any] | None] = mapped_column(JSON(none_as_null=True))
    map_version_id: Mapped[str | None] = mapped_column(ForeignKey("map_version.id"))
    source: Mapped[str] = mapped_column(String(100))
    external_id: Mapped[str | None] = mapped_column(String(120))
    note: Mapped[str] = mapped_column(Text, default="")
    media_id: Mapped[str | None] = mapped_column(ForeignKey("media_asset.id"))
    raw_score: Mapped[float | None]
    algorithm: Mapped[str | None] = mapped_column(String(120))
    # Что именно прочитано на снимке: текст, формат, углы, версия декодера, исходное сопоставление.
    decoded: Mapped[dict[str, Any] | None] = mapped_column(JSON(none_as_null=True))
    address_resolution: Mapped[dict[str, Any] | None] = mapped_column(JSON(none_as_null=True))
    association: Mapped[dict[str, Any] | None] = mapped_column(JSON(none_as_null=True))
    observed_at: Mapped[datetime]
    recorded_at: Mapped[datetime]
    actor: Mapped[str] = mapped_column(String(200))
    status: Mapped[str] = mapped_column(String(12), default="pending")
    reviewed_by: Mapped[str | None] = mapped_column(String(200))
    reviewed_at: Mapped[datetime | None]
    review_reason: Mapped[str | None] = mapped_column(Text)
    legacy_id: Mapped[str | None] = mapped_column(String(200))


class ChangeEvent(Base):
    """Неизменяемый журнал. UPDATE и DELETE запрещены триггерами БД."""

    __tablename__ = "change_event"
    __table_args__ = (UniqueConstraint("space_id", "seq"),)
    id: Mapped[str] = mapped_column(ID, primary_key=True, default=new_id)
    space_id: Mapped[str] = mapped_column(ForeignKey("space.id"))
    seq: Mapped[int]
    kind: Mapped[str] = mapped_column(String(40))
    product_id: Mapped[str | None] = mapped_column(ID, index=True)
    instance_id: Mapped[str | None] = mapped_column(ID)
    before: Mapped[list[Any]]
    after: Mapped[list[Any]]
    evidence_id: Mapped[str | None] = mapped_column(ID)
    reason: Mapped[str] = mapped_column(Text, default="")
    actor: Mapped[str] = mapped_column(String(200))
    occurred_at: Mapped[datetime]
    recorded_at: Mapped[datetime]


class IdempotencyRecord(Base):
    __tablename__ = "idempotency_record"
    space_id: Mapped[str] = mapped_column(ForeignKey("space.id"), primary_key=True)
    key: Mapped[str] = mapped_column(String(100), primary_key=True)
    request_hash: Mapped[str] = mapped_column(String(64))
    response: Mapped[dict[str, Any]]
    created_at: Mapped[datetime] = mapped_column(default=utcnow)


class User(Base):
    __tablename__ = "app_user"
    id: Mapped[str] = mapped_column(ID, primary_key=True, default=new_id)
    name: Mapped[str] = mapped_column(String(200), unique=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    is_admin: Mapped[bool] = mapped_column(default=False)
    disabled: Mapped[bool] = mapped_column(default=False)
    created_at: Mapped[datetime] = mapped_column(default=utcnow)
    # Роль во всех помещениях. Заполнена у телефонов, подключённых по коду: помещения они видят те же, что и компьютер.
    everywhere_role: Mapped[str | None] = mapped_column(String(12))
    last_seen_at: Mapped[datetime | None]


class AppSetting(Base):
    """Настройки самой программы, а не помещения."""

    __tablename__ = "app_setting"
    key: Mapped[str] = mapped_column(String(60), primary_key=True)
    value: Mapped[str] = mapped_column(String(300))


class Membership(Base):
    __tablename__ = "membership"
    __table_args__ = (CheckConstraint("role IN ('viewer','operator','admin')", name="membership_role"),)
    user_id: Mapped[str] = mapped_column(ForeignKey("app_user.id"), primary_key=True)
    space_id: Mapped[str] = mapped_column(ForeignKey("space.id"), primary_key=True)
    role: Mapped[str] = mapped_column(String(12))


class AuditRecord(Base):
    __tablename__ = "audit_record"
    id: Mapped[str] = mapped_column(ID, primary_key=True, default=new_id)
    space_id: Mapped[str | None] = mapped_column(ID, index=True)
    actor: Mapped[str] = mapped_column(String(200))
    action: Mapped[str] = mapped_column(String(80))
    target: Mapped[str] = mapped_column(String(300), default="")
    at: Mapped[datetime] = mapped_column(default=utcnow)


class Database:
    """Движок, миграции и единица работы (одна транзакция на сценарий)."""

    def __init__(self, url: str) -> None:
        self.url = url
        self.engine = _make_engine(url)
        self._sessions = sessionmaker(self.engine, expire_on_commit=False)

    def migrate(self) -> None:
        config = Config()
        config.set_main_option("script_location", str(Path(__file__).resolve().parent.parent / "migrations"))
        with self.engine.begin() as connection:
            config.attributes["connection"] = connection
            command.upgrade(config, "head")

    @contextmanager
    def session(self) -> Iterator[Session]:
        with self._sessions() as session, session.begin():
            yield session

    def ping(self) -> str:
        with self.engine.connect() as connection:
            return str(connection.execute(text("SELECT version_num FROM alembic_version")).scalar_one())

    def close(self) -> None:
        self.engine.dispose()


def _make_engine(url: str) -> Engine:
    parsed = make_url(url)
    if parsed.get_backend_name() != "sqlite":
        return create_engine(url, pool_pre_ping=True)
    engine = create_engine(url, connect_args={"check_same_thread": False, "timeout": 15})

    # Транзакциями управляет SQLAlchemy: стандартный режим sqlite3 открывает их слишком поздно,
    # и чтение перед записью оказывалось бы вне транзакции.
    @event.listens_for(engine, "connect")
    def _configure(connection: Any, _: Any) -> None:
        connection.isolation_level = None
        connection.execute("PRAGMA foreign_keys=ON")
        connection.execute("PRAGMA journal_mode=WAL")

    @event.listens_for(engine, "begin")
    def _begin(connection: Any) -> None:
        connection.exec_driver_sql("BEGIN IMMEDIATE")

    return engine
