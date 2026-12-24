"""Совместимость с контрактом v0.4 на чтение. Данные берутся из USG, маршрут строит SpatialGuide.

map_id — исходный идентификатор карты v0.4 либо UUID пространства. Запись карты целиком (PUT)
не поддерживается: она теряла параллельные изменения. Черновики и ревизии есть в /api/v1.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Query
from fastapi.responses import JSONResponse
from sqlalchemy import select

from ...application import catalog, guide, maps
from ...application.context import Ctx
from ...domain.errors import DomainError, NotFound
from ...domain.usg import PASSABLE, Kind, Rel, SpatialGraph
from ...infrastructure.db import MapVersion, Space, UsgEntity
from .v1 import C

router = APIRouter(prefix="/api/maps", tags=["Совместимость v0.4"], deprecated=True)


def _resolve(ctx: Ctx, map_id: str) -> tuple[Space, MapVersion, SpatialGraph, dict[str, str]]:
    query = select(Space).where((Space.legacy_id == map_id) | (Space.id == map_id)).order_by(Space.created_at.desc())
    for space in ctx.session.scalars(query):
        if ctx.actor.role_in(space.id) and (active := maps.active_graphs(ctx, space.id)):
            version, graph = active[0]
            rows = ctx.session.execute(select(UsgEntity.id, UsgEntity.legacy_id).where(UsgEntity.space_id == space.id))
            old = {i: legacy for i, legacy in rows if legacy}
            names = {e.id: old.get(e.id) or (e.code if e.kind in PASSABLE else e.id) for e in graph.of_kind(*PASSABLE, Kind.CELL)}
            return space, version, graph, names
    raise NotFound("MAP_NOT_FOUND", "Карта не найдена")


@router.get("")
def list_maps(ctx: C) -> dict[str, Any]:
    return {
        "maps": sorted(
            {x["id"] for x in maps.list_spaces(ctx)}
            | set(ctx.session.scalars(select(Space.legacy_id).where(Space.legacy_id.is_not(None))) if ctx.actor.is_admin else [])
        )
    }


@router.get("/{map_id}")
def map_detail(ctx: C, map_id: str) -> dict[str, Any]:
    space, _, graph, names = _resolve(ctx, map_id)
    cells = []
    for cell_id, address in graph.addresses.items():
        access = graph.access_points(cell_id)
        if access:
            cells.append(
                {
                    "id": names[cell_id],
                    "rack": address.rack,
                    "section": address.section,
                    "level": address.level,
                    "position": address.cell,
                    "access_node": names[access[0].id],
                }
            )
    known = {c["id"] for c in cells}
    items = [
        {"sku": p["sku"], "name": p["name"], "cell_id": names[p["placements"][0]["cell_id"]]}
        for p in catalog.search(ctx, space.id, limit=100_000)["items"]
        if p["placements"] and names.get(p["placements"][0]["cell_id"]) in known
    ]
    return {
        "nodes": {names[n.id]: {"x": n.point[0], "y": n.point[1]} for n in graph.of_kind(*PASSABLE)},
        "edges": [[names[r.source_id], names[r.target_id]] for r in graph.of_relation(Rel.CONNECTED_TO)],
        "cells": cells,
        "items": items,
    }


@router.get("/{map_id}/search")
def search(ctx: C, map_id: str, q: str = Query(min_length=1)) -> dict[str, Any]:
    space, _, _, names = _resolve(ctx, map_id)
    found = catalog.search(ctx, space.id, q=q, placed=True, limit=1000)["items"]
    return {"items": [{"sku": p["sku"], "name": p["name"], "cell_id": names.get(p["placements"][0]["cell_id"])} for p in found]}


@router.get("/{map_id}/locate/{sku}")
def locate(ctx: C, map_id: str, sku: str, start: str = "entrance") -> Any:
    space, version, _, names = _resolve(ctx, map_id)
    product = next((p for p in catalog.search(ctx, space.id, q=sku, limit=1)["items"] if p["sku"].casefold() == sku.casefold()), None)
    if product is None:
        return JSONResponse({"detail": "Товар не найден"}, 404)
    nodes = {name: i for i, name in names.items()}
    try:
        route = guide.plan_route(ctx, map_version_id=version.id, start_node_id=nodes.get(start), product_id=product["id"])
    except DomainError as exc:
        return JSONResponse({"detail": exc.message}, 422)
    address = route["target_address"]
    return {
        "sku": product["sku"],
        "name": product["name"],
        "address": " / ".join(address[k] for k in ("rack", "section", "level", "cell")),
        "cell_id": names[route["target_cell_id"]],
        "path": [names[n] for n in route["node_ids"]],
        "distance_m": route["distance_m"],
    }
