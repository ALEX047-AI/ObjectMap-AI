"""A4: калибровка плана по двум контрольным точкам."""

from __future__ import annotations

from dataclasses import replace
from typing import Any

from . import geometry as geo
from .errors import Invalid
from .usg import Frame, SpatialGraph

MIN_BASE_PX = 10.0


def metres_per_pixel(p1: geo.XY, p2: geo.XY, length_m: float) -> float:
    base = geo.distance(p1, p2)
    if not all(map(geo.valid_coordinate, (*p1, *p2))) or base < MIN_BASE_PX:
        raise Invalid("CALIBRATION_DEGENERATE", f"Контрольные точки должны отстоять не менее чем на {MIN_BASE_PX:g} пикселей")
    if not geo.valid_coordinate(length_m) or length_m <= 0:
        raise Invalid("CALIBRATION_LENGTH", "Контрольная длина должна быть положительной")
    return length_m / base


def pixel_to_floor(plan: dict[str, Any], point: geo.XY) -> geo.XY:
    """Пиксель плана (ось v вниз) → координаты этажа (ось y вверх)."""
    scale = plan["units_per_px"]
    return (plan["origin"][0] + point[0] * scale, plan["origin"][1] + (plan["height_px"] - point[1]) * scale)


def attach_plan(frame: Frame, media: dict[str, Any], map_is_empty: bool) -> Frame:
    """Подложка пустой карты задаёт пиксельную рамку: метров нет, пока масштаб не измерен."""
    plan = {
        "media_id": media["id"],
        "width_px": media["width"],
        "height_px": media["height"],
        "units_per_px": 1.0,
        "origin": [0.0, 0.0],
        "calibrated": False,
    }
    return Frame("px", False, plan, frame.passability) if map_is_empty else replace(frame, plan=plan)


def calibrate(graph: SpatialGraph, p1: geo.XY, p2: geo.XY, length_m: float) -> SpatialGraph:
    """Перевести карту в метры. Геометрия в пикселях масштабируется вместе с подложкой;
    уже метрическая карта не меняется — калибруется только изображение под ней."""
    plan = graph.frame.plan
    if plan is None:
        raise Invalid("PLAN_REQUIRED", "Сначала загрузите план помещения")
    scale = metres_per_pixel(p1, p2, length_m)
    new_plan = {**plan, "units_per_px": scale, "calibrated": True, "control": {"p1": list(p1), "p2": list(p2), "length_m": length_m}}
    if graph.frame.metric:
        return SpatialGraph(replace(graph.frame, plan=new_plan), graph.entities.values(), graph.relations.values())
    entities = [replace(e, geometry=_scaled(e.geometry, scale)) for e in graph.entities.values()]
    relations = [
        replace(r, props={**r.props, "via": [[p[0] * scale, p[1] * scale] for p in r.props["via"]]}) if r.props.get("via") else r
        for r in graph.relations.values()
    ]
    return SpatialGraph(Frame("m", True, new_plan, graph.frame.passability), entities, relations)


def _scaled(shape: dict[str, Any] | None, scale: float) -> dict[str, Any] | None:
    if shape is None:
        return None
    result = dict(shape)
    for key in ("x", "y", "width", "depth", "thickness"):
        if key in result:
            result[key] = result[key] * scale
    if "points" in result:
        result["points"] = [[p[0] * scale, p[1] * scale] for p in result["points"]]
    return result
