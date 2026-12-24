"""ObjectMemory и ChronoSpace: наблюдения, подтверждённые размещения, история и снимки."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import func, select

from ..domain import geometry as geo
from ..domain.addressing import resolve_address
from ..domain.errors import Conflict, Invalid, NotFound
from ..domain.memory import age_seconds, associate, compare_states, replay
from ..infrastructure.db import ChangeEvent, Floor, ItemInstance, MapVersion, MediaAsset, Observation, PassageBlock, Placement, ProductType
from .catalog import claim_product, get_product, instance_view
from .context import Ctx
from .journal import append_event, idempotent, lock_space, next_moment
from .labels import read_from_media
from .maps import active_addresses, active_graphs, active_version, load_graph, locate_cell
from .recognition import seen_on_media

POSITIONS = ("left", "center", "right")
CLOCK_SKEW = timedelta(minutes=5)


@dataclass(frozen=True)
class Slot:
    """Желаемое подтверждённое размещение."""

    cell_id: str
    quantity: int
    instance_id: str | None = None
    position: str | None = None


# ---------- изменение размещений ----------


def _fact(p: Placement, address: Any) -> dict[str, Any]:
    """Запись для журнала: адрес фиксируется текстом, чтобы история читалась после перестройки карты."""
    return {
        "id": p.id,
        "product_id": p.product_id,
        "instance_id": p.instance_id,
        "cell_id": p.cell_id,
        "address": str(address) if address else None,
        "quantity": p.quantity,
        "position": p.position,
    }


def _rewrite(
    ctx: Ctx,
    product: ProductType,
    kind: str,
    close: Sequence[Placement],
    opened: Sequence[Slot],
    *,
    source: str,
    reason: str,
    evidence: Observation | None = None,
    occurred_at: datetime | None = None,
) -> ChangeEvent:
    """Единственное место, где меняется подтверждённое состояние: закрыть, открыть и записать событие атомарно."""
    now = next_moment(ctx, product.space_id)
    addresses = active_addresses(ctx, product.space_id)
    before = [_fact(p, addresses.get(p.cell_id)) for p in close]
    for placement in close:
        placement.valid_to = now
    ctx.session.flush()
    created = []
    for slot in opened:
        version, _, _ = locate_cell(ctx, product.space_id, slot.cell_id)
        created.append(
            Placement(
                space_id=product.space_id,
                product_id=product.id,
                instance_id=slot.instance_id,
                cell_id=slot.cell_id,
                map_version_id=version.id,
                quantity=slot.quantity,
                position=slot.position,
                source=source,
                evidence_id=evidence.id if evidence else None,
                valid_from=now,
                last_verified_at=now,
            )
        )
    ctx.session.add_all(created)
    ctx.session.flush()
    return append_event(
        ctx,
        product.space_id,
        kind,
        product_id=product.id,
        instance_id=next((s.instance_id for s in opened if s.instance_id), None)
        or next((p.instance_id for p in close if p.instance_id), None),
        before=before,
        after=[_fact(p, addresses.get(p.cell_id)) for p in created],
        evidence_id=evidence.id if evidence else None,
        reason=reason,
        occurred_at=occurred_at,
        recorded_at=now,
    )


def _open(ctx: Ctx, product_id: str) -> list[Placement]:
    return list(
        ctx.session.scalars(
            select(Placement).where(Placement.product_id == product_id, Placement.valid_to.is_(None)).order_by(Placement.id)
        )
    )


def _check_quantity(quantity: int) -> None:
    if not 1 <= quantity <= 1_000_000:
        raise Invalid("INVALID_QUANTITY", "Количество должно быть от 1 до 1 000 000")


def _check_position(position: str | None) -> None:
    if position is not None and position not in POSITIONS:
        raise Invalid("INVALID_POSITION", "Положение: left, center, right или не указано")


def _instance(ctx: Ctx, product: ProductType, instance_id: str | None) -> ItemInstance | None:
    if instance_id is None:
        return None
    instance = ctx.session.get(ItemInstance, instance_id)
    if instance is None or instance.product_id != product.id:
        raise NotFound("INSTANCE_NOT_FOUND", "Экземпляр этого предмета не найден")
    return instance


def _add(
    ctx: Ctx, product: ProductType, cell_id: str, quantity: int, instance_id: str | None, position: str | None, **event: Any
) -> ChangeEvent:
    _check_quantity(quantity)
    _check_position(position)
    current = _open(ctx, product.id)
    if _instance(ctx, product, instance_id) is not None:
        if quantity != 1:
            raise Invalid("INVALID_QUANTITY", "Экземпляр всегда один")
        if any(p.instance_id == instance_id for p in current):
            raise Conflict("INSTANCE_ALREADY_PLACED", "Экземпляр уже размещён. Используйте перемещение")
        return _rewrite(ctx, product, "placed", [], [Slot(cell_id, 1, instance_id, position)], **event)
    same = [p for p in current if p.instance_id is None and p.cell_id == cell_id]
    total = quantity + sum(p.quantity for p in same)
    return _rewrite(ctx, product, "placed", same, [Slot(cell_id, total, None, position or (same[0].position if same else None))], **event)


def _move(
    ctx: Ctx, product: ProductType, origin: Placement, cell_id: str, quantity: int, position: str | None, **event: Any
) -> ChangeEvent:
    _check_quantity(quantity)
    _check_position(position)
    if origin.cell_id == cell_id:
        raise Invalid("SAME_CELL", "Предмет уже числится в этой ячейке")
    if quantity > origin.quantity:
        raise Invalid("INVALID_QUANTITY", f"В исходной ячейке подтверждено только {origin.quantity}")
    close, opened = [origin], []
    if origin.instance_id is None:
        merged = [p for p in _open(ctx, product.id) if p.instance_id is None and p.cell_id == cell_id]
        close += merged
        if origin.quantity > quantity:
            opened.append(Slot(origin.cell_id, origin.quantity - quantity, None, origin.position))
        quantity += sum(p.quantity for p in merged)
    opened.append(Slot(cell_id, quantity, origin.instance_id, position))
    return _rewrite(ctx, product, "moved", close, opened, **event)


def _placement(ctx: Ctx, placement_id: str, role: str) -> tuple[Placement, ProductType]:
    placement = ctx.session.get(Placement, placement_id)
    if placement is None or ctx.actor.role_in(placement.space_id) is None:
        raise NotFound("PLACEMENT_NOT_FOUND", "Размещение не найдено")
    product = get_product(ctx, placement.product_id, role)
    return placement, product


def _begin(ctx: Ctx, product: ProductType, expected_revision: int) -> None:
    lock_space(ctx, product.space_id)
    claim_product(ctx, product, expected_revision)


def add_placement(
    ctx: Ctx,
    product_id: str,
    expected_revision: int,
    cell_id: str,
    quantity: int,
    instance_id: str | None = None,
    position: str | None = None,
    reason: str = "",
    source: str = "manual",
) -> ChangeEvent:
    product = get_product(ctx, product_id, "operator")
    _begin(ctx, product, expected_revision)
    return _add(ctx, product, cell_id, quantity, instance_id, position, source=source, reason=reason)


def change_placement(
    ctx: Ctx,
    placement_id: str,
    expected_revision: int,
    *,
    cell_id: str | None = None,
    quantity: int | None = None,
    position: str | None = None,
    reason: str = "",
) -> ChangeEvent:
    """Переместить (указана другая ячейка) либо исправить количество или положение на месте."""
    placement, product = _placement(ctx, placement_id, "operator")
    _begin(ctx, product, expected_revision)
    _require_open(ctx, placement)
    if cell_id is not None and cell_id != placement.cell_id:
        return _move(ctx, product, placement, cell_id, quantity or placement.quantity, position, source="manual", reason=reason)
    amount = quantity or placement.quantity
    _check_quantity(amount)
    _check_position(position)
    if placement.instance_id and amount != 1:
        raise Invalid("INVALID_QUANTITY", "Экземпляр всегда один")
    slot = Slot(placement.cell_id, amount, placement.instance_id, position or placement.position)
    return _rewrite(ctx, product, "adjusted", [placement], [slot], source="manual", reason=reason)


def remove_placement(ctx: Ctx, placement_id: str, expected_revision: int, reason: str) -> ChangeEvent:
    placement, product = _placement(ctx, placement_id, "operator")
    _begin(ctx, product, expected_revision)
    _require_open(ctx, placement)
    return _rewrite(ctx, product, "removed", [placement], [], source="manual", reason=reason)


def _require_open(ctx: Ctx, placement: Placement) -> None:
    ctx.session.refresh(placement)
    if placement.valid_to is not None:
        raise Conflict("PLACEMENT_CLOSED", "Размещение уже закрыто более поздним событием")


# ---------- наблюдения ----------


def record_observation(ctx: Ctx, space_id: str, data: dict[str, Any]) -> Observation:
    ctx.space(space_id, "operator")
    media_id = data.get("media_id")
    media = ctx.session.get(MediaAsset, media_id) if media_id else None
    if media_id and (media is None or media.space_id != space_id):
        raise NotFound("MEDIA_NOT_FOUND", "Изображение не найдено")
    external_id = (data.get("external_id") or "").strip() or None
    decoded = read_from_media(ctx, media, data["label_text"]) if media and data.get("label_text") else None
    if decoded:
        external_id = _labelled(data, decoded, external_id)
    tagged = (
        ctx.session.scalar(select(ItemInstance).where(ItemInstance.space_id == space_id, ItemInstance.external_id == external_id))
        if external_id
        else None
    )
    product_id = data.get("product_id") or (tagged.product_id if tagged else None)
    if product_id is None:
        raise Invalid("OBSERVATION_SUBJECT_REQUIRED", "Метка не зарегистрирована: выберите предмет из каталога")
    product = get_product(ctx, product_id)
    if product.space_id != space_id:
        raise NotFound("PRODUCT_NOT_FOUND", "Предмет не найден")
    if tagged and tagged.product_id != product.id:
        raise Conflict("IDENTITY_CONFLICT", "Метка принадлежит экземпляру другого предмета", {"product_id": tagged.product_id})
    look = seen_on_media(ctx, media, product.id) if media and data.get("by_look") and not decoded else None
    now = ctx.clock()
    observed_at = data.get("observed_at") or now
    if observed_at > now + CLOCK_SKEW:
        raise Invalid("OBSERVED_IN_FUTURE", "Время наблюдения находится в будущем")
    kind = data.get("kind", "seen")
    cell_id, point, resolution, version = data.get("cell_id"), data.get("point"), None, None
    if cell_id:
        version, _, _ = locate_cell(ctx, space_id, cell_id)
    elif kind == "not_seen":
        raise Invalid("CELL_REQUIRED", "Укажите ячейку, в которой предмет не найден")
    elif point:
        version, resolution = _resolve_point(ctx, space_id, point)
        if resolution["status"] == "suggested":
            cell_id = resolution["candidates"][0]["cell_id"]
    observation = Observation(
        space_id=space_id,
        product_id=product.id,
        instance_id=tagged.id if tagged else (decoded or {}).get("match", {}).get("instance", {}).get("id"),
        kind=kind,
        cell_id=cell_id,
        point=point,
        map_version_id=version.id if version else None,
        source="label" if decoded else "photo" if look else data.get("source") or "manual",
        algorithm=decoded["decoder"] if decoded else look["matcher"] if look else None,
        decoded=_provenance(decoded, cell_id) if decoded else look,
        external_id=external_id,
        note=data.get("note") or "",
        media_id=media_id,
        address_resolution=resolution,
        association=_association(ctx, product, external_id, cell_id, observed_at),
        observed_at=observed_at,
        recorded_at=now,
        actor=ctx.actor.name,
        status="pending",
    )
    ctx.session.add(observation)
    ctx.session.flush()
    return observation


def _labelled(data: dict[str, Any], decoded: dict[str, Any], external_id: str | None) -> str | None:
    """Сверить выбор человека с меткой на снимке и дополнить его: предмет и метка экземпляра."""
    match = decoded["match"]
    if match["kind"] in ("product", "instance"):
        chosen = data.get("product_id") or match["product"]["id"]
        if chosen != match["product"]["id"]:
            raise Conflict("IDENTITY_CONFLICT", "Метка на снимке принадлежит другому предмету", {"product_id": match["product"]["id"]})
        data["product_id"] = chosen
    if match["kind"] == "instance":
        tag: str | None = match["instance"]["external_id"]
        if external_id and external_id != tag:
            raise Conflict("IDENTITY_CONFLICT", "Введённая метка экземпляра не совпадает с меткой на снимке")
        return tag
    return external_id


def _provenance(decoded: dict[str, Any], cell_id: str | None) -> dict[str, Any]:
    """Происхождение для записи: что прочитано, чем и откуда взято место.

    Идентификаторов здесь нет намеренно: предмет, экземпляр и ячейка хранятся в полях наблюдения.
    """
    if cell_id is None:
        place = "unknown"
    elif cell_id in decoded["cells"]:
        place = "cell_label"
    else:
        place = "manual_against_label" if decoded["cells"] else "manual"
    return {**decoded, "match": decoded["match"]["kind"], "cells": sorted(decoded["cells"].values()), "place": place}


def _resolve_point(ctx: Ctx, space_id: str, point: dict[str, Any]) -> tuple[MapVersion, dict[str, Any]]:
    floor = ctx.session.get(Floor, point["floor_id"])
    version = active_version(ctx, floor.id) if floor and floor.space_id == space_id else None
    if version is None:
        raise NotFound("MAP_NOT_FOUND", "У этажа нет действующей карты")
    result = resolve_address(load_graph(ctx, version), point["x"], point["y"], point.get("z"), point.get("uncertainty_m") or 0)
    return version, result.as_dict()


def _association(
    ctx: Ctx, product: ProductType, external_id: str | None, cell_id: str | None, observed_at: datetime
) -> dict[str, Any] | None:
    instances = list(ctx.session.scalars(select(ItemInstance).where(ItemInstance.product_id == product.id)))
    if not instances:
        return None
    placed = {p.instance_id: p for p in _open(ctx, product.id) if p.instance_id}
    centres: dict[str, geo.XY] = {}
    for _, graph in active_graphs(ctx, product.space_id):
        for wanted in {cell_id, *(p.cell_id for p in placed.values())} & graph.addresses.keys():
            outline = graph.footprint(graph.entities[wanted]) if wanted else None
            if outline and wanted and graph.frame.metric:
                centres[wanted] = (sum(p[0] for p in outline) / 4, sum(p[1] for p in outline) / 4)
    candidates = []
    for instance in instances:
        placement = placed.get(instance.id)
        here, there = centres.get(cell_id or ""), centres.get(placement.cell_id) if placement else None
        candidates.append(
            {
                "instance_id": instance.id,
                "external_id": instance.external_id,
                "distance_m": geo.distance(here, there) if here and there else None,
                "age_s": age_seconds(observed_at, placement.last_verified_at) if placement else None,
            }
        )
    return associate(candidates, external_id=external_id)


def get_observation(ctx: Ctx, observation_id: str, role: str = "viewer") -> Observation:
    observation = ctx.session.get(Observation, observation_id)
    if observation is None or ctx.actor.role_in(observation.space_id) is None:
        raise NotFound("OBSERVATION_NOT_FOUND", "Наблюдение не найдено")
    ctx.space(observation.space_id, role)
    return observation


def observation_views(ctx: Ctx, space_id: str, items: Sequence[Observation]) -> list[dict[str, Any]]:
    addresses = active_addresses(ctx, space_id)
    products = {p.id: p for p in ctx.session.scalars(select(ProductType).where(ProductType.id.in_({o.product_id for o in items})))}
    instances = {i.id: i for i in ctx.session.scalars(select(ItemInstance).where(ItemInstance.product_id.in_(products)))}
    result = []
    for o in items:
        product, address = products[o.product_id], addresses.get(o.cell_id or "")
        result.append(
            {
                "id": o.id,
                "product": {"id": product.id, "sku": product.sku, "name": product.name, "revision": product.revision},
                "instance": instance_view(instances[o.instance_id]) if o.instance_id else None,
                "kind": o.kind,
                "cell_id": o.cell_id,
                "address": address.as_dict() if address else None,
                "point": o.point,
                "map_version_id": o.map_version_id,
                "source": o.source,
                "external_id": o.external_id,
                "note": o.note,
                "media_id": o.media_id,
                "raw_score": o.raw_score,
                "algorithm": o.algorithm,
                "decoded": o.decoded,
                "address_resolution": o.address_resolution,
                "association": o.association,
                "observed_at": o.observed_at,
                "recorded_at": o.recorded_at,
                "actor": o.actor,
                "status": o.status,
                "reviewed_by": o.reviewed_by,
                "reviewed_at": o.reviewed_at,
                "review_reason": o.review_reason,
            }
        )
    return result


def list_observations(
    ctx: Ctx,
    space_id: str,
    *,
    status: str | None = None,
    product_id: str | None = None,
    since: datetime | None = None,
    until: datetime | None = None,
    limit: int = 50,
    offset: int = 0,
) -> dict[str, Any]:
    ctx.space(space_id)
    query = select(Observation).where(Observation.space_id == space_id)
    if status:
        query = query.where(Observation.status == status)
    if product_id:
        query = query.where(Observation.product_id == product_id)
    if since:
        query = query.where(Observation.observed_at >= since)
    if until:
        query = query.where(Observation.observed_at <= until)
    total = ctx.session.scalar(select(func.count()).select_from(query.subquery())) or 0
    items = list(ctx.session.scalars(query.order_by(Observation.recorded_at.desc(), Observation.id).limit(limit).offset(offset)))
    more = offset + len(items) < total
    return {"items": observation_views(ctx, space_id, items), "total": total, "next_offset": offset + len(items) if more else None}


def confirm_observation(ctx: Ctx, observation_id: str, command: dict[str, Any]) -> dict[str, Any]:
    """Решение оператора превращает свидетельство в факт. Действие всегда выбирается явно."""
    observation = get_observation(ctx, observation_id, "operator")
    request = {"observation_id": observation_id, **command}
    return idempotent(ctx, observation.space_id, command["idempotency_key"], request, lambda: _confirm(ctx, observation, command))


def _confirm(ctx: Ctx, observation: Observation, command: dict[str, Any]) -> dict[str, Any]:
    _require_pending(ctx, observation)
    product = get_product(ctx, observation.product_id, "operator")
    claim_product(ctx, product, command["expected_revision"])
    action = command["action"]
    instance_id = command.get("instance_id") or observation.instance_id
    if observation.instance_id and instance_id != observation.instance_id:
        raise Conflict("IDENTITY_CONFLICT", "Метка наблюдения однозначно указывает на другой экземпляр")
    _instance(ctx, product, instance_id)
    cell_id = command.get("cell_id") or observation.cell_id
    reason = command.get("reason") or ""
    common: dict[str, Any] = {
        "source": "observation",
        "reason": reason,
        "evidence": observation,
        "occurred_at": observation.observed_at,
    }
    if (observation.kind == "not_seen") != (action == "remove"):
        raise Invalid("ACTION_MISMATCH", "Для отметки «не найден» доступно только списание, для остальных — подтверждение или перенос")
    if action != "remove" and cell_id is None:
        raise Invalid("CELL_REQUIRED", "Место не определено: выберите ячейку")
    if action == "add":
        event = _add(ctx, product, str(cell_id), command.get("quantity") or 1, instance_id, command.get("position"), **common)
    else:
        origin = _origin(ctx, product, command.get("from_placement_id"), instance_id, cell_id if action != "move" else None)
        if action == "move":
            event = _move(ctx, product, origin, str(cell_id), command.get("quantity") or origin.quantity, command.get("position"), **common)
        elif action == "verify":
            if origin.cell_id != cell_id:
                raise Invalid("NOT_SAME_CELL", "Предмет числится в другой ячейке. Выберите «перенос» или «добавить место»")
            now = next_moment(ctx, product.space_id)
            origin.last_verified_at = now
            fact = _fact(origin, active_addresses(ctx, product.space_id).get(origin.cell_id))
            event = append_event(
                ctx,
                product.space_id,
                "verified",
                product_id=product.id,
                instance_id=origin.instance_id,
                before=[fact],
                after=[fact],
                evidence_id=observation.id,
                reason=reason,
                occurred_at=observation.observed_at,
                recorded_at=now,
            )
        else:
            event = _rewrite(ctx, product, "removed", [origin], [], **common)
    _review(ctx, observation, "confirmed", reason)
    observation.instance_id = instance_id
    ctx.session.flush()
    return {
        "event": {"id": event.id, "seq": event.seq, "kind": event.kind, "before": event.before, "after": event.after},
        "product_revision": product.revision,
    }


def _origin(ctx: Ctx, product: ProductType, placement_id: str | None, instance_id: str | None, cell_id: str | None) -> Placement:
    """Какое размещение изменяется. Если вариантов несколько, система не угадывает."""
    options = [p for p in _open(ctx, product.id) if p.instance_id == instance_id]
    if placement_id:
        options = [p for p in options if p.id == placement_id]
    elif cell_id and any(p.cell_id == cell_id for p in options):
        options = [p for p in options if p.cell_id == cell_id]
    if not options:
        raise Conflict("NO_SOURCE_PLACEMENT", "Нет подходящего подтверждённого размещения. Выберите «добавить место»")
    if len(options) > 1:
        raise Conflict(
            "AMBIGUOUS_SOURCE", "Предмет хранится в нескольких ячейках: укажите исходную", {"placement_ids": [p.id for p in options]}
        )
    return options[0]


def _require_pending(ctx: Ctx, observation: Observation) -> None:
    ctx.session.refresh(observation)
    if observation.status != "pending":
        raise Conflict("ALREADY_REVIEWED", "Наблюдение уже рассмотрено", {"status": observation.status})


def _review(ctx: Ctx, observation: Observation, status: str, reason: str) -> None:
    observation.status, observation.reviewed_by, observation.reviewed_at, observation.review_reason = (
        status,
        ctx.actor.name,
        ctx.clock(),
        reason,
    )


def reject_observation(ctx: Ctx, observation_id: str, reason: str) -> Observation:
    observation = get_observation(ctx, observation_id, "operator")
    lock_space(ctx, observation.space_id)
    _require_pending(ctx, observation)
    _review(ctx, observation, "rejected", reason)
    append_event(
        ctx, observation.space_id, "observation_rejected", product_id=observation.product_id, evidence_id=observation.id, reason=reason
    )
    return observation


# ---------- проходы ----------


def block_passage(ctx: Ctx, space_id: str, relation_id: str, reason: str) -> PassageBlock:
    ctx.space(space_id, "operator")
    if not any(relation_id in g.relations and g.relations[relation_id].type == "CONNECTED_TO" for _, g in active_graphs(ctx, space_id)):
        raise NotFound("PASSAGE_NOT_FOUND", "Прохода нет на действующей карте")
    lock_space(ctx, space_id)
    if relation_id in blocked_passages(ctx, space_id):
        raise Conflict("PASSAGE_ALREADY_BLOCKED", "Проход уже закрыт")
    now = next_moment(ctx, space_id)
    block = PassageBlock(
        space_id=space_id, relation_id=relation_id, reason=reason.strip() or "Причина не указана", actor=ctx.actor.name, blocked_at=now
    )
    ctx.session.add(block)
    append_event(ctx, space_id, "passage_blocked", reason=f"{block.reason} [{relation_id}]", recorded_at=now)
    return block


def unblock_passage(ctx: Ctx, space_id: str, relation_id: str) -> None:
    ctx.space(space_id, "operator")
    lock_space(ctx, space_id)
    block = blocked_passages(ctx, space_id).get(relation_id)
    if block is None:
        raise NotFound("PASSAGE_NOT_BLOCKED", "Проход не закрыт")
    block.lifted_at = next_moment(ctx, space_id)
    append_event(ctx, space_id, "passage_opened", reason=f"[{relation_id}]", recorded_at=block.lifted_at)


def blocked_passages(ctx: Ctx, space_id: str) -> dict[str, PassageBlock]:
    query = select(PassageBlock).where(PassageBlock.space_id == space_id, PassageBlock.lifted_at.is_(None))
    return {b.relation_id: b for b in ctx.session.scalars(query)}


# ---------- история и снимки ----------


def event_view(e: ChangeEvent, products: dict[str, ProductType]) -> dict[str, Any]:
    product = products.get(e.product_id or "")
    return {
        "id": e.id,
        "seq": e.seq,
        "kind": e.kind,
        "product": {"id": product.id, "sku": product.sku, "name": product.name} if product else None,
        "instance_id": e.instance_id,
        "before": e.before,
        "after": e.after,
        "evidence_id": e.evidence_id,
        "reason": e.reason,
        "actor": e.actor,
        "occurred_at": e.occurred_at,
        "recorded_at": e.recorded_at,
    }


def list_changes(
    ctx: Ctx,
    space_id: str,
    *,
    product_id: str | None = None,
    before_seq: int | None = None,
    since: datetime | None = None,
    until: datetime | None = None,
    limit: int = 50,
) -> dict[str, Any]:
    ctx.space(space_id)
    query = select(ChangeEvent).where(ChangeEvent.space_id == space_id)
    if product_id:
        query = query.where(ChangeEvent.product_id == product_id)
    if before_seq:
        query = query.where(ChangeEvent.seq < before_seq)
    if since:
        query = query.where(ChangeEvent.recorded_at >= since)
    if until:
        query = query.where(ChangeEvent.recorded_at <= until)
    events = list(ctx.session.scalars(query.order_by(ChangeEvent.seq.desc()).limit(limit + 1)))
    page = events[:limit]
    products = {
        p.id: p for p in ctx.session.scalars(select(ProductType).where(ProductType.id.in_({e.product_id for e in page if e.product_id})))
    }
    return {"items": [event_view(e, products) for e in page], "next_before_seq": page[-1].seq if len(events) > limit else None}


def placements_at(ctx: Ctx, space_id: str, as_of: datetime) -> tuple[dict[str, dict[str, Any]], int]:
    """Состояние на момент — воспроизведение событий, записанных не позже него."""
    events = ctx.session.scalars(
        select(ChangeEvent).where(ChangeEvent.space_id == space_id, ChangeEvent.recorded_at <= as_of).order_by(ChangeEvent.seq)
    ).all()
    return replay([{"seq": e.seq, "before": e.before, "after": e.after} for e in events]), events[-1].seq if events else 0


def _named(ctx: Ctx, space_id: str) -> dict[str, dict[str, str]]:
    rows = ctx.session.execute(select(ProductType.id, ProductType.sku, ProductType.name).where(ProductType.space_id == space_id))
    return {i: {"id": i, "sku": sku, "name": name} for i, sku, name in rows}


def snapshot(ctx: Ctx, space_id: str, as_of: datetime) -> dict[str, Any]:
    ctx.space(space_id)
    state, seq = placements_at(ctx, space_id, as_of)
    versions = ctx.session.scalars(
        select(MapVersion).where(
            MapVersion.space_id == space_id,
            MapVersion.published_at <= as_of,
            (MapVersion.archived_at.is_(None)) | (MapVersion.archived_at > as_of),
        )
    )
    names = _named(ctx, space_id)
    placements = [{**p, "product": names[p["product_id"]]} for p in state.values()]
    placements.sort(key=lambda p: (p["product"]["sku"], p["address"] or "", p["id"]))
    return {"as_of": as_of, "event_seq": seq, "map_version_ids": sorted(v.id for v in versions), "placements": placements}


def compare(ctx: Ctx, space_id: str, start: datetime, end: datetime) -> dict[str, Any]:
    ctx.space(space_id)
    if start > end:
        raise Invalid("INVALID_PERIOD", "Начало периода позже конца")
    names = _named(ctx, space_id)
    rows = compare_states(placements_at(ctx, space_id, start)[0], placements_at(ctx, space_id, end)[0])
    items = [{**r, "product": names[(r["after"] or r["before"])["product_id"]]} for r in rows if r["status"] != "unchanged"]
    return {"from": start, "to": end, "items": items, "unchanged": len(rows) - len(items)}


def integrity(ctx: Ctx, space_id: str) -> dict[str, Any]:
    """Самопроверка: таблица размещений обязана совпадать с воспроизведением журнала."""
    space = ctx.space(space_id)
    problems: list[str] = []
    seqs = list(ctx.session.scalars(select(ChangeEvent.seq).where(ChangeEvent.space_id == space_id).order_by(ChangeEvent.seq)))
    if seqs != list(range(1, space.event_seq + 1)):
        problems.append("EVENT_SEQUENCE_BROKEN")
    replayed, _ = placements_at(ctx, space_id, next_moment(ctx, space_id))
    stored = {p.id: p for p in ctx.session.scalars(select(Placement).where(Placement.space_id == space_id, Placement.valid_to.is_(None)))}
    keys = ("product_id", "instance_id", "cell_id", "quantity", "position")
    if replayed.keys() != stored.keys() or any(
        replayed[i][k] != getattr(stored[i], k) for i in stored.keys() & replayed.keys() for k in keys
    ):
        problems.append("PLACEMENTS_DIFFER_FROM_JOURNAL")
    addresses = active_addresses(ctx, space_id)
    if any(p.cell_id not in addresses for p in stored.values()):
        problems.append("PLACEMENT_WITHOUT_CELL")
    return {"ok": not problems, "problems": problems, "events": len(seqs), "open_placements": len(stored)}


def usg_projection(ctx: Ctx, space_id: str) -> dict[str, Any]:
    """Полный USG пространства: структура карты, предметы и факты ObjectMemory в едином словаре связей."""
    ctx.space(space_id)
    maps: list[dict[str, Any]] = []
    nodes: list[dict[str, Any]] = []
    relations: list[dict[str, Any]] = []
    for version, graph in active_graphs(ctx, space_id):
        maps.append({"map_version_id": version.id, "floor_id": version.floor_id, "number": version.number, "frame": graph.frame.as_dict()})
        for e in graph.entities.values():
            address = graph.addresses.get(e.id)
            nodes.append(
                {
                    "id": e.id,
                    "kind": str(e.kind),
                    "code": e.code,
                    "floor_id": version.floor_id,
                    **({"address": str(address)} if address else {}),
                }
            )
            relations.append({"from": e.parent_id or version.floor_id, "to": e.id, "type": "CONTAINS", "status": "confirmed"})
        relations += [
            {"from": r.source_id, "to": r.target_id, "type": str(r.type), "status": "confirmed"} for r in graph.relations.values()
        ]
    for product in ctx.session.scalars(select(ProductType).where(ProductType.space_id == space_id)):
        nodes.append({"id": product.id, "kind": "product_type", "code": product.sku})
    for instance in ctx.session.scalars(select(ItemInstance).where(ItemInstance.space_id == space_id)):
        nodes.append({"id": instance.id, "kind": "item_instance", "code": instance.external_id or instance.id})
        relations.append({"from": instance.id, "to": instance.product_id, "type": "INSTANCE_OF", "status": "confirmed"})
    for p in ctx.session.scalars(select(Placement).where(Placement.space_id == space_id, Placement.valid_to.is_(None))):
        relations.append(
            {
                "from": p.instance_id or p.product_id,
                "to": p.cell_id,
                "type": "LOCATED_AT",
                "status": "confirmed",
                "quantity": p.quantity,
                "valid_from": p.valid_from,
                "source": p.source,
            }
        )
    for o in ctx.session.scalars(select(Observation).where(Observation.space_id == space_id, Observation.status == "pending")):
        nodes.append({"id": o.id, "kind": "observation", "code": o.source})
        if o.cell_id:
            relations.append({"from": o.id, "to": o.cell_id, "type": "OBSERVED_AT", "status": "unconfirmed", "observed_at": o.observed_at})
        if o.media_id:
            relations.append({"from": o.id, "to": o.media_id, "type": "DERIVED_FROM", "status": "confirmed"})
    return {
        "schema_version": 1,
        "space_id": space_id,
        "event_seq": ctx.space(space_id).event_seq,
        "maps": maps,
        "nodes": nodes,
        "relations": relations,
    }
