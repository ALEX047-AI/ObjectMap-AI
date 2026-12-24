"""A1 Spatial Address Resolver, производные отношения и построение стеллажей."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from . import geometry as geo
from .usg import Entity, Kind, Rel, SpatialGraph


@dataclass(frozen=True)
class Candidate:
    cell_id: str
    address: str
    distance: float
    reasons: tuple[str, ...]

    def as_dict(self) -> dict[str, Any]:
        return {"cell_id": self.cell_id, "address": self.address, "distance_m": round(self.distance, 3), "reasons": list(self.reasons)}


@dataclass(frozen=True)
class Resolution:
    status: str  # suggested | ambiguous | unknown
    candidates: tuple[Candidate, ...]
    warnings: tuple[str, ...] = ()

    def as_dict(self) -> dict[str, Any]:
        return {"status": self.status, "candidates": [c.as_dict() for c in self.candidates], "warnings": list(self.warnings)}


def resolve_address(graph: SpatialGraph, x: float, y: float, z: float | None = None, uncertainty: float = 0.0) -> Resolution:
    """Найти ячейки, которым может принадлежать точка.

    Никогда не подтверждает размещение: единственный кандидат — предложение, несколько —
    неоднозначность, ноль — «неизвестно». Без высоты уровни стеллажа не различаются.
    """
    if not graph.frame.metric:
        return Resolution("unknown", (), ("SCALE_UNKNOWN",))
    warnings: set[str] = set()
    found: list[Candidate] = []
    for cell in graph.of_kind(Kind.CELL):
        address = graph.addresses.get(cell.id)
        outline = graph.footprint(cell)
        if address is None or outline is None:
            warnings.add("CELLS_WITHOUT_DIMENSIONS")
            continue
        inside = geo.point_in_polygon((x, y), outline)
        gap = 0.0 if inside else geo.boundary_distance((x, y), outline)
        if gap > uncertainty + geo.EPS:
            continue
        reasons = ["INSIDE_FOOTPRINT" if inside else "WITHIN_UNCERTAINTY"]
        span = graph.height_span(cell)
        if z is None:
            reasons.append("HEIGHT_NOT_PROVIDED")
        elif span is None:
            reasons.append("LEVEL_HEIGHT_UNKNOWN")
        elif not span[0] - uncertainty - geo.EPS <= z < span[1] + uncertainty:
            continue
        else:
            reasons.append("HEIGHT_MATCHES")
        centre = (sum(p[0] for p in outline) / 4, sum(p[1] for p in outline) / 4)
        found.append(Candidate(cell.id, str(address), geo.distance((x, y), centre), tuple(reasons)))
    found.sort(key=lambda c: (c.distance, c.address, c.cell_id))
    status = "unknown" if not found else "suggested" if len(found) == 1 else "ambiguous"
    return Resolution(status, tuple(found), tuple(sorted(warnings)))


def derived_relations(graph: SpatialGraph, entity_id: str, near_m: float = 3.0) -> list[dict[str, Any]]:
    """LEFT_OF и BELOW в рамке фронта стеллажа, NEAR — по расстоянию между стеллажами на плане."""
    entity = graph.entities[entity_id]
    result: list[dict[str, Any]] = []

    def add(kind: Rel, source: Entity, target: Entity, frame: str, **extra: Any) -> None:
        result.append({"type": str(kind), "source_id": source.id, "target_id": target.id, "frame": frame, **extra})

    if entity.kind == Kind.CELL:
        rack = graph.ancestor(entity.id, Kind.RACK)
        span, height = graph.shelf_span(entity), graph.height_span(entity)
        if rack is None or span is None or height is None:
            return result
        for other in graph.descendants(rack.id):
            if other.kind != Kind.CELL or other.id == entity.id:
                continue
            o_span, o_height = graph.shelf_span(other), graph.height_span(other)
            if o_span is None or o_height is None:
                continue
            same_level = abs(o_height[0] - height[0]) < 0.01
            same_column = min(span[1], o_span[1]) - max(span[0], o_span[0]) > 0.01
            if same_level and abs(o_span[0] - span[1]) < 0.05:
                add(Rel.LEFT_OF, entity, other, "rack_front")
            elif same_level and abs(span[0] - o_span[1]) < 0.05:
                add(Rel.LEFT_OF, other, entity, "rack_front")
            elif same_column and abs(o_height[0] - height[1]) < 0.05:
                add(Rel.BELOW, entity, other, "rack_front")
            elif same_column and abs(height[0] - o_height[1]) < 0.05:
                add(Rel.BELOW, other, entity, "rack_front")
    elif entity.kind == Kind.RACK and graph.frame.metric:
        outline = graph.footprint(entity)
        for other in graph.of_kind(Kind.RACK):
            shape = graph.footprint(other)
            if other.id == entity.id or shape is None or outline is None:
                continue
            gap = min(geo.segment_distance(*a, *b) for a in geo.edges_of(outline) for b in geo.edges_of(shape))
            if gap <= near_m:
                add(Rel.NEAR, entity, other, "floor", distance_m=round(gap, 2), tolerance_m=near_m)
    return sorted(result, key=lambda r: (r["type"], r["source_id"], r["target_id"]))


def rack_template(
    new_id: Callable[[], str],
    *,
    code: str,
    x: float,
    y: float,
    width: float,
    depth: float,
    height: float | None,
    rotation: float = 0,
    sections: int = 1,
    levels: int = 1,
    cells: int = 1,
    parent_id: str | None = None,
    name: str = "",
) -> list[Entity]:
    """Равномерно разбитый стеллаж. Нумерация ячеек слева направо при взгляде на фронт, уровней — снизу вверх."""
    rack = Entity(
        new_id(),
        Kind.RACK,
        code,
        name,
        parent_id,
        {"type": "box", "x": x, "y": y, "width": width, "depth": depth, "rotation": rotation},
        {"height_m": height},
    )
    result = [rack]
    section_width = width / sections
    for s in range(sections):
        section = Entity(
            new_id(),
            Kind.SECTION,
            f"S{s + 1}",
            "",
            rack.id,
            None,
            {"offset_m": round(s * section_width, 6), "width_m": round(section_width, 6)},
        )
        result.append(section)
        for lv in range(levels):
            span = (
                {"z_m": None, "height_m": None}
                if height is None
                else {"z_m": round(lv * height / levels, 6), "height_m": round(height / levels, 6)}
            )
            level = Entity(new_id(), Kind.LEVEL, f"L{lv + 1}", "", section.id, None, span)
            result.append(level)
            result.extend(
                Entity(
                    new_id(),
                    Kind.CELL,
                    f"C{c + 1}",
                    "",
                    level.id,
                    None,
                    {"offset_m": round(c * section_width / cells, 6), "width_m": round(section_width / cells, 6)},
                )
                for c in range(cells)
            )
    return result
