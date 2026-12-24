"""Перенос данных: версионированный JSON всего пространства и CSV каталога."""

from __future__ import annotations

import csv
import io
from datetime import datetime
from typing import Any
from uuid import UUID, uuid5

from sqlalchemy import inspect, select

from ..domain.errors import Conflict, DomainError, Invalid
from ..domain.memory import normalize_text
from ..infrastructure.db import (
    Base,
    ChangeEvent,
    Floor,
    ItemInstance,
    MapVersion,
    MediaAsset,
    Observation,
    PassageBlock,
    Placement,
    ProductBarcode,
    ProductType,
    Space,
    UsgEntity,
    UsgEntityState,
    UsgRelationState,
    UTCDateTime,
    new_id,
)
from . import catalog, memory
from .context import Ctx
from .maps import active_addresses, diagnose, load_graph

EXPORT_FORMAT = "objectmap-space"
EXPORT_VERSION = 1
# Таблицы, которых нет в экспорте 2.0.0.dev1: такой файл по-прежнему загружается.
OPTIONAL = frozenset({"barcodes"})
HEADERS = {
    "sku": "Артикул",
    "name": "Название",
    "category": "Категория",
    "description": "Описание",
    "address": "Место",
    "quantity": "Количество",
    "external_id": "Метка вещи",
}
# Заголовки, которые люди пишут сами. Английские имена столбцов тоже принимаются.
SYNONYMS = {
    **{title.casefold(): key for key, title in HEADERS.items()},
    "наименование": "name",
    "товар": "name",
    "предмет": "name",
    "код": "sku",
    "адрес": "address",
    "ячейка": "address",
    "кол-во": "quantity",
    "остаток": "quantity",
    "инвентарный номер": "external_id",
}
CSV_COLUMNS = ("sku", "name", "category", "description", "address", "quantity", "external_id")

# Порядок важен при импорте: сначала таблицы, на которые ссылаются остальные.
TABLES: tuple[tuple[str, type[Base]], ...] = (
    ("floors", Floor),
    ("map_versions", MapVersion),
    ("entities", UsgEntity),
    ("entity_states", UsgEntityState),
    ("relation_states", UsgRelationState),
    ("passage_blocks", PassageBlock),
    ("products", ProductType),
    ("barcodes", ProductBarcode),
    ("instances", ItemInstance),
    ("observations", Observation),
    ("placements", Placement),
    ("events", ChangeEvent),
)


def _row(record: Base) -> dict[str, Any]:
    result = {}
    for column in inspect(type(record)).columns:
        value = getattr(record, column.key)
        result[column.key] = value.isoformat() if isinstance(value, datetime) else value
    return result


def export_space(ctx: Ctx, space_id: str) -> dict[str, Any]:
    space = ctx.space(space_id)
    document: dict[str, Any] = {
        "format": EXPORT_FORMAT,
        "version": EXPORT_VERSION,
        "exported_at": ctx.clock().isoformat(),
        "space": _row(space),
    }
    version_ids = list(ctx.session.scalars(select(MapVersion.id).where(MapVersion.space_id == space_id)))
    for name, model in TABLES:
        scope = model.map_version_id.in_(version_ids) if model in (UsgEntityState, UsgRelationState) else model.space_id == space_id  # type: ignore[attr-defined]
        order = [c for c in inspect(model).primary_key]
        document[name] = [_row(r) for r in ctx.session.scalars(select(model).where(scope).order_by(*order))]
    media = ctx.session.scalars(select(MediaAsset).where(MediaAsset.space_id == space_id).order_by(MediaAsset.id))
    # Файлы изображений в JSON не входят: их переносит команда backup.
    document["media_not_included"] = [{"id": m.id, "sha256": m.sha256, "mime": m.mime, "size": m.size} for m in media]
    ctx.audit("space.export", space.name, space_id)
    return document


def import_space(ctx: Ctx, document: dict[str, Any], name: str | None = None) -> tuple[Space, list[str]]:
    """Восстановить пространство под новыми идентификаторами. Любая ошибка отменяет импорт целиком."""
    ctx.require_admin()
    if document.get("format") != EXPORT_FORMAT or document.get("version") != EXPORT_VERSION:
        raise Invalid("EXPORT_UNSUPPORTED", "Это не экспорт пространства ObjectMap поддерживаемой версии")
    space_id = new_id()
    try:
        ids = {str(document["space"]["id"]): space_id}
        for table, model in TABLES:
            if model not in (UsgEntityState, UsgRelationState):
                ids.update({str(UUID(r["id"])): str(uuid5(UUID(space_id), r["id"])) for r in _rows(document, table)})
        ids.update({str(UUID(r["relation_id"])): str(uuid5(UUID(space_id), r["relation_id"])) for r in document["relation_states"]})
        media = {m["id"] for m in document.get("media_not_included", [])}
        space = Space(
            **{**_columns(Space, document["space"], ids, media), "name": (name or document["space"]["name"]).strip(), "is_demo": False}
        )
        ctx.session.add(space)
        ctx.session.flush()
        for table, model in TABLES:
            records = [model(**_columns(model, row, ids, media)) for row in _rows(document, table)]
            if model is MapVersion:
                records.sort(key=lambda v: v.number)  # type: ignore[attr-defined]
                for record in records:  # версия ссылается на предыдущую версию этой же таблицы
                    ctx.session.add(record)
                    ctx.session.flush()
            else:
                ctx.session.add_all(records)
                ctx.session.flush()
    except DomainError:
        raise
    except Exception as exc:  # повреждённый файл может нарушить любое ограничение схемы
        raise Invalid("IMPORT_FAILED", "Файл экспорта повреждён или нарушает правила целостности", {"error": type(exc).__name__}) from exc
    _verify_import(ctx, space)
    warnings = [f"Изображений не перенесено: {len(media)}. Их файлы не входят в JSON"] if media else []
    ctx.audit("space.import", space.name, space_id)
    return space, warnings


def _rows(document: dict[str, Any], table: str) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = document.get(table, []) if table in OPTIONAL else document[table]
    return rows


def _columns(model: type[Base], row: dict[str, Any], ids: dict[str, str], media: set[str]) -> dict[str, Any]:
    names = {column.key: column.type for column in inspect(model).columns}
    result = _translate({key: row.get(key) for key in names}, ids, media)
    for key, kind in names.items():
        if isinstance(kind, UTCDateTime) and result[key] is not None:
            result[key] = datetime.fromisoformat(result[key])
    return result


def _translate(value: Any, ids: dict[str, str], media: set[str]) -> Any:
    """Заменить идентификаторы во всех значениях, включая JSON-поля.

    Ссылка на запись, которой нет в файле, — ошибка: иначе импорт мог бы сослаться на данные чужого
    пространства той же базы. Исключение — изображения: они в файл не входят, ссылка обнуляется.
    """
    if isinstance(value, dict):
        result: dict[str, Any] = {}
        for key, item in value.items():
            if isinstance(item, dict) and item.get("media_id") in media and key == "plan":
                result[key] = None
            elif isinstance(item, str) and (key == "id" or key.endswith("_id")) and key not in ("legacy_id", "external_id"):
                if item not in ids and item not in media:
                    raise Invalid("IMPORT_FAILED", f"Поле {key} ссылается на запись, которой нет в файле", {"id": item})
                result[key] = ids.get(item)
            else:
                result[key] = _translate(item, ids, media)
        return result
    return [_translate(v, ids, media) for v in value] if isinstance(value, list) else value


def _verify_import(ctx: Ctx, space: Space) -> None:
    for version in ctx.session.scalars(select(MapVersion).where(MapVersion.space_id == space.id)):
        load_graph(ctx, version)
        errors = [
            i for i in diagnose(ctx, version) if i.severity == "structural" or (version.state == "published" and i.severity == "error")
        ]
        if errors:
            raise Invalid("IMPORT_FAILED", errors[0].message, {"issues": [i.as_dict() for i in errors[:20]]})
    report = memory.integrity(ctx, space.id)
    if not report["ok"]:
        raise Invalid("IMPORT_FAILED", "Размещения в файле не согласованы с журналом событий", report)


# ---------- CSV ----------


def _safe_cell(value: Any) -> str:
    """Таблицы исполняют текст, начинающийся с этих символов, как формулу."""
    text = str(value)
    return f"'{text}" if text[:1] in ("=", "+", "-", "@", "\t", "\r") else text


def _plain(value: str | None) -> str:
    text = (value or "").strip()
    return text[1:] if len(text) > 1 and text[0] == "'" and text[1] in "=+-@" else text


def export_csv(ctx: Ctx, space_id: str) -> str:
    ctx.space(space_id)
    products = list(ctx.session.scalars(select(ProductType).where(ProductType.space_id == space_id).order_by(ProductType.sku_norm)))
    buffer = io.StringIO()
    writer = csv.writer(buffer, delimiter=";", lineterminator="\r\n")
    writer.writerow([HEADERS[c] for c in CSV_COLUMNS])
    for start in range(0, len(products), 500):
        for item in catalog.product_views(ctx, space_id, products[start : start + 500]):
            base = [item["sku"], item["name"], item["category"], item["description"]]
            for p in item["placements"] or [None]:
                place = (
                    [p["address"]["text"] if p["address"] else "", p["quantity"], (p["instance"] or {}).get("external_id") or ""]
                    if p
                    else ["", "", ""]
                )
                writer.writerow([_safe_cell(v) for v in (*base, *place)])
    return "\ufeff" + buffer.getvalue()


def import_csv(ctx: Ctx, space_id: str, text: str, dry_run: bool) -> dict[str, Any]:
    """Привести каталог и размещения к файлу; повторный импорт того же файла ничего не меняет.

    При ошибке хотя бы в одной строке не записывается ничего."""
    ctx.space(space_id, "operator")
    text = text.removeprefix("\ufeff")
    header = text.split("\n", 1)[0]
    reader = csv.DictReader(io.StringIO(text), delimiter=";" if ";" in header else ",")
    names = [(name or "").strip().casefold() for name in reader.fieldnames or []]
    reader.fieldnames = [SYNONYMS.get(name, name) for name in names]
    if len(set(filter(None, reader.fieldnames))) < len(list(filter(None, reader.fieldnames))):
        raise Invalid("CSV_COLUMNS", "Два столбца означают одно и то же. Оставьте один")
    missing = {"sku", "name"} - set(reader.fieldnames)
    if missing:
        raise Invalid(
            "CSV_COLUMNS", f"Нет обязательных столбцов: {', '.join(HEADERS[m] for m in sorted(missing))}", {"expected": list(CSV_COLUMNS)}
        )
    cells: dict[str, list[str]] = {}
    for cell_id, address in active_addresses(ctx, space_id).items():
        cells.setdefault(str(address).casefold(), []).append(cell_id)
    products = {p.sku_norm: p for p in ctx.session.scalars(select(ProductType).where(ProductType.space_id == space_id))}
    errors: list[dict[str, Any]] = []
    counts = {"rows": 0, "products_created": 0, "placements_changed": 0}
    outer = ctx.session.begin_nested()
    for number, raw in enumerate(reader, start=2):
        row = {k: _plain(v) for k, v in raw.items() if k and isinstance(v, str)}
        if not any(row.values()):
            continue
        counts["rows"] += 1
        try:
            with ctx.session.begin_nested():
                created, placed = _import_row(ctx, space_id, row, products, cells)
            counts["products_created"] += created
            counts["placements_changed"] += placed
        except DomainError as exc:
            products = {k: p for k, p in products.items() if inspect(p).persistent}
            errors.append({"line": number, "code": exc.code, "message": exc.message})
        if len(errors) >= 100:
            break
    applied = not errors and not dry_run
    outer.commit() if applied else outer.rollback()
    if applied:
        ctx.audit("catalog.import", f"{counts['rows']} строк", space_id)
    return {**counts, "errors": errors, "applied": applied}


def _import_row(
    ctx: Ctx, space_id: str, row: dict[str, str], products: dict[str, ProductType], cells: dict[str, list[str]]
) -> tuple[bool, bool]:
    key = normalize_text(row.get("sku", ""))
    product = products.get(key)
    created = product is None
    if product is None:
        data = {k: row.get(k, "") for k in ("sku", "name", "category", "description")}
        product = products[key] = catalog.create_product(ctx, space_id, data)
    if not row.get("address"):
        return created, False
    places = cells.get(row["address"].casefold(), [])
    if not places:
        raise Invalid("CELL_NOT_FOUND", f"Адреса «{row['address']}» нет на действующей карте")
    if len(places) > 1:
        raise Invalid("AMBIGUOUS_ADDRESS", f"Адрес «{row['address']}» есть на нескольких этажах. Дайте стеллажам разные коды")
    cell_id = places[0]
    try:
        quantity = int(row.get("quantity") or 1)
    except ValueError as exc:
        raise Invalid("INVALID_QUANTITY", f"Количество «{row['quantity']}» не является целым числом") from exc
    open_here = select(Placement).where(Placement.product_id == product.id, Placement.valid_to.is_(None))
    if row.get("external_id"):
        instance = ctx.session.scalar(
            select(ItemInstance).where(ItemInstance.space_id == space_id, ItemInstance.external_id == row["external_id"])
        )
        if instance is not None:
            current = ctx.session.scalar(open_here.where(Placement.instance_id == instance.id))
            if instance.product_id != product.id or (current is not None and current.cell_id != cell_id):
                raise Conflict("EXTERNAL_ID_EXISTS", "Экземпляр с этой меткой уже размещён иначе. Оформите перенос через наблюдение")
            if current is not None:
                return created, False
        instance = instance or catalog.create_instance(ctx, product.id, row["external_id"], "")
        memory.add_placement(ctx, product.id, product.revision, cell_id, quantity, instance.id, reason="Импорт CSV", source="csv_import")
        return created, True
    current = ctx.session.scalar(open_here.where(Placement.instance_id.is_(None), Placement.cell_id == cell_id))
    if current is None:
        memory.add_placement(ctx, product.id, product.revision, cell_id, quantity, reason="Импорт CSV", source="csv_import")
    elif current.quantity != quantity:
        memory.change_placement(ctx, current.id, product.revision, quantity=quantity, reason="Импорт CSV")
    else:
        return created, False
    return created, True
