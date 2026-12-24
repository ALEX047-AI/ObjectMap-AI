"""ObjectMemory и ChronoSpace: чистые правила сопоставления, воспроизведения и сравнения состояний."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from datetime import datetime
from math import exp
from typing import Any

ASSOCIATION_WEIGHTS = {"geo": 0.6, "time": 0.4}
GEO_SIGMA_M = 3.0
TIME_TAU_S = 7 * 24 * 3600.0
MIN_SCORE = 0.35
MIN_GAP = 0.15


def normalize_text(value: str) -> str:
    return " ".join(value.casefold().replace("ё", "е").split())


def associate(candidates: Iterable[Mapping[str, Any]], *, external_id: str | None) -> dict[str, Any]:
    """A2: ранжировать экземпляры для наблюдения. Рейтинг — не вероятность.

    candidate: instance_id, external_id, distance_m | None, age_s | None. Подтверждённый уникальный
    идентификатор решает вопрос сразу, общий SKU — никогда. Неизвестные признаки исключаются
    с пересчётом весов; одинаковые по силе кандидаты остаются неоднозначностью.
    """
    pool = list(candidates)
    if external_id:
        exact = [c for c in pool if c["external_id"] == external_id]
        if exact:
            return {
                "status": "suggested",
                "method": "external_id",
                "candidates": [{"instance_id": exact[0]["instance_id"], "score": None, "reasons": ["EXTERNAL_ID_MATCH"]}],
            }
        # Метка прочитана, но не принадлежит ни одному экземпляру: маркированные экземпляры исключены.
        pool = [c for c in pool if not c["external_id"]]
    ranked = []
    for c in pool:
        features: dict[str, float] = {}
        if c.get("distance_m") is not None:
            features["geo"] = exp(-(c["distance_m"] ** 2) / (2 * GEO_SIGMA_M**2))
        if c.get("age_s") is not None:
            features["time"] = exp(-max(0.0, c["age_s"]) / TIME_TAU_S)
        if "geo" not in features:
            score = None
        else:
            total = sum(ASSOCIATION_WEIGHTS[k] for k in features)
            score = round(sum(ASSOCIATION_WEIGHTS[k] * v for k, v in features.items()) / total, 4)
        ranked.append({"instance_id": c["instance_id"], "score": score, "reasons": sorted(features)})
    ranked.sort(key=lambda r: (-(r["score"] or 0), r["instance_id"]))
    if not ranked:
        return {"status": "unknown", "method": "none", "candidates": []}
    top = ranked[0]["score"] or 0
    second = (ranked[1]["score"] or 0) if len(ranked) > 1 else 0
    clear = top >= MIN_SCORE and top - second >= MIN_GAP
    return {"status": "suggested" if clear else "ambiguous", "method": "weighted_score", "candidates": ranked[:10]}


def replay(events: Iterable[Mapping[str, Any]]) -> dict[str, dict[str, Any]]:
    """Восстановить открытые размещения только из неизменяемых событий, в порядке seq."""
    state: dict[str, dict[str, Any]] = {}
    for event in sorted(events, key=lambda e: e["seq"]):
        for placement in event["before"]:
            state.pop(placement["id"], None)
        for placement in event["after"]:
            state[placement["id"]] = dict(placement)
    return state


def compare_states(before: Mapping[str, Mapping[str, Any]], after: Mapping[str, Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Сравнить подтверждённые состояния по стабильным ключам: экземпляр либо пара (товар, ячейка)."""

    def keyed(state: Mapping[str, Mapping[str, Any]]) -> dict[tuple[str, ...], Mapping[str, Any]]:
        return {("i", p["instance_id"]) if p["instance_id"] else ("a", p["product_id"], p["cell_id"]): p for p in state.values()}

    old, new = keyed(before), keyed(after)
    result = []
    for key in sorted(old.keys() | new.keys()):
        a, b = old.get(key), new.get(key)
        if a is None:
            status = "added"
        elif b is None:
            status = "removed"
        elif a["cell_id"] != b["cell_id"]:
            status = "moved"
        elif a["quantity"] != b["quantity"]:
            status = "quantity_changed"
        else:
            status = "unchanged"
        result.append({"status": status, "before": a, "after": b})
    return result


def age_seconds(now: datetime, then: datetime) -> float:
    return (now - then).total_seconds()
