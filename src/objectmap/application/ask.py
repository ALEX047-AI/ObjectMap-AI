"""Ответ на вопрос обычными словами: разбор по правилам и обычные запросы к памяти пространства.

Ничего не придумывает: в ответ попадает только то, что вернул поиск. Если слова пришлось исправлять
или фраза не распознана, об этом сказано в ответе.
"""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from sqlalchemy import select

from ..domain.questions import Question, stem, understand
from ..domain.usg import Address, natural_key
from ..infrastructure.db import Observation, Placement, ProductType
from . import catalog, memory
from .context import Ctx
from .guide import STALE_AFTER
from .maps import active_addresses
from .profiles import PROFILES

SHOWN = 20


def answer(ctx: Ctx, space_id: str, text: str) -> dict[str, Any]:
    space = ctx.space(space_id)
    question = understand(text)
    terms = PROFILES[space.profile]["terms"]
    reply: dict[str, Any] = {
        "intent": question.intent,
        "profile": question.profile,
        "subjects": list(question.subjects),
        "text": "",
        "products": [],
        "cells": [],
        "missing": [],
        "corrected": None,
    }
    handler = {
        "contents": _contents,
        "free": _free,
        "stale": _stale,
        "unplaced": _unplaced,
        "pending": _pending,
        "changes": _changes,
        "collect": _collect,
    }.get(question.intent, _about_item)
    return reply | handler(ctx, space_id, question, terms)


def spoken(address: dict[str, str] | None, terms: dict[str, str]) -> str:
    if address is None:
        return "место уточняется"
    return Address(address["rack"], address["section"], address["level"], address["cell"]).spoken(terms["rack"])


def _search(ctx: Ctx, space_id: str, words: str) -> dict[str, Any]:
    """Слова как сказаны, затем их основы: «к красной краске» находит «Краска красная». Опечатки — в последнюю очередь."""
    tokens = words.split()
    # «Как пройти к дрели»: предлог перед предметом смысла не несёт.
    while len(tokens) > 1 and tokens[0] in ("к", "ко", "до", "за", "про", "на", "в"):
        tokens = tokens[1:]
    said = catalog.search(ctx, space_id, q=" ".join(tokens), limit=SHOWN)
    if said["total"] and not said["corrected"]:
        return said
    stems = catalog.search(ctx, space_id, q=" ".join(stem(t) for t in tokens), limit=SHOWN)
    return stems if stems["total"] and not stems["corrected"] else said


def _about_item(ctx: Ctx, space_id: str, question: Question, terms: dict[str, str]) -> dict[str, Any]:
    if not question.subjects:
        return {"text": "Назовите предмет: например, «где красная краска»."}
    found = _search(ctx, space_id, question.subjects[0])
    items = found["items"]
    if not items:
        return {"text": f"В каталоге нет ничего похожего на «{question.subjects[0]}».", "missing": list(question.subjects)}
    first = items[0]
    if question.intent == "count":
        total = sum(p["total_quantity"] for p in items)
        text = (
            f"{first['name']}: {first['total_quantity']} шт."
            if found["total"] == 1
            else f"Подходит предметов: {found['total']}, всего {total} шт."
        )
        if found["total"] > len(items):
            text = f"Подходит предметов: {found['total']}. Уточните название, чтобы посчитать."
    elif found["total"] > 1:
        text = f"Нашлось несколько: {found['total']}. Выберите нужный."
    elif not first["placements"]:
        text = f"{first['name']}: подтверждённого места нет."
        if first["pending_observations"]:
            text += " Есть наблюдение, которое ждёт проверки."
    else:
        text = f"{first['name']}: {spoken(first['placements'][0]['address'], terms)}."
        if len(first["placements"]) > 1:
            text += f" Ещё мест: {len(first['placements']) - 1}."
    return {"text": text, "products": items, "corrected": found["corrected"]}


def _collect(ctx: Ctx, space_id: str, question: Question, terms: dict[str, str]) -> dict[str, Any]:
    if not question.subjects:
        return {"text": "Перечислите предметы через запятую: «собери краску, кисть и перчатки»."}
    chosen: dict[str, dict[str, Any]] = {}
    missing, unsure = [], []
    for words in question.subjects[:30]:
        found = _search(ctx, space_id, words)
        placed = [p for p in found["items"] if p["placements"]]
        if not placed:
            missing.append(words)
            continue
        chosen.setdefault(placed[0]["id"], placed[0])
        if found["total"] > 1 or found["corrected"]:
            unsure.append(f"«{words}» — {placed[0]['name']}")
    text = f"В списке предметов: {len(chosen)}."
    if unsure:
        text += f" Проверьте выбор: {'; '.join(unsure)}."
    if missing:
        text += f" Не нашлось: {', '.join(missing)}."
    return {"text": text, "products": list(chosen.values()), "missing": missing}


def _contents(ctx: Ctx, space_id: str, question: Question, terms: dict[str, str]) -> dict[str, Any]:
    cells = _cells(ctx, space_id, question)
    if not cells:
        return {"text": "Такого места на карте нет. Назовите номер, например «что на стеллаже 2»."}
    held = ctx.session.scalars(
        select(Placement).where(Placement.space_id == space_id, Placement.valid_to.is_(None), Placement.cell_id.in_(cells))
    )
    products = _products(ctx, space_id, {p.product_id for p in held})
    where = _named(question, terms)
    return {"text": f"{where}: предметов {len(products)}." if products else f"{where}: пусто.", "products": products}


def _free(ctx: Ctx, space_id: str, question: Question, terms: dict[str, str]) -> dict[str, Any]:
    cells = _cells(ctx, space_id, question) if question.rack or question.level else active_addresses(ctx, space_id)
    used = set(ctx.session.scalars(select(Placement.cell_id).where(Placement.space_id == space_id, Placement.valid_to.is_(None))))
    free = sorted(((i, a) for i, a in cells.items() if i not in used), key=lambda c: natural_key(str(c[1])))
    views = [{"cell_id": i, "address": a.as_dict(), "spoken": spoken(a.as_dict(), terms)} for i, a in free[:SHOWN]]
    if not free:
        return {"text": "Свободных мест нет."}
    return {"text": f"Свободных мест: {len(free)}. Ближайшее по номеру: {views[0]['spoken']}.", "cells": views}


def _stale(ctx: Ctx, space_id: str, question: Question, terms: dict[str, str]) -> dict[str, Any]:
    border = ctx.clock() - STALE_AFTER
    query = select(Placement.product_id).where(
        Placement.space_id == space_id, Placement.valid_to.is_(None), Placement.last_verified_at < border
    )
    products = _products(ctx, space_id, set(ctx.session.scalars(query)))
    if not products:
        return {"text": f"Все места проверяли не раньше {STALE_AFTER.days} дней назад."}
    return {"text": f"Дольше {STALE_AFTER.days} дней не проверяли: {len(products)}.", "products": products}


def _unplaced(ctx: Ctx, space_id: str, question: Question, terms: dict[str, str]) -> dict[str, Any]:
    found = catalog.search(ctx, space_id, placed=False, limit=SHOWN)
    text = f"Без подтверждённого места: {found['total']}." if found["total"] else "У каждого предмета есть подтверждённое место."
    return {"text": text, "products": found["items"]}


def _pending(ctx: Ctx, space_id: str, question: Question, terms: dict[str, str]) -> dict[str, Any]:
    waiting = set(
        ctx.session.scalars(select(Observation.product_id).where(Observation.space_id == space_id, Observation.status == "pending"))
    )
    if not waiting:
        return {"text": "Наблюдений на проверку нет."}
    return {"text": f"Ждут проверки предметы: {len(waiting)}.", "products": _products(ctx, space_id, waiting)}


def _changes(ctx: Ctx, space_id: str, question: Question, terms: dict[str, str]) -> dict[str, Any]:
    events = memory.list_changes(ctx, space_id, since=ctx.clock() - timedelta(days=question.days), limit=200)["items"]
    ids = {e["product"]["id"] for e in events if e["product"]}
    period = "сутки" if question.days == 1 else f"{question.days} дн."
    text = f"За последние {period} менялись предметы: {len(ids)}." if ids else f"За последние {period} изменений нет."
    return {"text": text, "products": _products(ctx, space_id, ids)}


def _products(ctx: Ctx, space_id: str, ids: set[str]) -> list[dict[str, Any]]:
    query = select(ProductType).where(ProductType.id.in_(ids)).order_by(ProductType.sku_norm)
    return catalog.product_views(ctx, space_id, list(ctx.session.scalars(query)))


def _cells(ctx: Ctx, space_id: str, question: Question) -> dict[str, Any]:
    """Ячейки названного стеллажа и полки. «2» подходит и к «2», и к «R2»."""

    def same(code: str, said: str | None) -> bool:
        plain = code.casefold()
        return said is None or plain == said or plain.lstrip("abcdefghijklmnopqrstuvwxyz") == said

    addresses = active_addresses(ctx, space_id)
    return {i: a for i, a in addresses.items() if same(a.rack, question.rack) and same(a.level, question.level)}


def _named(question: Question, terms: dict[str, str]) -> str:
    parts = [f"{terms['rack']} {question.rack.upper()}"] if question.rack else []
    return ", ".join([*parts, *([f"полка {question.level}"] if question.level else [])]) or "На карте"
