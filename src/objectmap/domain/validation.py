"""Правила целостности USG.

Структурные нарушения запрещают даже сохранение черновика. Ошибки публикации
черновик допускает (работа ещё не закончена), но активной версией он не станет.
"""

from __future__ import annotations

import itertools
from collections import Counter
from dataclasses import dataclass
from typing import Any

from . import geometry as geo
from .usg import (
    ALLOWED_PARENTS,
    DIMENSIONS,
    GEOMETRY_TYPES,
    PASSABLE,
    STORED_RELATIONS,
    Entity,
    Kind,
    Rel,
    Relation,
    SpatialGraph,
    transition_of,
    transition_problem,
)

MAX_POINTS = 500
TOLERANCE_M = 1e-3


@dataclass(frozen=True)
class Issue:
    code: str
    severity: str  # structural | error | warning
    message: str
    entity_ids: tuple[str, ...] = ()

    def as_dict(self) -> dict[str, Any]:
        return {"code": self.code, "severity": self.severity, "message": self.message, "entity_ids": list(self.entity_ids)}


def structural_issues(graph: SpatialGraph) -> list[Issue]:
    issues: list[Issue] = []

    def bad(code: str, message: str, *ids: str) -> None:
        issues.append(Issue(code, "structural", message, ids))

    for entity in graph.entities.values():
        label = f"«{entity.code}»"
        if not entity.code.strip() or "/" in entity.code or len(entity.code) > 60:
            bad("INVALID_CODE", f"Код {label} пуст, длиннее 60 символов или содержит «/»", entity.id)
        if entity.parent_id is not None and entity.parent_id not in graph.entities:
            bad("UNKNOWN_PARENT", f"Родитель сущности {label} отсутствует в карте", entity.id)
        else:
            parent = graph.entities[entity.parent_id].kind if entity.parent_id else None
            if parent not in ALLOWED_PARENTS[entity.kind]:
                bad("INVALID_PARENT_KIND", f"{label}: тип {entity.kind} нельзя вложить в {parent or 'этаж'}", entity.id)
        problem = _geometry_problem(entity) or _dimension_problem(entity)
        if problem:
            bad("INVALID_GEOMETRY", f"{label}: {problem}", entity.id)
        if entity.parent_id is not None and _in_cycle(graph, entity):
            bad("CONTAINMENT_CYCLE", f"Сущность {label} входит в цикл вложенности", entity.id)

    for relation in graph.relations.values():
        broken = _relation_problem(graph, relation)
        if broken:
            bad(broken[0], broken[1], relation.id)
    return issues


def _in_cycle(graph: SpatialGraph, entity: Entity) -> bool:
    seen = {entity.id}
    current = entity.parent_id
    while current is not None:
        if current == entity.id:
            return True
        if current in seen or current not in graph.entities:
            return False
        seen.add(current)
        current = graph.entities[current].parent_id
    return False


def _points_problem(points: Any, minimum: int) -> str | None:
    if not isinstance(points, list) or not minimum <= len(points) <= MAX_POINTS:
        return f"нужно от {minimum} до {MAX_POINTS} точек"
    for point in points:
        if not isinstance(point, (list, tuple)) or len(point) != 2 or not all(map(geo.valid_coordinate, point)):
            return "координаты должны быть конечными числами в допустимом диапазоне"
    return None


def _geometry_problem(entity: Entity) -> str | None:
    allowed = GEOMETRY_TYPES.get(entity.kind)
    shape = entity.geometry
    if allowed is None:
        return None if shape is None else "геометрия задаётся смещениями внутри стеллажа"
    if shape is None:
        # Легаси-стеллаж может не иметь габаритов: это честное «неизвестно».
        return None if entity.kind == Kind.RACK else "не задана геометрия"
    kind = shape.get("type")
    if kind not in allowed:
        return f"недопустимый тип геометрии {kind!r}"
    if kind == "point":
        return None if geo.valid_coordinate(shape.get("x")) and geo.valid_coordinate(shape.get("y")) else "некорректная точка"
    if kind == "box":
        if not all(geo.valid_coordinate(shape.get(key)) for key in ("x", "y")):
            return "некорректный центр"
        if not all(geo.valid_coordinate(shape.get(key)) and shape[key] > 0 for key in ("width", "depth")):
            return "ширина и глубина должны быть положительными"
        return None if geo.is_number(shape.get("rotation", 0)) else "некорректный поворот"
    problem = _points_problem(shape.get("points"), 3 if kind == "polygon" else 2)
    if problem:
        return problem
    points = [(float(p[0]), float(p[1])) for p in shape["points"]]
    if kind == "polyline":
        thickness = shape.get("thickness", 0)
        if not geo.valid_coordinate(thickness) or thickness < 0:
            return "толщина должна быть неотрицательной"
        return None if geo.polyline_length(points) > geo.EPS else "нулевая длина"
    if geo.polygon_area(points) <= geo.EPS:
        return "нулевая площадь"
    return None if geo.polygon_is_simple(points) else "контур пересекает сам себя"


def _dimension_problem(entity: Entity) -> str | None:
    if entity.props.get("transition") is not None:
        return (
            transition_problem(entity.props["transition"])
            if entity.kind in PASSABLE
            else "переход между этажами задаётся только точке пути"
        )
    for name, positive in DIMENSIONS.get(entity.kind, ()):
        value = entity.props.get(name)
        if value is None:
            continue
        if not geo.valid_coordinate(value) or value < 0 or (positive and value == 0):
            return f"недопустимое значение {name}"
    return None


def _relation_problem(graph: SpatialGraph, relation: Relation) -> tuple[str, str] | None:
    if relation.type not in STORED_RELATIONS:
        return ("RELATION_NOT_EDITABLE", f"Связь {relation.type} вычисляется системой и не задаётся вручную")
    source, target = graph.entities.get(relation.source_id), graph.entities.get(relation.target_id)
    if source is None or target is None:
        return ("DANGLING_RELATION", "Связь ссылается на отсутствующую сущность")
    if relation.type == Rel.ACCESS_VIA:
        if source.kind not in (Kind.RACK, Kind.SECTION, Kind.LEVEL, Kind.CELL) or target.kind != Kind.ACCESS_POINT:
            return ("INVALID_RELATION", "ACCESS_VIA связывает стеллаж или его часть с точкой доступа")
        return None
    if source.kind not in PASSABLE or target.kind not in PASSABLE or source.id == target.id:
        return ("INVALID_RELATION", "CONNECTED_TO связывает две разные проходимые точки")
    penalty = relation.props.get("penalty", 0)
    if not geo.valid_coordinate(penalty) or penalty < 0:
        return ("INVALID_RELATION", "Штраф прохода должен быть неотрицательным")
    if relation.props.get("direction", "both") not in ("both", "forward"):
        return ("INVALID_RELATION", "Направление прохода: both или forward")
    forbidden = relation.props.get("forbidden_profiles", [])
    if not isinstance(forbidden, list) or not all(isinstance(p, str) for p in forbidden):
        return ("INVALID_RELATION", "forbidden_profiles должен быть списком строк")
    if relation.props.get("via"):
        problem = _points_problem(relation.props["via"], 1)
        if problem:
            return ("INVALID_RELATION", f"Промежуточные точки прохода: {problem}")
    return None


def crossing_solids(graph: SpatialGraph, polyline: list[geo.XY]) -> list[Entity]:
    """Стены, стеллажи и препятствия, через которые проходит ломаная."""
    hit = []
    segments = list(itertools.pairwise(polyline))
    for solid in graph.of_kind(Kind.WALL, Kind.RACK, Kind.OBSTACLE):
        if solid.geometry is None:
            continue
        if solid.kind == Kind.WALL:
            points = [(float(p[0]), float(p[1])) for p in solid.geometry["points"]]
            # Касание торца толстой стены тоже непроходимо: учитываем половину толщины.
            limit = max(solid.geometry.get("thickness", 0) / 2 - geo.EPS, geo.EPS)
            crossed = any(geo.segment_distance(a, b, c, d) < limit for a, b in segments for c, d in itertools.pairwise(points))
        else:
            outline = graph.footprint(solid)
            crossed = outline is not None and any(geo.segment_enters_polygon(a, b, outline) for a, b in segments)
        if crossed:
            hit.append(solid)
    return hit


def publication_issues(graph: SpatialGraph) -> list[Issue]:
    """Проверки готовности к публикации. Вызывать только при отсутствии структурных нарушений."""
    issues: list[Issue] = []

    def add(code: str, severity: str, message: str, *ids: str) -> None:
        issues.append(Issue(code, severity, message, ids))

    _check_codes(graph, add)
    _check_navigation(graph, add)
    _check_solids(graph, add)
    _check_shelves(graph, add)
    if not graph.frame.metric:
        add("SCALE_UNKNOWN", "warning", "Масштаб не откалиброван: расстояния в метрах не рассчитываются")
    elif not graph.frame.scale_verified:
        add("SCALE_NOT_VERIFIED", "warning", "Масштаб не подтверждён контрольным измерением")
    if not graph.of_kind(*PASSABLE):
        add("NO_ROUTE_GRAPH", "warning", "Нет навигационных точек: маршруты на этой карте невозможны")
    return issues


def _check_codes(graph: SpatialGraph, add: Any) -> None:
    groups: dict[tuple[str, str, str], list[str]] = {}
    for entity in graph.entities.values():
        # Код стеллажа уникален на этаже: он — первая часть адреса. Вложенные коды уникальны в родителе.
        scope = entity.parent_id or "" if entity.kind in (Kind.SECTION, Kind.LEVEL, Kind.CELL) else ""
        family = "point" if entity.kind in PASSABLE else str(entity.kind)
        groups.setdefault((family, scope, entity.code.strip().casefold()), []).append(entity.id)
    for (family, _, _), ids in groups.items():
        if len(ids) > 1:
            code = "DUPLICATE_ADDRESS" if family in ("rack", "section", "level", "cell") else "DUPLICATE_CODE"
            severity = "error" if code == "DUPLICATE_ADDRESS" else "warning"
            add(code, severity, f"Код «{graph.entities[ids[0]].code}» использован несколько раз", *ids)


def _check_navigation(graph: SpatialGraph, add: Any) -> None:
    connected: set[str] = set()
    pairs: Counter[frozenset[str]] = Counter()
    for relation in graph.of_relation(Rel.CONNECTED_TO):
        connected.update((relation.source_id, relation.target_id))
        pairs[frozenset((relation.source_id, relation.target_id))] += 1
        line = graph.edge_polyline(relation)
        ends = f"{graph.entities[relation.source_id].code} — {graph.entities[relation.target_id].code}"
        if geo.polyline_length(line) <= geo.EPS:
            add("ZERO_LENGTH_EDGE", "error", f"Проход {ends} имеет нулевую длину", relation.id)
            continue
        solids = crossing_solids(graph, line)
        if solids:
            names = ", ".join(s.code for s in solids)
            add("EDGE_CROSSES_SOLID", "error", f"Проход {ends} пересекает: {names}", relation.id, *(s.id for s in solids))
    for pair, count in pairs.items():
        if count > 1:
            add("DUPLICATE_EDGE", "error", "Между двумя точками задано несколько проходов", *sorted(pair))
    for node in graph.of_kind(*PASSABLE):
        if node.id not in connected:
            add("ISOLATED_NODE", "warning", f"Точка «{node.code}» не соединена с проходами", node.id)
    lifts: dict[tuple[str, str], list[str]] = {}
    for node in graph.of_kind(*PASSABLE):
        if key := transition_of(node):
            lifts.setdefault(key, []).append(node.id)
    for ids in lifts.values():
        if len(ids) > 1:
            code = graph.entities[ids[0]].props["transition"]["code"]
            add("DUPLICATE_TRANSITION", "error", f"Переход «{code}» отмечен на этаже несколько раз", *ids)
    for rack in graph.of_kind(Kind.RACK):
        cells = [e for e in graph.descendants(rack.id) if e.kind == Kind.CELL]
        if cells and not all(graph.access_points(cell.id) for cell in cells):
            add("NO_ACCESS_POINT", "warning", f"К ячейкам стеллажа «{rack.code}» нет подхода", rack.id)


def _check_solids(graph: SpatialGraph, add: Any) -> None:
    solids = [(s, graph.footprint(s)) for s in graph.of_kind(Kind.RACK, Kind.OBSTACLE)]
    for index, (first, outline) in enumerate(solids):
        if outline is None:
            add("DIMENSIONS_UNKNOWN", "warning", f"Габариты «{first.code}» не измерены: столкновения не проверяются", first.id)
            continue
        for second, other in solids[index + 1 :]:
            if other is not None and geo.polygons_overlap(outline, other):
                add("SOLIDS_OVERLAP", "error", f"«{first.code}» и «{second.code}» перекрываются", first.id, second.id)
        for node in graph.of_kind(*PASSABLE):
            if geo.point_in_polygon(node.point, outline, include_boundary=False):
                add("NODE_INSIDE_SOLID", "error", f"Точка «{node.code}» находится внутри «{first.code}»", node.id, first.id)


def _check_shelves(graph: SpatialGraph, add: Any) -> None:
    for rack in graph.of_kind(Kind.RACK):
        sections = [e for e in graph.children.get(rack.id, []) if e.kind == Kind.SECTION]
        if rack.geometry is not None:
            _check_spans(sections, rack.geometry["width"], ("offset_m", "width_m"), rack, add)
        for section in sections:
            levels = graph.children.get(section.id, [])
            _check_spans(levels, rack.props.get("height_m"), ("z_m", "height_m"), section, add)
            for level in levels:
                cells = graph.children.get(level.id, [])
                _check_spans(cells, section.props.get("width_m"), ("offset_m", "width_m"), level, add)


def _check_spans(items: list[Entity], limit: float | None, keys: tuple[str, str], owner: Entity, add: Any) -> None:
    spans = sorted(
        (
            (e.props[keys[0]], e.props[keys[0]] + e.props[keys[1]], e)
            for e in items
            if e.props.get(keys[0]) is not None and e.props.get(keys[1]) is not None
        ),
        key=lambda span: (span[0], span[1], span[2].id),
    )
    for _, end, entity in spans:
        if limit is not None and end > limit + TOLERANCE_M:
            add("OUT_OF_BOUNDS", "error", f"«{entity.code}» выходит за габарит «{owner.code}»", entity.id, owner.id)
    for (_, end, first), (start, _, second) in itertools.pairwise(spans):
        if start < end - TOLERANCE_M:
            add("SHELF_OVERLAP", "error", f"«{first.code}» и «{second.code}» перекрываются внутри «{owner.code}»", first.id, second.id)
    if len(spans) < len(items):
        add("DIMENSIONS_UNKNOWN", "warning", f"Внутри «{owner.code}» есть элементы без измеренных размеров", owner.id)
