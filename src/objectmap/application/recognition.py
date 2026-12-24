"""Узнавание предмета по фотографии без метки: какие карточки похожи на снимок.

Сценарий ничего не сохраняет и ничего не решает за человека: он показывает кандидатов.
Наблюдение создаёт человек, а место в памяти меняет только подтверждение наблюдения.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import select

from ..domain.errors import DomainError, NotFound
from ..domain.recognition import POSSIBLE_AGREEING, Reference, judge
from ..infrastructure.db import MediaAsset, ProductPhoto, ProductType
from .catalog import product_views
from .context import ROLES, Ctx
from .labels import scan


def recognise(ctx: Ctx, space_id: str, image: bytes) -> dict[str, Any]:
    """Сначала метки, затем внешний вид. Прочитанная метка надёжнее сходства и показывается отдельно."""
    if ROLES.get(ctx.actor.role_in(space_id) or "", 0) < ROLES["operator"]:
        ctx.space(space_id, "operator")
    ctx.services.media.check(image)
    # Сравнение длится до секунды, поэтому список образцов читается отдельной короткой транзакцией
    # и очередь записи SQLite на время расчёта свободна.
    with ctx.services.scenario(ctx.actor, ctx.clock) as short:
        photos = _photos(short, space_id)
    look = _look(ctx, image, photos)
    try:
        labels: dict[str, Any] | None = scan(ctx, space_id, image)
    except DomainError as error:
        if error.code != "CAPABILITY_UNAVAILABLE" or look["status"] == "unavailable":
            raise
        labels = None
    products = {
        p.id: p for p in ctx.session.scalars(select(ProductType).where(ProductType.id.in_([c["product_id"] for c in look["found"]])))
    }
    views = {v["id"]: v for v in product_views(ctx, space_id, list(products.values()))}
    candidates = [{**c, "product": views[c["product_id"]]} for c in look.pop("found") if c["product_id"] in views]
    return {"labels": labels, "look": {**look, "candidates": candidates, "products_with_photo": len({p for p, _, _ in photos})}}


def _photos(ctx: Ctx, space_id: str, product_id: str | None = None) -> list[tuple[str, str, str]]:
    """Предмет, изображение и имя файла для каждой фотографии каталога."""
    main = select(ProductType.id, MediaAsset.id, MediaAsset.file_name).join(MediaAsset, MediaAsset.id == ProductType.image_id)
    more = (
        select(ProductPhoto.product_id, MediaAsset.id, MediaAsset.file_name)
        .join(MediaAsset, MediaAsset.id == ProductPhoto.media_id)
        .order_by(ProductPhoto.created_at)
    )
    rows = [
        *ctx.session.execute(main.where(ProductType.space_id == space_id).order_by(ProductType.sku_norm)).tuples(),
        *ctx.session.execute(more.where(ProductPhoto.space_id == space_id)).tuples(),
    ]
    return [row for row in rows if product_id in (None, row[0])]


def _references(ctx: Ctx, photos: list[tuple[str, str, str]]) -> list[tuple[str, Reference]]:
    """Признаки образцов. Изображение в хранилище не меняется, поэтому рассчитывается один раз за запуск."""
    result = []
    for product_id, media_id, file_name in photos:
        path = ctx.services.media.path(file_name)
        if path.is_file():
            result.append((product_id, ctx.services.reference(media_id, path)))
    return result


def _look(ctx: Ctx, image: bytes, photos: list[tuple[str, str, str]]) -> dict[str, Any]:
    matcher = ctx.services.matcher
    if not matcher.version:
        return {"status": "unavailable", "matcher": "", "features": 0, "found": []}
    known = _references(ctx, photos)
    if not known:
        return {"status": "no_photos", "matcher": matcher.version, "features": 0, "found": []}
    sighting = matcher.find(image, [r for _, r in known])
    best, seen = [], set()
    for hit in sighting.found:
        if known[hit.index][0] not in seen:  # у предмета может быть несколько фотографий, считается лучшая
            seen.add(known[hit.index][0])
            best.append(hit)
    status, likely = judge(best)
    return {
        "status": status,
        "matcher": matcher.version,
        "features": sighting.features,
        "found": [{"product_id": known[h.index][0], "agreeing": h.agreeing, "outline": [list(p) for p in h.outline]} for h in likely],
    }


def seen_on_media(ctx: Ctx, media: MediaAsset, product_id: str) -> dict[str, Any]:
    """Перепроверить на сохранённом снимке, что выбранный предмет действительно похож на свои фотографии.

    Сервер не верит клиенту на слово: запись «узнан по фото» появляется, только если сходство подтверждается.
    """
    path = ctx.services.media.path(media.file_name)
    if not path.is_file():
        raise NotFound("MEDIA_FILE_MISSING", "Файл изображения отсутствует в хранилище")
    known = _references(ctx, _photos(ctx, media.space_id, product_id))
    found = ctx.services.matcher.find(path.read_bytes(), [r for _, r in known]).found if known else ()
    if not found or found[0].agreeing < POSSIBLE_AGREEING:
        raise NotFound("ITEM_NOT_IN_IMAGE", "На этой фотографии предмет не похож на снимки из своей карточки")
    return {
        "method": "look",
        "matcher": ctx.services.matcher.version,
        "agreeing": found[0].agreeing,
        "outline": [list(p) for p in found[0].outline],
        "image_sha256": media.sha256,
    }
