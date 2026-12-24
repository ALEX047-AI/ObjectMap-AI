"""Каталог: типы предметов, экземпляры и поиск с учётом мест хранения."""

from __future__ import annotations

from typing import Any

from sqlalchemy import Select, and_, case, delete, exists, func, select, update

from ..domain.errors import Conflict, Invalid, NotFound
from ..domain.labels import checked_gtin
from ..domain.memory import normalize_text
from ..domain.search import other_layout, similar
from ..domain.usg import Kind
from ..infrastructure.db import ItemInstance, MediaAsset, Observation, Placement, ProductBarcode, ProductPhoto, ProductType
from .context import Ctx
from .maps import active_addresses, active_graphs


def _search_text(product: ProductType, barcodes: list[str]) -> str:
    values = [product.sku, product.name, product.category, product.description, *map(str, product.attributes.values()), *barcodes]
    return normalize_text(" ".join(values))


def barcodes_of(ctx: Ctx, product_ids: list[str]) -> dict[str, list[str]]:
    result: dict[str, list[str]] = {}
    query = select(ProductBarcode).where(ProductBarcode.product_id.in_(product_ids)).order_by(ProductBarcode.code)
    for barcode in ctx.session.scalars(query):
        result.setdefault(barcode.product_id, []).append(barcode.code)
    return result


def _set_barcodes(ctx: Ctx, product: ProductType, codes: list[str]) -> list[str]:
    """Заменить торговые коды. Один код в пространстве принадлежит одному виду предмета."""
    wanted = sorted({checked_gtin(code) for code in codes})
    owner = ctx.session.scalar(
        select(ProductBarcode)
        .where(ProductBarcode.space_id == product.space_id, ProductBarcode.code.in_(wanted), ProductBarcode.product_id != product.id)
        .limit(1)
    )
    if owner:
        raise Conflict("BARCODE_EXISTS", f"Штрихкод {owner.code} уже принадлежит другому предмету", {"product_id": owner.product_id})
    ctx.session.execute(delete(ProductBarcode).where(ProductBarcode.product_id == product.id))
    ctx.session.add_all(ProductBarcode(space_id=product.space_id, product_id=product.id, code=code) for code in wanted)
    ctx.session.flush()
    return wanted


def save_media(ctx: Ctx, space_id: str, data: bytes, original_name: str) -> MediaAsset:
    """Сохранить изображение. Если запись в базе не удалась, файл не остаётся."""
    ctx.space(space_id, "operator")
    store = ctx.services.media
    stored = store.save(data)
    try:
        media = MediaAsset(
            space_id=space_id,
            file_name=stored.file_name,
            original_name=original_name[:200],
            sha256=stored.sha256,
            mime=stored.mime,
            size=stored.size,
            width=stored.width,
            height=stored.height,
            created_by=ctx.actor.name,
            created_at=ctx.clock(),
        )
        ctx.session.add(media)
        ctx.session.flush()
    except Exception:
        store.discard(stored.file_name)
        raise
    ctx.audit("media.upload", media.id, space_id)
    return media


def _photos_of(ctx: Ctx, product_ids: list[str]) -> dict[str, list[str]]:
    result: dict[str, list[str]] = {}
    query = select(ProductPhoto).where(ProductPhoto.product_id.in_(product_ids)).order_by(ProductPhoto.created_at, ProductPhoto.id)
    for photo in ctx.session.scalars(query):
        result.setdefault(photo.product_id, []).append(photo.media_id)
    return result


def _set_photos(ctx: Ctx, product: ProductType, media_ids: list[str]) -> None:
    """Дополнительные виды предмета. Файлы и прежние наблюдения не затрагиваются, меняются только ссылки."""
    wanted = [m for m in dict.fromkeys(media_ids) if m != product.image_id]
    known = set(ctx.session.scalars(select(MediaAsset.id).where(MediaAsset.id.in_(wanted), MediaAsset.space_id == product.space_id)))
    if known != set(wanted):
        raise NotFound("MEDIA_NOT_FOUND", "Изображение не найдено")
    present = set(_photos_of(ctx, [product.id]).get(product.id, []))
    ctx.session.execute(delete(ProductPhoto).where(ProductPhoto.product_id == product.id, ProductPhoto.media_id.not_in(wanted)))
    for media_id in wanted:
        if media_id not in present:
            ctx.session.add(ProductPhoto(space_id=product.space_id, product_id=product.id, media_id=media_id, created_at=ctx.clock()))
    ctx.session.flush()


def get_product(ctx: Ctx, product_id: str, role: str = "viewer") -> ProductType:
    product = ctx.session.get(ProductType, product_id)
    if product is None or ctx.actor.role_in(product.space_id) is None:
        raise NotFound("PRODUCT_NOT_FOUND", "Предмет не найден")
    ctx.space(product.space_id, role)
    return product


def claim_product(ctx: Ctx, product: ProductType, expected_revision: int | None) -> None:
    """Увеличить ревизию товара; при ожидаемой ревизии — только если её никто не изменил."""
    query = update(ProductType).where(ProductType.id == product.id)
    if expected_revision is not None:
        query = query.where(ProductType.revision == expected_revision)
    done = ctx.session.execute(query.values(revision=ProductType.revision + 1).execution_options(synchronize_session=False))
    if done.rowcount != 1:  # type: ignore[attr-defined]
        ctx.session.refresh(product)
        raise Conflict(
            "REVISION_CONFLICT",
            "Данные предмета изменились. Обновите карточку",
            {"expected": expected_revision, "current": product.revision},
        )
    ctx.session.refresh(product)


def _apply(ctx: Ctx, product: ProductType, data: dict[str, Any]) -> None:
    for key in ("sku", "name", "category", "description"):
        if key in data:
            setattr(product, key, (data[key] or "").strip())
    if "attributes" in data:
        product.attributes = {str(k).strip(): v for k, v in data["attributes"].items() if str(k).strip() and str(v).strip()}
    if "image_id" in data:
        image = ctx.session.get(MediaAsset, data["image_id"]) if data["image_id"] else None
        if data["image_id"] and (image is None or image.space_id != product.space_id):
            raise NotFound("MEDIA_NOT_FOUND", "Изображение не найдено")
        product.image_id = data["image_id"]
    if not product.sku or not product.name:
        raise Invalid("PRODUCT_FIELDS_REQUIRED", "Укажите артикул и название")
    product.sku_norm = normalize_text(product.sku)
    product.search_text = _search_text(product, [])
    duplicate = ctx.session.scalar(
        select(ProductType.id)
        .where(ProductType.space_id == product.space_id, ProductType.sku_norm == product.sku_norm, ProductType.id != (product.id or ""))
        .execution_options(autoflush=False)
    )
    if duplicate:
        raise Conflict("SKU_EXISTS", f"Артикул «{product.sku}» уже есть в каталоге", {"product_id": duplicate})


def create_product(ctx: Ctx, space_id: str, data: dict[str, Any]) -> ProductType:
    ctx.space(space_id, "operator")
    product = ProductType(
        space_id=space_id, sku="", name="", category="", description="", attributes={}, revision=1, created_at=ctx.clock()
    )
    _apply(ctx, product, data)
    ctx.session.add(product)
    ctx.session.flush()
    _set_photos(ctx, product, data.get("photo_ids") or [])
    product.search_text = _search_text(product, _set_barcodes(ctx, product, data.get("barcodes") or []))
    ctx.session.flush()
    ctx.audit("product.create", product.sku, space_id)
    return product


def update_product(ctx: Ctx, product_id: str, expected_revision: int, data: dict[str, Any]) -> ProductType:
    product = get_product(ctx, product_id, "operator")
    claim_product(ctx, product, expected_revision)
    _apply(ctx, product, data)
    if "photo_ids" in data:
        _set_photos(ctx, product, data["photo_ids"])
    codes = _set_barcodes(ctx, product, data["barcodes"]) if "barcodes" in data else barcodes_of(ctx, [product.id]).get(product.id, [])
    product.search_text = _search_text(product, codes)
    ctx.session.flush()
    ctx.audit("product.update", product.sku, product.space_id)
    return product


def delete_product(ctx: Ctx, product_id: str) -> None:
    """Удалить можно только карточку без истории: иначе пропали бы доказательства."""
    product = get_product(ctx, product_id, "operator")
    used = any(
        ctx.session.scalar(select(model.id).where(model.product_id == product_id).limit(1))
        for model in (Placement, Observation, ItemInstance)
    )
    if used:
        raise Conflict("PRODUCT_HAS_HISTORY", "У предмета есть размещения, наблюдения или экземпляры. Карточку удалить нельзя")
    for owned in (ProductBarcode, ProductPhoto):
        ctx.session.execute(delete(owned).where(owned.product_id == product_id))
    ctx.session.delete(product)
    ctx.audit("product.delete", product.sku, product.space_id)


def create_instance(ctx: Ctx, product_id: str, external_id: str | None, label: str) -> ItemInstance:
    product = get_product(ctx, product_id, "operator")
    external_id = (external_id or "").strip() or None
    if external_id and ctx.session.scalar(
        select(ItemInstance.id).where(ItemInstance.space_id == product.space_id, ItemInstance.external_id == external_id)
    ):
        raise Conflict("EXTERNAL_ID_EXISTS", "Экземпляр с такой меткой уже зарегистрирован")
    instance = ItemInstance(
        space_id=product.space_id, product_id=product_id, external_id=external_id, label=label.strip(), created_at=ctx.clock()
    )
    ctx.session.add(instance)
    ctx.session.flush()
    ctx.audit("instance.create", external_id or instance.id, product.space_id)
    return instance


def instance_view(i: ItemInstance) -> dict[str, Any]:
    return {"id": i.id, "product_id": i.product_id, "external_id": i.external_id, "label": i.label}


def placement_view(p: Placement, addresses: dict[str, Any], instances: dict[str, ItemInstance]) -> dict[str, Any]:
    address = addresses.get(p.cell_id)
    return {
        "id": p.id,
        "product_id": p.product_id,
        "instance": instance_view(instances[p.instance_id]) if p.instance_id else None,
        "cell_id": p.cell_id,
        "address": address.as_dict() if address else None,
        "quantity": p.quantity,
        "position": p.position,
        "source": p.source,
        "evidence_id": p.evidence_id,
        "valid_from": p.valid_from,
        "valid_to": p.valid_to,
        "last_verified_at": p.last_verified_at,
    }


def product_views(ctx: Ctx, space_id: str, products: list[ProductType]) -> list[dict[str, Any]]:
    ids = [p.id for p in products]
    maps = active_graphs(ctx, space_id)
    addresses = {cell: address for _, graph in maps for cell, address in graph.addresses.items()}
    floors = {cell: version.floor_id for version, graph in maps for cell in graph.addresses}
    placements: dict[str, list[Placement]] = {}
    for placement in ctx.session.scalars(select(Placement).where(Placement.product_id.in_(ids), Placement.valid_to.is_(None))):
        placements.setdefault(placement.product_id, []).append(placement)
    instances = {i.id: i for i in ctx.session.scalars(select(ItemInstance).where(ItemInstance.product_id.in_(ids)))}
    pending = dict(
        ctx.session.execute(
            select(Observation.product_id, func.count())
            .where(Observation.product_id.in_(ids), Observation.status == "pending")
            .group_by(Observation.product_id)
        )
        .tuples()
        .all()
    )
    barcodes, photos = barcodes_of(ctx, ids), _photos_of(ctx, ids)
    result = []
    for p in products:
        views = [{**placement_view(x, addresses, instances), "floor_id": floors.get(x.cell_id)} for x in placements.get(p.id, [])]
        views.sort(key=lambda v: (v["address"]["text"] if v["address"] else "~", v["id"]))
        result.append(
            {
                "id": p.id,
                "space_id": p.space_id,
                "sku": p.sku,
                "name": p.name,
                "category": p.category,
                "description": p.description,
                "attributes": p.attributes,
                "image_id": p.image_id,
                "photo_ids": photos.get(p.id, []),
                "barcodes": barcodes.get(p.id, []),
                "revision": p.revision,
                "placements": views,
                "total_quantity": sum(v["quantity"] for v in views),
                "pending_observations": pending.get(p.id, 0),
                "instances": [instance_view(i) for i in instances.values() if i.product_id == p.id],
            }
        )
    return result


def _like(value: str) -> str:
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def search(
    ctx: Ctx,
    space_id: str,
    *,
    q: str = "",
    category: str | None = None,
    rack: str | None = None,
    level: str | None = None,
    placed: bool | None = None,
    limit: int = 50,
    offset: int = 0,
) -> dict[str, Any]:
    """Все слова запроса должны встретиться в карточке. Точный артикул выше начала названия, оно — выше прочего.

    Если так не нашлось ничего, пробуется другая раскладка, затем опечатки. Поле corrected говорит об этом
    прямо: такой ответ — догадка, а не точное совпадение.
    """
    ctx.space(space_id)
    query: Select[Any] = select(ProductType).where(ProductType.space_id == space_id)
    text = normalize_text(q)
    if category is not None:
        query = query.where(ProductType.category == category)
    here = and_(Placement.product_id == ProductType.id, Placement.valid_to.is_(None))
    if rack or level:
        cells = [
            cell.id
            for _, graph in active_graphs(ctx, space_id)
            for cell in graph.of_kind(Kind.CELL)
            if (a := graph.addresses.get(cell.id)) and (not rack or a.rack == rack) and (not level or a.level == level)
        ]
        query = query.where(exists().where(here, Placement.cell_id.in_(cells)))
    if placed is not None:
        query = query.where(exists().where(here) if placed else ~exists().where(here))
    base, corrected = query, None

    def containing(words: str) -> tuple[Select[Any], int]:
        narrowed = base
        for token in words.split():
            narrowed = narrowed.where(ProductType.search_text.like(f"%{_like(token)}%", escape="\\"))
        return narrowed, ctx.session.scalar(select(func.count()).select_from(narrowed.subquery())) or 0

    query, total = containing(text)
    typed = other_layout(text)
    if not total and typed:
        query, total = containing(typed)
        if total:
            text, corrected = typed, {"kind": "layout", "query": typed}
    if not total and text:
        cards = [(p, words) for p, words in ctx.session.execute(base.with_only_columns(ProductType.id, ProductType.search_text)).tuples()]
        for guess in filter(None, (text, typed)):
            if near := similar(guess, cards):
                page = {p.id: p for p in ctx.session.scalars(select(ProductType).where(ProductType.id.in_(near[offset : offset + limit])))}
                shown = [page[i] for i in near[offset : offset + limit]]
                more = offset + len(shown) < len(near)
                return {
                    "items": product_views(ctx, space_id, shown),
                    "total": len(near),
                    "next_offset": offset + len(shown) if more else None,
                    "corrected": {"kind": "typo", "query": guess},
                }
    rank = case(
        (ProductType.sku_norm == text, 0),
        (ProductType.sku_norm.like(f"{_like(text)}%", escape="\\"), 1),
        (ProductType.search_text.like(f"% {_like(text)}%", escape="\\"), 2),
        else_=3,
    )
    order = (rank, ProductType.sku_norm) if text else (ProductType.sku_norm,)
    products = list(ctx.session.scalars(query.order_by(*order).limit(limit).offset(offset)))
    more = offset + len(products) < total
    return {
        "items": product_views(ctx, space_id, products),
        "total": total,
        "next_offset": offset + len(products) if more else None,
        "corrected": corrected,
    }


def facets(ctx: Ctx, space_id: str) -> dict[str, Any]:
    ctx.space(space_id)
    categories = ctx.session.scalars(
        select(ProductType.category)
        .where(ProductType.space_id == space_id, ProductType.category != "")
        .distinct()
        .order_by(ProductType.category)
    )
    addresses = active_addresses(ctx, space_id).values()
    return {"categories": list(categories), "racks": sorted({a.rack for a in addresses}), "levels": sorted({a.level for a in addresses})}
