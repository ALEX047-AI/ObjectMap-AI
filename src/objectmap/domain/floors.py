"""Переходы между этажами.

Лестница или лифт есть на карте каждого этажа как обычная точка пути со свойством
`transition = {"type": "stairs" | "elevator", "code": "Лестница 1"}`. Одинаковый код на разных этажах
означает одно и то же место подъёма. Второй модели здания нет: этажи связывает только этот код.
"""

from __future__ import annotations

import itertools
from collections.abc import Sequence
from dataclasses import dataclass

from .routing import Edge, Network, Path
from .usg import PASSABLE, Entity, SpatialGraph, transition_of

LINK = "@floor"
# Условная стоимость перехода в метрах пути. Нужна только для выбора между лестницей, лифтом и обходом
# по этажу, в показанное расстояние не входит: длину лестницы карта не знает.
STAIRS_COST = 10.0
ELEVATOR_WAIT = 15.0
ELEVATOR_FLOOR_COST = 2.0


@dataclass(frozen=True)
class Storey:
    """Этаж в порядке следования: место в списке заменяет высоту, которой карта не хранит."""

    key: str
    graph: SpatialGraph
    network: Network


@dataclass(frozen=True)
class Leg:
    """Часть пути в пределах одного этажа и переход, которым она заканчивается."""

    storey: Storey
    path: Path
    exit: Entity | None = None


def transitions(graph: SpatialGraph) -> dict[tuple[str, str], Entity]:
    """Переходы этажа. Повтор обозначения на одном этаже неоднозначен и связью не служит."""
    found: dict[tuple[str, str], list[Entity]] = {}
    for node in graph.of_kind(*PASSABLE):
        if key := transition_of(node):
            found.setdefault(key, []).append(node)
    return {key: nodes[0] for key, nodes in found.items() if len(nodes) == 1}


def join(storeys: Sequence[Storey], profile: str) -> Network:
    """Общая сеть всех этажей. Лестница ведёт на соседний этаж, где она есть, лифт — на любой.

    По лестнице проходит только пеший: ширину и порог ступеней карта не описывает.
    """
    stops: dict[tuple[str, str], list[tuple[int, Entity]]] = {}
    for index, storey in enumerate(storeys):
        for key, node in transitions(storey.graph).items():
            stops.setdefault(key, []).append((index, node))
    edges = []
    for (kind, code), places in stops.items():
        if kind == "stairs" and profile != "walking":
            continue
        pairs = itertools.pairwise(places) if kind == "stairs" else itertools.combinations(places, 2)
        for (low, a), (high, b) in pairs:
            cost = STAIRS_COST * (high - low) if kind == "stairs" else ELEVATOR_WAIT + ELEVATOR_FLOOR_COST * (high - low)
            name = f"{LINK}:{kind}:{code}:{low}-{high}"
            edges += [Edge(name, a.id, b.id, cost), Edge(name, b.id, a.id, cost)]
    joined = Network((), ())
    for storey in storeys:
        joined.adjacency |= {node: list(out) for node, out in storey.network.adjacency.items()}
    for edge in edges:
        joined.adjacency[edge.source].append(edge)
    for outgoing in joined.adjacency.values():
        outgoing.sort(key=lambda e: (e.target, e.id))
    return joined


def split(path: Path, storeys: Sequence[Storey]) -> list[Leg]:
    """Разрезать общий путь на части по этажам. Каждая часть начинается точкой своего этажа."""
    legs: list[Leg] = []
    first = 0
    cuts = [i for i, edge in enumerate(path.edges) if edge.id.startswith(LINK)]
    for cut in [*cuts, len(path.edges)]:
        nodes, edges = path.nodes[first : cut + 1], path.edges[first:cut]
        storey = next(s for s in storeys if nodes[-1] in s.graph.entities)
        leaving = storey.graph.entities[nodes[-1]] if cut < len(path.edges) else None
        legs.append(Leg(storey, Path(nodes, edges, sum(e.cost for e in edges)), leaving))
        first = cut + 1
    # Две поездки подряд без шагов между ними человеку показывать незачем.
    return [leg for i, leg in enumerate(legs) if leg.path.edges or i in (0, len(legs) - 1)]
