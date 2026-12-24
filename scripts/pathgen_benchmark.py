"""Сравнение предложенных проходов с нарисованными вручную на трёх синтетических планах.

Из плана убираются ручные проходы и перекрёстки, остаются вход и точки доступа. Генератор строит
сеть заново, после чего одни и те же маршруты «вход — стеллаж» считаются на обеих сетях.

    python scripts/pathgen_benchmark.py [--json результат.json]
"""

from __future__ import annotations

import argparse
import itertools
import json
import statistics
import time
from pathlib import Path

from objectmap.application.demo_data import _Plan, warehouse_graph, workshop_graph
from objectmap.domain.passability import Surroundings, clearance_of
from objectmap.domain.pathgen import generate
from objectmap.domain.routing import build_network
from objectmap.domain.usg import Kind, Rel, SpatialGraph
from objectmap.infrastructure.db import new_id


def partitioned_graph() -> SpatialGraph:
    """14 × 10 м: перегородка с двумя проёмами по 1,2 м и шесть стеллажей в рядах."""
    p = _Plan()
    contour = [[0, 0], [14, 0], [14, 10], [0, 10]]
    p.add(Kind.ZONE, "Z", "Помещение", {"type": "polygon", "points": contour}, zone_type="room", contour_confirmed=True)
    for code, points in (("W1", [[6, 0], [6, 3]]), ("W2", [[6, 4.2], [6, 7.4]]), ("W3", [[6, 8.6], [6, 10]])):
        p.add(Kind.WALL, code, "", {"type": "polyline", "points": points, "thickness": 0.12}, height_m=3.0)
    p.node("Вход", "Вход", 0.8, 0.8)
    for code, x, y in (("A1", 3, 4), ("A2", 3, 7.6), ("A3", 9, 2), ("A4", 12, 2), ("A5", 9, 6), ("A6", 12, 6)):
        p.node(code, "", x, y, access=True)
    for code, x, y in (
        ("N1", 5, 3.6),
        ("N2", 7, 3.6),
        ("N3", 5, 8),
        ("N4", 7, 8),
        ("N5", 0.8, 4),
        ("N6", 0.8, 7.6),
        ("N7", 7, 2),
        ("N8", 7, 6),
    ):
        p.node(code, "", x, y)
    p.connect("Вход", "N5", "N6", "A2", "N3", "N4", "N8", "N2", "N7", "A3", "A4")
    p.connect("N5", "A1", "N1", "N2")
    p.connect("Вход", "N1")
    p.connect("N8", "A5", "A6")
    size = {"depth": 0.6, "height": 2.0, "sections": 1, "levels": 3, "cells": 3}
    for i, (x, y, width) in enumerate(((3, 5, 3), (3, 8.6, 3), (9, 3, 2), (12, 3, 2), (9, 7, 2), (12, 7, 2)), 1):
        p.rack(f"R{i}", f"A{i}", name="", x=x, y=y, width=width, **size)
    return p.graph()


PLANS = {
    "склад 12 × 8": (warehouse_graph, "N1"),
    "мастерская 6 × 5": (workshop_graph, "Дверь"),
    "две зоны 14 × 10": (partitioned_graph, "Вход"),
}


def compare(graph: SpatialGraph, entry_code: str, profile: str) -> dict[str, object]:
    entry = next(e for e in graph.entities.values() if e.code == entry_code)
    access = graph.of_kind(Kind.ACCESS_POINT)
    kept = [e for e in graph.entities.values() if e.kind != Kind.ROUTE_NODE or e.id == entry.id]
    bare = SpatialGraph(graph.frame, kept, graph.of_relation(Rel.ACCESS_VIA))
    started = time.perf_counter()
    proposal = generate(bare, profile, new_id)
    elapsed = (time.perf_counter() - started) * 1000
    made = SpatialGraph(graph.frame, [*kept, *proposal.nodes], [*bare.relations.values(), *proposal.relations])
    around, clearance = Surroundings(made), clearance_of(made, profile)
    edges = made.of_relation(Rel.CONNECTED_TO)
    networks = {"вручную": build_network(graph, profile=profile), "предложено": build_network(made, profile=profile)}
    routes: dict[str, list[float | None]] = {
        name: [p.length if (p := network.shortest(entry.id, a.id)) else None for a in access] for name, network in networks.items()
    }
    ratio = [b / a for a, b in zip(routes["вручную"], routes["предложено"], strict=True) if a and b]
    return {
        "целей": len(access),
        "достижимо вручную": sum(r is not None for r in routes["вручную"]),
        "достижимо по предложению": sum(r is not None for r in routes["предложено"]),
        "проходов вручную": len(graph.of_relation(Rel.CONNECTED_TO)),
        "проходов предложено": len(edges),
        "непроходимых среди предложенных": sum(bool(around.obstructions(made.edge_polyline(r), clearance)) for r in edges),
        "обход при закрытии прохода, вручную": _redundant(graph, entry.id, [a.id for a in access], profile),
        "обход при закрытии прохода, по предложению": _redundant(made, entry.id, [a.id for a in access], profile),
        "длина маршрутов к ручным": round(statistics.mean(ratio), 3) if ratio else None,
        "худшее отношение длин": round(max(ratio), 3) if ratio else None,
        "время, мс": round(elapsed, 1),
    }


def _redundant(graph: SpatialGraph, entry: str, access: list[str], profile: str) -> str:
    """Сколько случаев «маршрут, закрытый на нём проход» оставляют путь. Каждый проход маршрута закрывается по очереди."""
    network = build_network(graph, profile=profile)
    cases = [(a, e.id) for a in access if (p := network.shortest(entry, a)) for e in p.edges]
    return f"{sum(network.shortest(entry, a, without_edge=e) is not None for a, e in cases)} из {len(cases)}"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--json", type=Path)
    args = parser.parse_args()
    results = {
        f"{plan}, {profile}": compare(make(), entry, profile)
        for (plan, (make, entry)), profile in itertools.product(PLANS.items(), ("walking", "cart"))
    }
    if args.json:
        args.json.write_text(json.dumps(results, ensure_ascii=False, indent=1), encoding="utf-8")
    for name, row in results.items():
        print(name)
        for key, value in row.items():
            print(f"  {key}: {value}")


if __name__ == "__main__":
    main()
