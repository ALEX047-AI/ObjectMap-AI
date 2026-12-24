"""Неизменяемый журнал событий пространства и идемпотентность команд."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from datetime import datetime
from typing import Any

from sqlalchemy import select, update

from ..domain.errors import Conflict
from ..infrastructure.db import ChangeEvent, IdempotencyRecord, Space
from .context import Ctx


def lock_space(ctx: Ctx, space_id: str) -> None:
    """Сериализовать изменения состояния внутри пространства (в PostgreSQL — блокировкой строки)."""
    ctx.session.execute(select(Space.id).where(Space.id == space_id).with_for_update())


def next_moment(ctx: Ctx, space_id: str) -> datetime:
    """Текущее время, не меньшее времени последнего события: перевод часов не ломает интервалы."""
    last = ctx.session.scalar(
        select(ChangeEvent.recorded_at).where(ChangeEvent.space_id == space_id).order_by(ChangeEvent.seq.desc()).limit(1)
    )
    now = ctx.clock()
    return max(now, last) if last else now


def append_event(
    ctx: Ctx,
    space_id: str,
    kind: str,
    *,
    product_id: str | None = None,
    instance_id: str | None = None,
    before: list[dict[str, Any]] | None = None,
    after: list[dict[str, Any]] | None = None,
    evidence_id: str | None = None,
    reason: str = "",
    occurred_at: datetime | None = None,
    recorded_at: datetime | None = None,
) -> ChangeEvent:
    now = recorded_at or next_moment(ctx, space_id)
    seq = ctx.session.scalar(
        update(Space)
        .where(Space.id == space_id)
        .values(event_seq=Space.event_seq + 1)
        .returning(Space.event_seq)
        .execution_options(synchronize_session=False)
    )
    assert seq is not None
    event = ChangeEvent(
        space_id=space_id,
        seq=seq,
        kind=kind,
        product_id=product_id,
        instance_id=instance_id,
        before=before or [],
        after=after or [],
        evidence_id=evidence_id,
        reason=reason,
        actor=ctx.actor.name,
        occurred_at=occurred_at or now,
        recorded_at=now,
    )
    ctx.session.add(event)
    ctx.session.flush()
    return event


def idempotent(ctx: Ctx, space_id: str, key: str, request: dict[str, Any], run: Callable[[], dict[str, Any]]) -> dict[str, Any]:
    """Повтор команды с тем же ключом возвращает первый результат и ничего не меняет."""
    lock_space(ctx, space_id)
    digest = hashlib.sha256(json.dumps(request, sort_keys=True, default=str).encode()).hexdigest()
    stored = ctx.session.get(IdempotencyRecord, (space_id, key))
    if stored is not None:
        if stored.request_hash != digest:
            raise Conflict("IDEMPOTENCY_MISMATCH", "Этот ключ уже использован для другого запроса")
        return {**stored.response, "replayed": True}
    response = run()
    ctx.session.add(IdempotencyRecord(space_id=space_id, key=key, request_hash=digest, response=response, created_at=ctx.clock()))
    return {**response, "replayed": False}
