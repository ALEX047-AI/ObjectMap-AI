"""Перенос базы v0.4 в USG: резервная копия, проверка, отчёт; исходный файл только читается."""

from __future__ import annotations

import hashlib
import json
import sqlite3
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import select

from ..domain.errors import DomainError
from ..domain.usg import Entity, Frame, Kind, Rel, Relation, SpatialGraph
from ..infrastructure.db import Floor, Observation, ProductType, Space, UsgEntity, new_id
from ..storage import spatial_from_payload
from . import catalog, guide, maps, memory
from .context import SYSTEM, Ctx, Services


def _digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _read(path: Path) -> tuple[dict[str, dict[str, Any]], list[dict[str, Any]]]:
    with closing(sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        payloads = {r["id"]: json.loads(r["payload"]) for r in db.execute("SELECT id, payload FROM maps ORDER BY id")}
        observations = [dict(r) for r in db.execute("SELECT * FROM observations ORDER BY id")]
    return payloads, observations


def import_legacy(services: Services, source: Path, backup_dir: Path) -> dict[str, Any]:
    """Каждая карта переносится своей транзакцией: ошибка в одной не мешает остальным и не оставляет следов."""
    checksum = _digest(source)
    backup_dir.mkdir(parents=True, exist_ok=True)
    backup = backup_dir / f"{source.stem}-{checksum[:12]}.sqlite3"
    # Копия средствами SQLite согласована, даже если рядом с базой остался журнал WAL.
    with closing(sqlite3.connect(f"{source.resolve().as_uri()}?mode=ro", uri=True)) as origin, closing(sqlite3.connect(backup)) as copy:
        origin.backup(copy)
    payloads, observations = _read(source)
    results = []
    for legacy_id, payload in payloads.items():
        own = [o for o in observations if o["map_id"] == legacy_id]
        content = hashlib.sha256(json.dumps([payload, own], sort_keys=True, ensure_ascii=False).encode()).hexdigest()
        try:
            with services.scenario(SYSTEM) as ctx:
                done = ctx.session.scalar(select(Space).where(Space.legacy_id == legacy_id, Space.legacy_checksum == content))
                results.append(
                    {"map": legacy_id, "status": "already_imported", "space_id": done.id}
                    if done
                    else _import_map(ctx, legacy_id, payload, own, content)
                )
        except (DomainError, ValueError, KeyError, TypeError) as exc:
            detail = exc.details if isinstance(exc, DomainError) else {}
            results.append({"map": legacy_id, "status": "failed", "error": str(exc), "details": detail})
    return {
        "source": str(source),
        "sha256": checksum,
        "source_unchanged": _digest(source) == checksum,
        "backup": str(backup),
        "maps": results,
    }


def build_graph(payload: dict[str, Any]) -> tuple[SpatialGraph, dict[str, str], dict[str, str]]:
    """Перевести payload v0.4 в USG. Габариты и препятствия не придумываются: их в v0.4 не было."""
    spatial = spatial_from_payload(payload)  # проверки v0.4: ссылки, координаты, уникальность ID
    access = {cell.access_node for cell in spatial.cells.values()}
    nodes = {name: new_id() for name in spatial.nodes}
    entities = [
        Entity(nodes[name], Kind.ACCESS_POINT if name in access else Kind.ROUTE_NODE, name, "", None, {"type": "point", "x": p.x, "y": p.y})
        for name, p in spatial.nodes.items()
    ]
    relations = [
        Relation(new_id(), Rel.CONNECTED_TO, nodes[a], nodes[b], {})
        for a, b in sorted({(min(a, b), max(a, b)) for a, neighbours in spatial.adj.items() for b in neighbours})
    ]
    parents: dict[tuple[str, ...], str] = {}
    cells: dict[str, str] = {}
    for cell in spatial.cells.values():
        parent = None
        path: tuple[str, ...] = ()
        for kind, code in ((Kind.RACK, cell.rack), (Kind.SECTION, cell.section), (Kind.LEVEL, cell.level)):
            path = (*path, code)
            if path not in parents:
                parents[path] = new_id()
                entities.append(Entity(parents[path], kind, code, "", parent))
            parent = parents[path]
        cells[cell.id] = new_id()
        entities.append(Entity(cells[cell.id], Kind.CELL, cell.position, "", parent))
        relations.append(Relation(new_id(), Rel.ACCESS_VIA, cells[cell.id], nodes[cell.access_node], {}))
    return SpatialGraph(Frame("m", False), entities, relations), nodes, cells


def _import_map(ctx: Ctx, legacy_id: str, payload: dict[str, Any], observations: list[dict[str, Any]], content: str) -> dict[str, Any]:
    graph, nodes, cells = build_graph(payload)
    space = maps.create_space(
        ctx,
        f"Импорт v0.4: {legacy_id}",
        description="Перенесено из v0.4. Геометрия стен и стеллажей не проверена",
        legacy_id=legacy_id,
        legacy_checksum=content,
    )
    floor = ctx.session.scalars(select(Floor).where(Floor.space_id == space.id)).one()
    version = maps.install_graph(ctx, space.id, floor.id, graph, "Импорт v0.4")
    for old, new in (nodes | cells).items():
        ctx.session.get_one(UsgEntity, new).legacy_id = old
    products: dict[str, ProductType] = {}
    for item in payload["items"]:
        product = catalog.create_product(ctx, space.id, {"sku": item["sku"], "name": item["name"]})
        memory.add_placement(
            ctx, product.id, product.revision, cells[item["cell_id"]], 1, reason="Место из каталога v0.4", source="legacy_import"
        )
        products[item["sku"]] = product
    orphaned = []
    for o in observations:
        # v0.4 позволяла удалить товар или ячейку, на которые ссылается наблюдение.
        if o["sku"] not in products or o["cell_id"] not in cells:
            orphaned.append(o["id"])
            continue
        seen = datetime.fromisoformat(o["observed_at"]).replace(tzinfo=UTC)
        ctx.session.add(
            Observation(
                space_id=space.id,
                product_id=products[o["sku"]].id,
                kind="seen",
                cell_id=cells[o["cell_id"]],
                map_version_id=version.id,
                source=o["source"],
                note="Импорт v0.4",
                observed_at=seen,
                recorded_at=seen,
                actor="legacy_import",
                status="pending",
                legacy_id=str(o["id"]),
            )
        )
    ctx.session.flush()
    checked = _compare_routes(ctx, version.id, payload, nodes, products)
    return {
        "map": legacy_id,
        "status": "imported",
        "space_id": space.id,
        "counts": {
            "nodes": len(nodes),
            "edges": len(graph.of_relation(Rel.CONNECTED_TO)),
            "cells": len(cells),
            "items": len(products),
            "observations": len(observations) - len(orphaned),
        },
        "orphaned_observations": orphaned,
        "routes_compared": checked,
        "geometry": "unverified",
    }


def _compare_routes(ctx: Ctx, version_id: str, payload: dict[str, Any], nodes: dict[str, str], products: dict[str, ProductType]) -> int:
    """Маршрут до каждого предмета обязан совпасть с v0.4, иначе перенос карты отменяется."""
    spatial = spatial_from_payload(payload)
    start = "entrance" if "entrance" in nodes else next(iter(nodes), None)
    checked = 0
    for sku, product in products.items():
        try:
            expected = spatial.locate(str(start), sku)["distance_m"]
        except ValueError:
            continue
        actual = guide.plan_route(ctx, map_version_id=version_id, start_node_id=nodes[str(start)], product_id=product.id)["distance_m"]
        if abs(actual - expected) > 1e-3:
            raise ValueError(f"Маршрут до {sku} изменился: было {expected} м, стало {actual} м")
        checked += 1
    return checked
