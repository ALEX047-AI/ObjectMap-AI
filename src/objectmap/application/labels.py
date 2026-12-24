"""Чтение меток: что изображено на метке и к какому объекту пространства она относится.

Сценарий ничего не меняет и не сохраняет кадр. Наблюдение создаёт человек отдельным действием,
а место в памяти меняет только подтверждение наблюдения.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import select

from ..domain.errors import NotFound
from ..domain.labels import RETAIL, DecodedLabel, own_label, parse_own
from ..domain.memory import normalize_text
from ..infrastructure.db import ItemInstance, MediaAsset, ProductBarcode, ProductType
from .catalog import get_product, instance_view
from .context import ROLES, Ctx
from .maps import active_addresses


def scan(ctx: Ctx, space_id: str, image: bytes) -> dict[str, Any]:
    """Прочитать метки на присланном изображении."""
    if ROLES.get(ctx.actor.role_in(space_id) or "", 0) < ROLES["operator"]:
        ctx.space(space_id, "operator")
    # Чтение идёт до первого обращения к базе: распознавание кадра не держит блокировку записи SQLite.
    ctx.services.media.check(image)
    decoding = ctx.services.labels.decode(image)
    ctx.space(space_id, "operator")
    items = [{**label.as_dict(), "match": match(ctx, space_id, label)} for label in decoding.labels]
    subjects = {i["match"]["key"] for i in items if i["match"]["kind"] in ("product", "instance")}
    cells = {i["match"]["key"] for i in items if i["match"]["kind"] == "cell"}
    if not items:
        status = "nothing"
    elif len(subjects) > 1 or len(cells) > 1 or any(i["match"]["kind"] == "conflict" for i in items):
        status = "choose"
    elif subjects:
        status = "matched"
    else:
        status = "only_cell" if cells else "unknown"
    return {
        "status": status,
        "labels": items,
        "unreadable": decoding.unreadable,
        "decoder": decoding.decoder,
        "image": {"width": decoding.width, "height": decoding.height},
    }


def match(ctx: Ctx, space_id: str, label: DecodedLabel) -> dict[str, Any]:
    """Сопоставить текст метки с известными объектами пространства.

    Метка экземпляра указывает на одну вещь, артикул и торговый код — только на вид предмета.
    Если текст подходит разным предметам, выбирает человек.
    """
    own = parse_own(label.text)
    if own:
        return _own(ctx, space_id, *own)
    found: list[dict[str, Any]] = []
    tagged = ctx.session.scalar(select(ItemInstance).where(ItemInstance.space_id == space_id, ItemInstance.external_id == label.text))
    if tagged:
        found.append(_instance_match(ctx, tagged))
    wanted = [ProductType.sku_norm == normalize_text(label.text)]
    if label.format in RETAIL and label.text.isdigit() and len(label.text) in (8, 12, 13):
        code = label.text.rjust(13, "0") if len(label.text) == 12 else label.text
        wanted.append(
            ProductType.id.in_(select(ProductBarcode.product_id).where(ProductBarcode.space_id == space_id, ProductBarcode.code == code))
        )
    for condition in wanted:
        product = ctx.session.scalar(select(ProductType).where(ProductType.space_id == space_id, condition))
        if product and product.id not in {f["product"]["id"] for f in found}:
            found.append(_product_match(product))
    if not found:
        return {"kind": "unknown", "key": None}
    if len(found) > 1:
        return {"kind": "conflict", "key": None, "candidates": found}
    return found[0]


def _own(ctx: Ctx, space_id: str, subject: str, subject_id: str) -> dict[str, Any]:
    if subject == "cell":
        address = active_addresses(ctx, space_id).get(subject_id)
        return (
            {"kind": "cell", "key": subject_id, "cell_id": subject_id, "address": str(address)}
            if address
            else {"kind": "unknown", "key": None}
        )
    if subject == "product":
        product = ctx.session.get(ProductType, subject_id)
        return _product_match(product) if product and product.space_id == space_id else {"kind": "unknown", "key": None}
    instance = ctx.session.get(ItemInstance, subject_id)
    return _instance_match(ctx, instance) if instance and instance.space_id == space_id else {"kind": "unknown", "key": None}


def _product_match(product: ProductType) -> dict[str, Any]:
    return {"kind": "product", "key": product.id, "product": {"id": product.id, "sku": product.sku, "name": product.name}}


def _instance_match(ctx: Ctx, instance: ItemInstance) -> dict[str, Any]:
    product = _product_match(ctx.session.get_one(ProductType, instance.product_id))["product"]
    return {"kind": "instance", "key": instance.id, "product": product, "instance": instance_view(instance)}


def read_from_media(ctx: Ctx, media: MediaAsset, text: str) -> dict[str, Any]:
    """Найти на сохранённом снимке метку, на которую ссылается наблюдение.

    Сервер не верит клиенту на слово: запись «прочитано с фотографии» появляется, только если
    метка действительно читается на приложенном изображении.
    """
    path = ctx.services.media.path(media.file_name)
    if not path.is_file():
        raise NotFound("MEDIA_FILE_MISSING", "Файл изображения отсутствует в хранилище")
    decoding = ctx.services.labels.decode(path.read_bytes())
    label = next((item for item in decoding.labels if item.text == text), None)
    if label is None:
        raise NotFound("LABEL_NOT_IN_IMAGE", "Этой метки нет на приложенной фотографии")
    matched = [match(ctx, media.space_id, item) for item in decoding.labels]
    return {
        **label.as_dict(),
        "decoder": decoding.decoder,
        "image_sha256": media.sha256,
        "image_size": [decoding.width, decoding.height],
        "labels_total": len(decoding.labels),
        "match": match(ctx, media.space_id, label),
        "cells": {m["cell_id"]: m["address"] for m in matched if m["kind"] == "cell"},
    }


def label_image(ctx: Ctx, space_id: str, subject: str, subject_id: str) -> bytes:
    """QR-метка для печати: ячейка, вид предмета или отдельный экземпляр."""
    ctx.space(space_id)
    if subject == "cell":
        known = subject_id in active_addresses(ctx, space_id)
    elif subject == "product":
        known = get_product(ctx, subject_id).space_id == space_id
    else:
        instance = ctx.session.get(ItemInstance, subject_id)
        known = instance is not None and instance.space_id == space_id
    if not known:
        raise NotFound("LABEL_SUBJECT_NOT_FOUND", "Объект для метки не найден")
    return ctx.services.labels.draw(own_label(subject, subject_id))
