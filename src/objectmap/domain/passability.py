"""Физическая проходимость: достаточно ли места вокруг линии движения.

Человек или тележка заменяются кругом, который катится по линии прохода. Проход годен, если круг
радиусом «полуширина + запас» нигде не заходит в стену, стеллаж или препятствие. Ровно касание
допустимо. Размеры задаёт владелец площадки для каждого профиля; универсальных значений система
не предлагает.
"""

from __future__ import annotations

import itertools
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from . import geometry as geo
from .errors import Invalid
from .usg import Entity, Kind, Rel, SpatialGraph
from .validation import Issue, crossing_solids

MAX_CLEARANCE_M = 5.0
BASES = ("measured", "assumed")


@dataclass(frozen=True)
class Clearance:
    """Требование профиля. radius — измеренная полуширина, margin — запас сверх неё."""

    radius: float
    margin: float
    basis: str

    @property
    def required(self) -> float:
        return self.radius + self.margin


def checked_profiles(profiles: dict[str, dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """Проверить и привести к хранимому виду. Пустой словарь снимает проверку габаритов."""
    result = {}
    for name, data in sorted(profiles.items()):
        radius, margin, basis = data.get("radius_m"), data.get("margin_m", 0), data.get("basis", "assumed")
        if not geo.is_number(radius) or not geo.is_number(margin) or radius <= 0 or margin < 0 or radius + margin > MAX_CLEARANCE_M:  # type: ignore[operator]
            raise Invalid("INVALID_CLEARANCE", f"Полуширина должна быть больше нуля, вместе с запасом не больше {MAX_CLEARANCE_M:g} м")
        if basis not in BASES:
            raise Invalid("INVALID_CLEARANCE", "Основание размера: measured (измерено) или assumed (принято условно)")
        result[name] = {"title": str(data.get("title") or name).strip(), "radius_m": radius, "margin_m": margin, "basis": basis}
    return result


def clearance_of(graph: SpatialGraph, profile: str) -> Clearance | None:
    """None — габариты профиля неизвестны или у карты нет масштаба: физическая ширина не проверяется."""
    data = graph.frame.passability.get(profile) if graph.frame.metric else None
    return Clearance(float(data["radius_m"]), float(data["margin_m"]), data["basis"]) if data else None


def segment_polygon_distance(a: geo.XY, b: geo.XY, polygon: Sequence[geo.XY]) -> float:
    if geo.point_in_polygon(a, polygon):
        return 0.0
    return min(geo.segment_distance(a, b, c, d) for c, d in geo.edges_of(polygon))


def solid_distance(graph: SpatialGraph, solid: Entity, polyline: Sequence[geo.XY]) -> float | None:
    """Расстояние от линии до поверхности тела; 0 — линия его касается или пересекает; None — размеры неизвестны."""
    if solid.geometry is None:
        return None
    segments = list(itertools.pairwise(polyline))
    if solid.kind == Kind.WALL:
        # Стена — полоса вокруг осевой линии. Торцы и углы скруглены: оценка с запасом для торца.
        axis = [(float(p[0]), float(p[1])) for p in solid.geometry["points"]]
        gap = min(geo.segment_distance(a, b, c, d) for a, b in segments for c, d in itertools.pairwise(axis))
        return max(0.0, gap - solid.geometry.get("thickness", 0) / 2)
    outline = graph.footprint(solid)
    return None if outline is None else min(segment_polygon_distance(a, b, outline) for a, b in segments)


def confirmed_rooms(graph: SpatialGraph) -> list[list[geo.XY]]:
    """Контуры помещений, подтверждённые человеком. Без них область за пределами стен неизвестна."""
    zones = [z for z in graph.of_kind(Kind.ZONE) if z.props.get("contour_confirmed")]
    return [outline for z in zones if (outline := graph.footprint(z))]


def leaves_rooms(rooms: Sequence[Sequence[geo.XY]], polyline: Sequence[geo.XY]) -> bool:
    """Выходит ли линия за объединение подтверждённых контуров. Граница принадлежит помещению."""
    for a, b in itertools.pairwise(polyline):
        dx, dy = b[0] - a[0], b[1] - a[1]
        cuts = [0.0, 1.0]
        for c, d in (edge for room in rooms for edge in geo.edges_of(room)):
            ex, ey = d[0] - c[0], d[1] - c[1]
            denominator = dx * ey - dy * ex
            if abs(denominator) > 1e-12:
                t = ((c[0] - a[0]) * ey - (c[1] - a[1]) * ex) / denominator
                if 0 < t < 1:
                    cuts.append(t)
        cuts.sort()
        for t0, t1 in itertools.pairwise(cuts):
            t = (t0 + t1) / 2
            if not any(geo.point_in_polygon((a[0] + t * dx, a[1] + t * dy), room) for room in rooms):
                return True
    return False


@dataclass(frozen=True)
class Obstruction:
    entity_id: str | None  # None — граница подтверждённого помещения
    label: str
    distance: float


class Surroundings:
    """Тела и контуры одной карты с заранее посчитанными габаритами: проверяются тысячи линий."""

    def __init__(self, graph: SpatialGraph) -> None:
        self.graph = graph
        self.rooms = confirmed_rooms(graph)
        self.solids: list[tuple[Entity, tuple[float, float, float, float]]] = []
        for solid in graph.of_kind(Kind.WALL, Kind.RACK, Kind.OBSTACLE):
            if solid.geometry is None:
                continue
            points = solid.geometry["points"] if solid.kind == Kind.WALL else graph.footprint(solid)
            half = solid.geometry.get("thickness", 0) / 2 if solid.kind == Kind.WALL else 0
            xs, ys = [float(p[0]) for p in points or []], [float(p[1]) for p in points or []]
            self.solids.append((solid, (min(xs) - half, min(ys) - half, max(xs) + half, max(ys) + half)))

    def obstructions(self, polyline: Sequence[geo.XY], clearance: Clearance | None) -> list[Obstruction]:
        """Что мешает пройти по линии. Без габаритов профиля проверяется только пересечение осью."""
        line = list(polyline)
        if clearance is None:
            found = [Obstruction(s.id, s.code, 0.0) for s in crossing_solids(self.graph, line)]
        else:
            found = [
                Obstruction(solid.id, solid.code, gap)
                for solid, gap in self.gaps(line, clearance.required)
                if gap < clearance.required - geo.EPS
            ]
        if self.rooms and leaves_rooms(self.rooms, line):
            found.append(Obstruction(None, "граница помещения", 0.0))
        elif clearance is not None:
            # Линия целиком в одном помещении: его контур — тоже граница. Переход между помещениями
            # пересекает контуры, там ширину проёма определяют стены.
            inside = [r for r in self.rooms if all(geo.point_in_polygon(p, r) for p in line) and not leaves_rooms([r], line)]
            gaps = [min(geo.segment_distance(a, b, c, d) for a, b in itertools.pairwise(line) for c, d in geo.edges_of(r)) for r in inside]
            if gaps and max(gaps) < clearance.required - geo.EPS:
                found.append(Obstruction(None, "граница помещения", max(gaps)))
        return found

    def gaps(self, line: Sequence[geo.XY], limit: float) -> list[tuple[Entity, float]]:
        """Расстояния до тел, которые могут оказаться ближе limit; дальние отсекаются по габаритной рамке."""
        x0, x1 = min(p[0] for p in line) - limit, max(p[0] for p in line) + limit
        y0, y1 = min(p[1] for p in line) - limit, max(p[1] for p in line) + limit
        result = []
        for solid, (left, bottom, right, top) in self.solids:
            if left <= x1 and right >= x0 and bottom <= y1 and top >= y0:
                gap = solid_distance(self.graph, solid, line)
                if gap is not None:
                    result.append((solid, gap))
        return result

    def narrowest(self, polyline: Sequence[geo.XY]) -> float | None:
        """Наименьшее расстояние от линии до измеренных тел; None — измеренных тел нет."""
        gaps = [g for solid, _ in self.solids if (g := solid_distance(self.graph, solid, polyline)) is not None]
        return min(gaps, default=None)


def clearance_issues(graph: SpatialGraph) -> list[Issue]:
    """Предупреждения о проходах, в которые профиль не помещается, и о неизвестных размерах."""
    if not graph.frame.metric or not graph.of_relation(Rel.CONNECTED_TO):
        return []
    if not graph.frame.passability:
        text = "Ширина человека или тележки не задана: маршруты проверяются только по осевой линии"
        return [Issue("CLEARANCE_NOT_SET", "warning", text)]
    issues = []
    around = Surroundings(graph)
    for relation in graph.of_relation(Rel.CONNECTED_TO):
        line = graph.edge_polyline(relation)
        if geo.polyline_length(line) <= geo.EPS or crossing_solids(graph, line):
            continue  # об этом уже сообщает проверка публикации
        ends = f"{graph.entities[relation.source_id].title} — {graph.entities[relation.target_id].title}"
        for name, data in graph.frame.passability.items():
            clearance = clearance_of(graph, name)
            if name in relation.props.get("forbidden_profiles", []) or clearance is None:
                continue
            for item in around.obstructions(line, clearance)[:3]:
                wide = f"до «{item.label}» {item.distance:.2f} м, нужно {clearance.required:.2f} м".replace(".", ",")
                ids = (relation.id, item.entity_id) if item.entity_id else (relation.id,)
                issues.append(Issue("EDGE_TOO_NARROW", "warning", f"Проход {ends} тесен для профиля «{data['title']}»: {wide}", ids))
    return issues
