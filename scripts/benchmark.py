"""Время ответа поиска и маршрута на эталонном объёме: 200 ячеек, 1000 предметов, 500 точек пути.

Запуск: python scripts/benchmark.py. Поднимает настоящий сервер на временной базе и измеряет
полное время HTTP-запроса: 5 прогревочных и 30 учитываемых повторов на каждую операцию.
"""

from __future__ import annotations

import json
import os
import platform
import random
import socket
import statistics
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable
from typing import Any
from uuid import uuid4

import httpx

COLUMNS, ROWS, STEP = 25, 20, 2.0
RACKS, PRODUCTS = 10, 1000
WARMUP, MEASURED = 5, 30


def measure(action: Callable[[int], httpx.Response]) -> dict[str, float]:
    samples = []
    for i in range(WARMUP + MEASURED):
        started = time.perf_counter()
        response = action(i)
        elapsed = (time.perf_counter() - started) * 1000
        response.raise_for_status()
        if i >= WARMUP:
            samples.append(elapsed)
    samples.sort()
    return {
        "p50_ms": round(statistics.median(samples), 1),
        "p95_ms": round(samples[int(0.95 * len(samples))], 1),
        "max_ms": round(samples[-1], 1),
    }


def build_map(client: httpx.Client, space: dict[str, Any]) -> dict[str, Any]:
    ops: list[dict[str, Any]] = []

    def entity(kind: str, code: str, geometry: dict[str, Any]) -> str:
        item = {"id": str(uuid4()), "kind": kind, "code": code, "name": "", "parent_id": None, "geometry": geometry, "props": {}}
        ops.append({"op": "upsert_entity", "entity": item})
        return str(item["id"])

    def relation(kind: str, source: str, target: str) -> None:
        item = {"id": str(uuid4()), "type": kind, "source_id": source, "target_id": target, "props": {}}
        ops.append({"op": "upsert_relation", "relation": item})

    rack_nodes = {(2 * r + 2, 9): r for r in range(RACKS)}
    grid = {}
    for x in range(COLUMNS):
        for y in range(ROWS):
            kind = "access_point" if (x, y) in rack_nodes else "route_node"
            grid[x, y] = entity(kind, f"N{y * COLUMNS + x + 1}", {"type": "point", "x": x * STEP, "y": y * STEP})
    for (x, y), node in grid.items():
        for neighbour in ((x + 1, y), (x, y + 1)):
            if neighbour in grid:
                relation("CONNECTED_TO", node, grid[neighbour])
    for (x, y), r in rack_nodes.items():
        body = {"code": f"R{r + 1}", "name": "", "x": x * STEP + 1, "y": y * STEP + 1, "width": 1.6, "depth": 0.5, "rotation": 0,
                "height": 2.4, "sections": 1, "levels": 4, "cells": 5}  # fmt: skip
        template = client.post("/tools/rack-template", json=body).raise_for_status().json()["entities"]
        ops.extend({"op": "upsert_entity", "entity": e} for e in template)
        relation("ACCESS_VIA", template[0]["id"], grid[x, y])

    draft = client.post(f"/spaces/{space['id']}/maps", json={"floor_id": space["floors"][0]["id"], "empty": True}).raise_for_status().json()
    map_id = draft["version"]["id"]
    saved = client.patch(f"/maps/{map_id}", json={"expected_revision": draft["version"]["revision"], "ops": ops}).raise_for_status().json()
    client.post(f"/maps/{map_id}/publish", json={"expected_revision": saved["version"]["revision"], "note": ""}).raise_for_status()
    document: dict[str, Any] = client.get(f"/maps/{map_id}").raise_for_status().json()
    return document


def run(client: httpx.Client) -> dict[str, Any]:
    chance = random.Random(2026)
    space = client.post("/spaces", json={"name": "Замер", "profile": "warehouse"}).raise_for_status().json()
    document = build_map(client, space)
    addresses = [a["text"] for a in document["addresses"].values()]
    rows = [
        f"P-{i:04};Деталь {i} {chance.choice(['синяя', 'красная', 'белая'])};{addresses[i % len(addresses)]};{i % 9 + 1}"
        for i in range(PRODUCTS)
    ]
    text = "sku;name;address;quantity\n" + "\n".join(rows)
    client.post(f"/spaces/{space['id']}/import.csv", json={"text": text, "dry_run": False}).raise_for_status()

    products = [
        p
        for offset in range(0, PRODUCTS, 200)
        for p in client.get("/search", params={"space_id": space["id"], "offset": offset, "limit": 200}).json()["items"]
    ]
    nodes = [e["id"] for e in document["entities"] if e["kind"] == "route_node"]
    size = {
        "cells": len(addresses),
        "products": len(products),
        "nodes": sum(e["kind"] in ("route_node", "access_point") for e in document["entities"]),
        "passages": sum(r["type"] == "CONNECTED_TO" for r in document["relations"]),
    }
    queries = ["деталь", "синяя", "P-0777", "Деталь 12", "R3/S1"]
    starts = chance.sample(nodes, WARMUP + MEASURED)
    targets = chance.sample(products, WARMUP + MEASURED)
    return {
        "size": size,
        "search": measure(lambda i: client.get("/search", params={"space_id": space["id"], "q": queries[i % len(queries)], "limit": 30})),
        "route": measure(
            lambda i: client.post(
                "/routes/plan",
                json={"map_version_id": document["version"]["id"], "start_node_id": starts[i], "product_id": targets[i]["id"]},
            )
        ),
        "open_map": measure(lambda i: client.get(f"/maps/{document['version']['id']}")),
    }


def main() -> None:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    with tempfile.TemporaryDirectory() as folder:
        environment = {
            **os.environ,
            "OBJECTMAP_DATABASE_URL": f"sqlite:///{folder}/benchmark.db",
            "OBJECTMAP_MEDIA_DIR": f"{folder}/media",
            "OBJECTMAP_AUTH": "local",
        }
        subprocess.run([sys.executable, "-m", "objectmap", "migrate"], env=environment, check=True, stdout=subprocess.DEVNULL)
        server = subprocess.Popen(
            [sys.executable, "-m", "objectmap", "serve", "--port", str(port)],
            env=environment,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        try:
            with httpx.Client(base_url=f"http://127.0.0.1:{port}/api/v1", timeout=60, trust_env=False) as client:
                for _ in range(100):
                    try:
                        client.get("/ready").raise_for_status()
                        break
                    except httpx.TransportError:
                        time.sleep(0.1)
                result = run(client)
        finally:
            server.terminate()
            server.wait()
    machine = {"system": platform.system(), "machine": platform.machine(), "cpu_count": os.cpu_count(), "python": platform.python_version()}
    print(
        json.dumps(
            {"machine": machine, "database": "SQLite", "warmup": WARMUP, "measured": MEASURED, **result}, ensure_ascii=False, indent=2
        )
    )


if __name__ == "__main__":
    main()
