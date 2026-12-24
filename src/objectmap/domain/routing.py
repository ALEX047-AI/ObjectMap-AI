"""SpatialGuide: единственный маршрутизатор системы (v0.4 обращается к нему же)."""

from __future__ import annotations

import itertools
from collections.abc import Collection, Iterable, Sequence
from dataclasses import dataclass
from heapq import heappop, heappush
from math import ceil

from . import geometry as geo
from .passability import Surroundings, clearance_of
from .usg import PASSABLE, Address, Entity, Kind, Rel, SpatialGraph

STRAIGHT_LIMIT_DEG = 25.0
# Временная вершина «человек стоит здесь». Существует только внутри одного запроса.
START = "@start"
CORRIDOR_M = 0.5
CORRIDOR_PX = 10.0


@dataclass(frozen=True)
class Edge:
    id: str
    source: str
    target: str
    cost: float
    polyline: tuple[geo.XY, ...] = ()
    # Участок от выбранной точки до прохода или узла; у рёбер карты он пуст.
    connector: tuple[geo.XY, ...] = ()

    @property
    def length(self) -> float:
        return geo.polyline_length(self.polyline)


@dataclass(frozen=True)
class Path:
    nodes: tuple[str, ...]
    edges: tuple[Edge, ...]
    cost: float

    @property
    def length(self) -> float:
        return sum(e.length for e in self.edges)

    @property
    def polyline(self) -> list[geo.XY]:
        points: list[geo.XY] = []
        for edge in self.edges:
            points.extend(edge.polyline[1:] if points else edge.polyline)
        return points


class Network:
    """Проекция проходимости: ориентированные рёбра с неотрицательной стоимостью."""

    def __init__(self, nodes: Iterable[str], edges: Iterable[Edge]) -> None:
        self.adjacency: dict[str, list[Edge]] = {node: [] for node in nodes}
        for edge in edges:
            if edge.cost < 0:
                raise ValueError("Стоимость ребра не может быть отрицательной")
            self.adjacency[edge.source].append(edge)
        for outgoing in self.adjacency.values():
            outgoing.sort(key=lambda e: (e.target, e.id))

    def with_start(self, edges: Iterable[Edge]) -> Network:
        """Копия сети с временной точкой старта. Исходная сеть и карта не меняются."""
        network = Network((), ())
        network.adjacency = {**self.adjacency, START: sorted(edges, key=lambda e: (e.target, e.id))}
        return network

    def shortest(self, start: str, target: str, without_edge: str | None = None) -> Path | None:
        """Алгоритм Дейкстры с двоичной кучей, O((V+E) log V). При равной стоимости выбор детерминирован."""
        best = {start: 0.0}
        came: dict[str, Edge] = {}
        done: set[str] = set()
        queue = [(0.0, start)]
        while queue:
            cost, node = heappop(queue)
            if node in done:
                continue
            done.add(node)
            if node == target:
                edges: list[Edge] = []
                while node != start:
                    edges.append(came[node])
                    node = came[node].source
                edges.reverse()
                return Path((start, *(e.target for e in edges)), tuple(edges), cost)
            for edge in self.adjacency[node]:
                if edge.id == without_edge or edge.target in done:
                    continue
                candidate = cost + edge.cost
                if candidate < best.get(edge.target, float("inf")):
                    best[edge.target] = candidate
                    came[edge.target] = edge
                    heappush(queue, (candidate, edge.target))
        return None

    def costs(self, start: str) -> dict[str, float]:
        """Стоимость пути от start до каждой достижимой точки."""
        best: dict[str, float] = {}
        queue = [(0.0, start)]
        while queue:
            cost, node = heappop(queue)
            if node in best:
                continue
            best[node] = cost
            for edge in self.adjacency[node]:
                if edge.target not in best:
                    heappush(queue, (cost + edge.cost, edge.target))
        return best

    def second_shortest(self, path: Path) -> Path | None:
        """Лучший путь, отличающийся от данного: любой другой простой путь обходится без одного из рёбер."""
        start, target = path.nodes[0], path.nodes[-1]
        options = [p for e in path.edges if (p := self.shortest(start, target, without_edge=e.id))]
        return min(options, key=lambda p: (p.cost, p.nodes), default=None)


def build_network(
    graph: SpatialGraph, blocked: Collection[str] = (), profile: str = "walking", around: Surroundings | None = None
) -> Network:
    """Рёбра, закрытые, запрещённые профилю, слишком узкие или проходящие сквозь тела, в сеть не попадают."""
    around = around or Surroundings(graph)
    clearance = clearance_of(graph, profile)
    edges: list[Edge] = []
    for relation in graph.of_relation(Rel.CONNECTED_TO):
        if relation.id in blocked or profile in relation.props.get("forbidden_profiles", []):
            continue
        line = graph.edge_polyline(relation)
        if geo.polyline_length(line) <= geo.EPS or around.obstructions(line, clearance):
            continue
        cost = geo.polyline_length(line) + relation.props.get("penalty", 0)
        edges.append(Edge(relation.id, relation.source_id, relation.target_id, cost, tuple(line)))
        if relation.props.get("direction", "both") == "both":
            edges.append(Edge(relation.id, relation.target_id, relation.source_id, cost, tuple(reversed(line))))
    return Network((n.id for n in graph.of_kind(*PASSABLE)), edges)


def runs_along(line: Sequence[geo.XY], passage: Sequence[geo.XY], corridor: float, against: bool = False) -> bool:
    """Идёт ли линия вдоль прохода, а не просто касается или пересекает его.

    against=True считает только участки, где линия направлена навстречу проходу (одностороннее движение).
    """
    inside = 0.0
    for a, b in itertools.pairwise(line):
        length = geo.distance(a, b)
        count = max(1, ceil(length / (corridor / 5)))
        for i in range(count):
            t = (i + 0.5) / count
            p = (a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t)
            index, foot = geo.nearest_on_polyline(p, passage)
            c, d = passage[index], passage[index + 1]
            if geo.distance(p, foot) > corridor:
                continue
            if against and (b[0] - a[0]) * (d[0] - c[0]) + (b[1] - a[1]) * (d[1] - c[1]) >= 0:
                continue
            inside += length / count
    return inside > 2 * corridor


def start_edges(
    graph: SpatialGraph,
    network: Network,
    point: geo.XY,
    radius: float,
    profile: str = "walking",
    around: Surroundings | None = None,
    closed: Collection[str] = (),
) -> list[Edge]:
    """Все допустимые способы выйти из точки на сеть: к узлу напрямую или на ближайшее место прохода.

    Выбор между ними делает поиск пути по полной стоимости. На проход человек встаёт внутри его длины,
    поэтому дальше идёт только в разрешённую сторону и платит соответствующую долю штрафа. Прямая к узлу
    не может заменять собой закрытый проход или идти навстречу одностороннему.
    """
    around = around or Surroundings(graph)
    clearance = clearance_of(graph, profile)
    corridor = corridor_width(graph)
    prohibited = []
    for relation in graph.of_relation(Rel.CONNECTED_TO):
        shut = relation.id in closed or profile in relation.props.get("forbidden_profiles", [])
        if shut or relation.props.get("direction", "both") == "forward":
            line = graph.edge_polyline(relation)
            if geo.polyline_length(line) > geo.EPS:
                prohibited.append((line, not shut))
    clear: dict[geo.XY, bool] = {}

    def reachable(target: geo.XY) -> bool:
        if geo.distance(point, target) > radius:
            return False
        if target not in clear:
            line = [point, target]
            clear[target] = not around.obstructions(line, clearance) and not any(
                runs_along(line, passage, corridor, against) for passage, against in prohibited
            )
        return clear[target]

    found = []
    for node in graph.of_kind(*PASSABLE):
        if reachable(node.point):
            gap = geo.distance(point, node.point)
            straight = (point, node.point) if gap > geo.EPS else (node.point,)
            found.append(Edge(f"{START}:{node.id}", START, node.id, gap, straight, straight))
    for outgoing in network.adjacency.values():
        for edge in outgoing:
            index, foot = geo.nearest_on_polyline(point, edge.polyline)
            rest = (foot, *(p for p in edge.polyline[index + 1 :] if geo.distance(foot, p) > geo.EPS))
            travelled = geo.polyline_length(rest)
            # Концы прохода уже учтены как узлы.
            if edge.id in closed or travelled <= geo.EPS or travelled >= edge.length - geo.EPS or not reachable(foot):
                continue
            gap = geo.distance(point, foot)
            cost = gap + travelled + (edge.cost - edge.length) * travelled / edge.length
            joined = (point, foot) if gap > geo.EPS else (foot,)
            found.append(Edge(edge.id, START, edge.target, cost, (*joined, *rest[1:]), joined))
    return found


def corridor_width(graph: SpatialGraph) -> float:
    """В пределах этой полосы прямая считается движением по проходу, а не рядом с ним."""
    return CORRIDOR_M if graph.frame.metric else CORRIDOR_PX


def passages_used(graph: SpatialGraph, path: Path) -> list[str]:
    """Проходы карты, по которым идёт путь, включая те, вдоль которых идёт выход из точки старта."""
    used = [e.id for e in path.edges if not e.id.startswith(START)]
    if path.edges and path.edges[0].id.startswith(START) and len(path.edges[0].polyline) > 1:
        for relation in graph.of_relation(Rel.CONNECTED_TO):
            line = graph.edge_polyline(relation)
            if geo.polyline_length(line) > geo.EPS and runs_along(path.edges[0].polyline, line, corridor_width(graph)):
                used.append(relation.id)
    return used


def describe(graph: SpatialGraph, path: Path, address: Address | None, rack: str = "Стеллаж") -> list[dict[str, object]]:
    """Пошаговые указания. Первый шаг называет ориентир: направление взгляда человека неизвестно."""
    metric = graph.frame.metric

    def metres(value: float) -> float | None:
        return round(value, 2) if metric else None

    steps: list[dict[str, object]] = []
    points = path.polyline
    # Концы рёбер — именованные точки; промежуточные вершины ломаной имён не имеют.
    names = {graph.entities[node].point: graph.entities[node].title for node in path.nodes if node != START}
    run, turn = 0.0, None
    for index in range(1, len(points)):
        run += geo.distance(points[index - 1], points[index])
        last = index == len(points) - 1
        angle = 0.0 if last else geo.turn_angle(points[index - 1], points[index], points[index + 1])
        if not last and abs(angle) <= STRAIGHT_LIMIT_DEG:
            continue
        landmark = names.get(points[index])
        where = f" до точки «{landmark}»" if landmark else ""
        span = f" {round(run, 1):g} м".replace(".", ",") if metric else " вперёд"
        if turn is not None:
            text = f"{_turn_text(turn)} и пройдите{span}{where}"
        elif landmark or path.nodes[0] != START:
            text = f"Идите{span}{where}"
        else:
            text = f"Выйдите на проход и пройдите{span}"
        steps.append(
            {"type": "walk", "turn": None if turn is None else _turn_name(turn), "distance_m": metres(run), "to": landmark, "text": text}
        )
        run, turn = 0.0, angle
    if address is not None:
        steps.append(
            {
                "type": "shelf",
                "turn": None,
                "distance_m": None,
                "to": str(address),
                "text": address.spoken(rack),
            }
        )
    return steps


def _turn_name(angle: float) -> str:
    if abs(angle) > 155:
        return "back"
    return "left" if angle > 0 else "right"


def _turn_text(angle: float) -> str:
    return {"back": "Развернитесь", "left": "Поверните налево", "right": "Поверните направо"}[_turn_name(angle)]


def rack_side(graph: SpatialGraph, rack: Entity, access: Entity) -> str:
    """С какой стороны стеллажа расположена точка доступа: front, back, side или unknown."""
    if rack.kind != Kind.RACK or rack.geometry is None:
        return "unknown"
    box = rack.geometry
    dx, dy = access.point[0] - box["x"], access.point[1] - box["y"]
    local = geo.to_world(0, 0, -box.get("rotation", 0), (dx, dy))
    if abs(local[1]) >= box["depth"] / 2 - geo.EPS and abs(local[0]) <= box["width"] / 2 + geo.EPS:
        return "front" if local[1] < 0 else "back"
    return "side"
