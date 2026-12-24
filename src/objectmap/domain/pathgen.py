"""Черновик проходов по геометрии помещения (этап B3).

Точки ставятся у углов препятствий на расстоянии габарита профиля, соединяются прямыми, вдоль
которых профиль помещается. Из этой сети берутся кратчайшие пути между нужными местами и запасные:
чтобы закрытый проход, где это позволяет помещение, не отрезал ни одного из них.
Результат — предложение для черновика: карту проверяет и публикует человек.
"""

from __future__ import annotations

import itertools
from collections.abc import Callable, Collection, Sequence
from dataclasses import dataclass, field
from heapq import heappop, heappush

from . import geometry as geo
from .errors import Invalid
from .passability import Clearance, Surroundings, clearance_of
from .routing import runs_along
from .usg import PASSABLE, Entity, Kind, Rel, Relation, SpatialGraph
from .validation import Issue

COMFORT_M = 0.3
"""Желаемый запас сверх габарита: путь не прижимается к углам, где есть место."""
DETOUR = 1.1
"""Новая связь добавляется, если без неё путь длиннее кратчайшего больше чем на 10 %."""
MERGE_M = 0.35
MAX_POINTS = 400


@dataclass
class Proposal:
    nodes: list[Entity] = field(default_factory=list)
    relations: list[Relation] = field(default_factory=list)
    warnings: list[Issue] = field(default_factory=list)
    reached: int = 0
    targets: int = 0


def generate(graph: SpatialGraph, profile: str, new_id: Callable[[], str]) -> Proposal:
    clearance, around = _require_known(graph, profile)
    proposal = Proposal()
    codes = {e.code for e in graph.entities.values()}
    fixed: list[Entity] = []
    for node in graph.of_kind(*PASSABLE):
        if around.obstructions([node.point, node.point], clearance):
            proposal.warnings.append(Issue("POINT_TOO_NARROW", "warning", f"«{node.title}» стоит слишком близко к препятствию", (node.id,)))
        else:
            fixed.append(node)
    served = {r.source_id for r in graph.of_relation(Rel.ACCESS_VIA)}
    for rack in graph.of_kind(Kind.RACK):
        if rack.id in served or any(e.id in served for e in graph.descendants(rack.id)):
            continue
        place = _front(graph, rack, around, clearance)
        if place is None:
            text = f"Перед стеллажом «{rack.title}» нет места для выбранного профиля: подход не предложен"
            proposal.warnings.append(Issue("RACK_WITHOUT_ACCESS", "warning", text, (rack.id,)))
            continue
        point = _point(new_id(), Kind.ACCESS_POINT, _code("A", codes), f"Подход к {rack.code}", place)
        fixed.append(point)
        proposal.nodes.append(point)
        proposal.relations.append(Relation(new_id(), Rel.ACCESS_VIA, rack.id, point.id, {}))

    targets = [e for e in fixed if e.kind == Kind.ACCESS_POINT or e.kind == Kind.ROUTE_NODE]
    proposal.targets = len(targets)
    if len(targets) < 2:
        text = "Поставьте хотя бы вход и один стеллаж или подход: соединять пока нечего"
        proposal.warnings.append(Issue("NOTHING_TO_CONNECT", "warning", text))
        return proposal
    places = [e.point for e in targets]
    places += _corner_points(graph, around, clearance, places)
    if len(places) > MAX_POINTS:
        raise Invalid("PLAN_TOO_COMPLEX", f"Слишком сложный план: {len(places)} точек, допускается {MAX_POINTS}. Разделите его на зоны")
    visible, built = _visible(places, around, clearance), _existing(graph, targets, around, clearance)
    chosen = _select(places, len(targets), visible, built)
    chosen |= _bypasses(places, len(targets), visible, built, clearance.required)

    index = {e.id: i for i, e in enumerate(targets)}
    drawn = {frozenset((index.get(r.source_id), index.get(r.target_id))) for r in graph.of_relation(Rel.CONNECTED_TO)}
    chosen = {edge for edge in chosen if frozenset(edge) not in drawn}  # закрытый или односторонний проход человека не дублируется

    entities = dict(enumerate(targets))
    for i in sorted({i for edge in chosen for i in edge} - entities.keys()):
        entities[i] = _point(new_id(), Kind.ROUTE_NODE, _code("N", codes), "", places[i])
        proposal.nodes.append(entities[i])
    proposal.relations += [Relation(new_id(), Rel.CONNECTED_TO, entities[a].id, entities[b].id, {}) for a, b in sorted(chosen)]
    _report_reach(graph, targets, proposal, around, clearance)
    return proposal


def _require_known(graph: SpatialGraph, profile: str) -> tuple[Clearance, Surroundings]:
    """Без масштаба, габарита, контура или размеров тел путь проходил бы через неизвестную область."""
    if not graph.frame.metric:
        raise Invalid("SCALE_UNKNOWN", "Сначала задайте масштаб плана")
    clearance = clearance_of(graph, profile)
    if clearance is None:
        raise Invalid("CLEARANCE_REQUIRED", "Сначала задайте габариты движения")
    around = Surroundings(graph)
    if not around.rooms:
        raise Invalid("CONTOUR_REQUIRED", "Обведите помещение зоной и отметьте, что её контур проверен на месте")
    unknown = [e for e in graph.of_kind(Kind.WALL, Kind.RACK, Kind.OBSTACLE) if e.geometry is None]
    if unknown:
        names = ", ".join(e.title for e in unknown[:5])
        raise Invalid("GEOMETRY_INCOMPLETE", f"Неизвестны размеры: {names}", {"entity_ids": [e.id for e in unknown]})
    return clearance, around


def _point(entity_id: str, kind: Kind, code: str, name: str, at: geo.XY) -> Entity:
    return Entity(entity_id, kind, code, name, None, {"type": "point", "x": at[0], "y": at[1]}, {})


def _code(prefix: str, taken: set[str]) -> str:
    code = next(c for i in itertools.count(1) if (c := f"{prefix}{i}") not in taken)
    taken.add(code)
    return code


def _round(p: geo.XY) -> geo.XY:
    return round(p[0], 2), round(p[1], 2)


def _free(around: Surroundings, clearance: Clearance, *line: geo.XY) -> bool:
    return not around.obstructions(line if len(line) > 1 else (*line, *line), clearance)


def _front(graph: SpatialGraph, rack: Entity, around: Surroundings, clearance: Clearance) -> geo.XY | None:
    """Место перед фронтом: сначала посередине и с запасом, затем ближе к краям и теснее."""
    box = rack.geometry or {}
    for gap, share in itertools.product((COMFORT_M, 0.05), (0, -0.25, 0.25)):
        local = (box["width"] * share, -box["depth"] / 2 - clearance.required - gap)
        place = _round(geo.to_world(box["x"], box["y"], box.get("rotation", 0), local))
        if _free(around, clearance, place):
            return place
    return None


def _corner_points(graph: SpatialGraph, around: Surroundings, clearance: Clearance, taken: Sequence[geo.XY]) -> list[geo.XY]:
    """Точки обхода у каждого угла. Тесное место у угла берётся, только если просторное занято."""
    corners: list[tuple[geo.XY, float]] = []
    for solid, _ in around.solids:
        if solid.kind == Kind.WALL:
            half = (solid.geometry or {}).get("thickness", 0) / 2
            corners += [((float(p[0]), float(p[1])), half) for p in (solid.geometry or {})["points"]]
        else:
            corners += [(p, 0.0) for p in graph.footprint(solid) or []]
    corners += [(p, 0.0) for room in around.rooms for p in room]
    found: list[geo.XY] = []
    for (x, y), half in corners:
        for sx, sy in ((1, 1), (1, -1), (-1, 1), (-1, -1)):
            for gap in (COMFORT_M, 0.02):
                d = half + clearance.required + gap
                place = _round((x + sx * d, y + sy * d))
                if not _free(around, clearance, place):
                    continue
                if all(geo.distance(place, other) >= MERGE_M for other in (*taken, *found)):
                    found.append(place)
                break
    return found


Links = dict[int, dict[int, float]]


def _visible(places: Sequence[geo.XY], around: Surroundings, clearance: Clearance) -> Links:
    links: Links = {i: {} for i in range(len(places))}
    for i, j in itertools.combinations(range(len(places)), 2):
        gap = geo.distance(places[i], places[j])
        if gap > geo.EPS and _free(around, clearance, places[i], places[j]):
            links[i][j] = links[j][i] = gap
    return links


def _existing(graph: SpatialGraph, targets: Sequence[Entity], around: Surroundings, clearance: Clearance) -> Links:
    """Проходы, уже нарисованные человеком и пригодные для профиля: повторять их не нужно."""
    index = {e.id: i for i, e in enumerate(targets)}
    links: Links = {}
    for relation in graph.of_relation(Rel.CONNECTED_TO):
        a, b = index.get(relation.source_id), index.get(relation.target_id)
        line = graph.edge_polyline(relation)
        if a is None or b is None or relation.props.get("direction", "both") == "forward" or around.obstructions(line, clearance):
            continue
        length = geo.polyline_length(line)
        links.setdefault(a, {})[b] = links.setdefault(b, {})[a] = length
    return links


def _shortest(links: Links, start: int) -> tuple[dict[int, float], dict[int, int]]:
    best, previous = {start: 0.0}, {}
    queue = [(0.0, start)]
    while queue:
        cost, node = heappop(queue)
        if cost > best[node]:
            continue
        for other, length in links.get(node, {}).items():
            if cost + length < best.get(other, float("inf")) - geo.EPS:
                best[other], previous[other] = cost + length, node
                heappush(queue, (cost + length, other))
    return best, previous


def _select(places: Sequence[geo.XY], count: int, visible: Links, built: Links) -> set[tuple[int, int]]:
    """Добавлять кратчайшие пути между нужными местами, начиная с коротких, пока сеть не станет почти прямой."""
    ways = {i: _shortest(visible, i) for i in range(count)}
    pairs = sorted((ways[i][0][j], i, j) for i, j in itertools.combinations(range(count), 2) if j in ways[i][0])
    chosen: set[tuple[int, int]] = set()
    for length, i, j in pairs:
        if _shortest(built, i)[0].get(j, float("inf")) <= length * DETOUR:
            continue
        node = j
        while node != i:
            other = ways[i][1][node]
            if other not in built.get(node, {}):
                chosen.add((min(node, other), max(node, other)))
                step = geo.distance(places[node], places[other])
                built.setdefault(node, {})[other] = built.setdefault(other, {})[node] = step
            node = other
    return chosen


def _bypasses(places: Sequence[geo.XY], count: int, visible: Links, built: Links, corridor: float) -> set[tuple[int, int]]:
    """Запасные пути: для каждого прохода, закрытие которого отрезает нужное место, найти обход по другой стороне.

    Связь вдоль того же прохода обходом не считается: если проход завален, по ней тоже не пройти.
    """
    added: set[tuple[int, int]] = set()
    for a, b in sorted({(min(i, j), max(i, j)) for i, others in built.items() for j in others}):
        rest = _without(built, a, b)
        near, far = _shortest(rest, a)[0].keys(), _shortest(rest, b)[0].keys()
        if b in near or not any(i < count for i in near) or not any(i < count for i in far):
            continue
        passage = (places[a], places[b])
        open_ways: Links = {
            i: {j: d for j, d in others.items() if {i, j} != {a, b} and not runs_along((places[i], places[j]), passage, corridor)}
            for i, others in visible.items()
        }
        found = _between(open_ways, near, far)
        for i, j in itertools.pairwise(found):
            if j not in built.get(i, {}):
                added.add((min(i, j), max(i, j)))
                built.setdefault(i, {})[j] = built.setdefault(j, {})[i] = visible[i][j]
    return added


def _without(links: Links, a: int, b: int) -> Links:
    return {i: {j: d for j, d in others.items() if {i, j} != {a, b}} for i, others in links.items()}


def _between(links: Links, near: Collection[int], far: Collection[int]) -> list[int]:
    """Кратчайшая цепочка точек от одной части сети до другой; пустая, если её нет."""
    source = -1
    best, previous = _shortest({**links, source: dict.fromkeys(near, 0.0)}, source)
    goal = min((i for i in far if i in best), key=lambda i: (best[i], i), default=None)
    way: list[int] = []
    while goal is not None and goal != source:
        way.append(goal)
        goal = previous[goal]
    return way


def _report_reach(graph: SpatialGraph, targets: Sequence[Entity], proposal: Proposal, around: Surroundings, clearance: Clearance) -> None:
    """Сообщить о местах, оторванных от наибольшей связной части."""
    after = SpatialGraph(graph.frame, [*graph.entities.values(), *proposal.nodes], [*graph.relations.values(), *proposal.relations])
    links = _existing(after, after.of_kind(*PASSABLE), around, clearance)
    index = {e.id: i for i, e in enumerate(after.of_kind(*PASSABLE))}
    parts = [set(_shortest(links, index[e.id])[0]) for e in targets]
    main = max(parts, key=lambda part: sum(index[e.id] in part for e in targets))
    proposal.reached = sum(index[e.id] in main for e in targets)
    for e in targets:
        if index[e.id] not in main:
            text = f"До «{e.title}» нет прохода, в который помещается выбранный профиль"
            proposal.warnings.append(Issue("TARGET_UNREACHABLE", "warning", text, (e.id,)))
