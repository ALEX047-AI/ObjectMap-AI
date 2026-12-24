"""Обход нескольких мест за один проход: в каком порядке собирать список.

Остановка может иметь несколько вариантов места (предмет лежит в двух ячейках), достаточно посетить один.
До EXACT_STOPS остановок порядок находится точно, динамическим программированием по подмножествам
(Беллман, Хелд и Карп). Дальше — вставка ближайшей остановки и локальные улучшения; такой ответ
хороший, но не доказуемо лучший, поэтому метод назван в результате.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass

EXACT_STOPS = 11
Cost = Callable[[str, str], float]


@dataclass(frozen=True)
class Tour:
    order: tuple[int, ...]
    """Номера остановок исходного списка в порядке посещения."""
    places: tuple[str, ...]
    """Выбранное место каждой остановки, в том же порядке."""
    cost: float
    exact: bool


def plan_tour(start: str, stops: Sequence[Sequence[str]], cost: Cost, finish: str | None = None) -> Tour | None:
    """Самый дешёвый обход всех остановок от start; finish — куда вернуться. None, если до какой-то остановки нет пути."""
    if not stops:
        return Tour((), (), 0.0, True)
    exact = len(stops) <= EXACT_STOPS
    found = _exact(start, stops, cost, finish) if exact else _improve(start, stops, cost, finish)
    if found is None:
        return None
    total, visits = found
    return Tour(tuple(i for i, _ in visits), tuple(p for _, p in visits), total, exact)


def in_listed_order(start: str, stops: Sequence[Sequence[str]], cost: Cost, finish: str | None = None) -> tuple[str, ...]:
    """Места при обходе в порядке списка. Из мест каждого предмета тоже берётся лучшее, чтобы сравнение было честным."""
    return _best_places(start, stops, range(len(stops)), cost, finish)[1]


Visits = tuple[tuple[int, str], ...]


def _exact(start: str, stops: Sequence[Sequence[str]], cost: Cost, finish: str | None) -> tuple[float, Visits] | None:
    layer: dict[tuple[int, int, str], tuple[float, Visits]] = {}
    for i, options in enumerate(stops):
        for place in options:
            _keep(layer, (1 << i, i, place), cost(start, place), ((i, place),))
    for _ in range(len(stops) - 1):
        following: dict[tuple[int, int, str], tuple[float, Visits]] = {}
        for (mask, _, at), (spent, visits) in layer.items():
            for i, options in enumerate(stops):
                if mask & 1 << i:
                    continue
                for place in options:
                    _keep(following, (mask | 1 << i, i, place), spent + cost(at, place), (*visits, (i, place)))
        layer = following
    ends = [(spent + (cost(at, finish) if finish else 0.0), visits) for (_, _, at), (spent, visits) in layer.items()]
    best = min(ends, default=None)
    return best if best and best[0] < float("inf") else None


def _keep(layer: dict[tuple[int, int, str], tuple[float, Visits]], key: tuple[int, int, str], spent: float, visits: Visits) -> None:
    if spent < float("inf") and (key not in layer or (spent, visits) < layer[key]):
        layer[key] = (spent, visits)


def _best_places(
    start: str, stops: Sequence[Sequence[str]], order: Sequence[int], cost: Cost, finish: str | None
) -> tuple[float, tuple[str, ...]]:
    """Для заданного порядка выбрать место каждой остановки: кратчайший путь по слоям."""
    layer: dict[str, tuple[float, tuple[str, ...]]] = {start: (0.0, ())}
    for i in order:
        layer = {place: min((spent + cost(at, place), (*chosen, place)) for at, (spent, chosen) in layer.items()) for place in stops[i]}
    return min((spent + (cost(at, finish) if finish else 0.0), chosen) for at, (spent, chosen) in layer.items())


def _improve(start: str, stops: Sequence[Sequence[str]], cost: Cost, finish: str | None) -> tuple[float, Visits] | None:
    def total(order: Sequence[int]) -> float:
        return _best_places(start, stops, order, cost, finish)[0]

    order: list[int] = []
    left = set(range(len(stops)))
    while left:
        options = [(total([*order[:at], i, *order[at:]]), i, at) for i in sorted(left) for at in range(len(order) + 1)]
        spent, chosen, at = min(options)
        if spent == float("inf"):
            return None
        order.insert(at, chosen)
        left.remove(chosen)
    best = total(order)
    improved = True
    while improved:
        improved = False
        for candidate in _neighbours(order):
            spent = total(candidate)
            if spent < best - 1e-9:
                order, best, improved = candidate, spent, True
                break
    places = _best_places(start, stops, order, cost, finish)[1]
    return best, tuple(zip(order, places, strict=True))


def _neighbours(order: list[int]) -> list[list[int]]:
    """Развороты участков (2-opt) и перенос одной остановки на другое место."""
    n = len(order)
    reversals = [[*order[:i], *reversed(order[i : j + 1]), *order[j + 1 :]] for i in range(n - 1) for j in range(i + 1, n)]
    rest = [(order[i], [*order[:i], *order[i + 1 :]]) for i in range(n)]
    return reversals + [[*others[:j], stop, *others[j:]] for stop, others in rest for j in range(n)]
