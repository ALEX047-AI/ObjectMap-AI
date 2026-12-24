"""На сколько короче путь, если собирать список в рассчитанном порядке.

Склады и списки синтетические: планы строит быстрый план, предметы берутся в случайных местах, число
случайных списков и зерно заданы. Сравниваются три способа обхода одного списка от входа:
в порядке записи, «каждый раз к ближайшему» и порядок ObjectMap. Длины считаются по сети проходов.

    python scripts/tour_benchmark.py [--out результат.json]
"""

from __future__ import annotations

import argparse
import json
import platform
import random
import statistics
import time
from pathlib import Path

from objectmap.domain.quickplan import Room, quick_plan
from objectmap.domain.routing import build_network
from objectmap.domain.tour import EXACT_STOPS, in_listed_order, plan_tour
from objectmap.domain.usg import Kind
from objectmap.infrastructure.db import new_id

ROOMS = {"кладовая": Room(8, 6, 6), "мастерская": Room(14, 10, 20), "склад": Room(24, 16, 48)}
SIZES = (3, 5, 8, 11, 15, 20)
LISTS = 100


def measure(room: Room, seed: int) -> list[dict[str, object]]:
    graph = quick_plan(room, new_id)
    network = build_network(graph, frozenset(), "walking")
    entry = next(e.id for e in graph.entities.values() if e.kind is Kind.ROUTE_NODE and e.name == "Вход")
    racks = [e for e in graph.entities.values() if e.kind is Kind.RACK]
    access = [[a.id for a in graph.access_points(r.id)] for r in racks]
    table = {place: network.costs(place) for place in {entry, *(p for places in access for p in places)}}

    def cost(a: str, b: str) -> float:
        return table[a].get(b, float("inf"))

    def length(places: tuple[str, ...]) -> float:
        return sum(cost(a, b) for a, b in zip((entry, *places), places, strict=False))

    def nearest(stops: list[list[str]]) -> float:
        at, left, total = entry, list(stops), 0.0
        while left:
            step, place, stop = min((cost(at, p), p, i) for i, options in enumerate(left) for p in options)
            total, at = total + step, place
            left.pop(stop)
        return total

    rows: list[dict[str, object]] = []
    pick = random.Random(seed)
    for size in (s for s in SIZES if s <= len(racks)):
        saved, against_nearest, seconds, longest = [], [], [], 0.0
        for _ in range(LISTS):
            stops = pick.sample(access, size)
            started = time.perf_counter()
            tour = plan_tour(entry, stops, cost)
            seconds.append(time.perf_counter() - started)
            assert tour is not None
            listed = length(in_listed_order(entry, stops, cost))
            saved.append(1 - tour.cost / listed)
            against_nearest.append(1 - tour.cost / nearest(stops))
            longest = max(longest, listed)
        rows.append(
            {
                "items": size,
                "lists": LISTS,
                "exact": size <= EXACT_STOPS,
                "shorter_than_listed_mean": round(statistics.mean(saved), 3),
                "shorter_than_listed_min": round(min(saved), 3),
                "shorter_than_listed_max": round(max(saved), 3),
                "shorter_than_nearest_mean": round(statistics.mean(against_nearest), 3),
                "shorter_than_nearest_max": round(max(against_nearest), 3),
                "median_seconds": round(statistics.median(seconds), 4),
                "max_seconds": round(max(seconds), 4),
            }
        )
    return rows


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--out", type=Path)
    parser.add_argument("--seed", type=int, default=2026)
    args = parser.parse_args()
    report = {
        "seed": args.seed,
        "python": platform.python_version(),
        "rooms": [
            {"room": name, "width_m": r.width, "depth_m": r.depth, "racks": r.racks, "lists": measure(r, args.seed)}
            for name, r in ROOMS.items()
        ],
    }
    text = json.dumps(report, ensure_ascii=False, indent=1)
    print(text)
    if args.out:
        args.out.write_text(text + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
