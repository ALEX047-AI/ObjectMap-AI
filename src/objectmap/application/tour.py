"""Собрать список предметов за один проход: порядок остановок и путь между ними."""

from __future__ import annotations

from itertools import pairwise
from typing import Any

from sqlalchemy import select

from ..domain.errors import Conflict, Invalid, NotFound
from ..domain.floors import join, split
from ..domain.routing import START, Network, rack_side
from ..domain.tour import in_listed_order, plan_tour
from ..domain.usg import Kind
from ..infrastructure.db import Placement, ProductType
from .context import Ctx
from .guide import RouteFloor, length_of, route_floors, route_warnings, start_joins, start_node, walk
from .maps import active_version, get_version
from .memory import blocked_passages

MAX_STOPS = 30
NOWHERE = float("inf")


def plan_picking(
    ctx: Ctx,
    *,
    map_version_id: str,
    product_ids: list[str],
    start_node_id: str | None = None,
    start_point: tuple[float, float] | None = None,
    finish_node_id: str | None = None,
    access_profile: str = "walking",
) -> dict[str, Any]:
    """Обход всех предметов списка. Предметы без места или без пути перечисляются отдельно и обход не отменяют."""
    version = get_version(ctx, map_version_id)
    if version.state != "published":
        current = active_version(ctx, version.floor_id)
        raise Conflict("MAP_STALE", "Карта обновилась. Постройте обход заново", {"active_map_version_id": current.id if current else None})
    if (start_node_id is None) == (start_point is None):
        raise Invalid("UNKNOWN_START", "Укажите начальную точку, которая есть на карте")
    wanted = list(dict.fromkeys(product_ids))
    products = {p.id: p for p in ctx.session.scalars(select(ProductType).where(ProductType.id.in_(wanted)))}
    if any(i not in products or products[i].space_id != version.space_id for i in wanted):
        raise NotFound("PRODUCT_NOT_FOUND", "Предмет не найден")

    blocks = frozenset(blocked_passages(ctx, version.space_id))
    floors = route_floors(ctx, version, blocks, access_profile)
    here = next(f for f in floors if f.version.id == version.id)
    storeys = [f.storey for f in floors]
    network = join(storeys, access_profile) if len(floors) > 1 else here.storey.network
    if start_point is not None:
        origin, network = START, network.with_start(start_joins(here, start_point, access_profile, blocks))
    else:
        origin = start_node(here.graph, start_node_id).id
    if finish_node_id is not None:
        start_node(here.graph, finish_node_id)

    places = _places(ctx, version.space_id, wanted, floors)
    reachable = network.costs(origin)
    stops: list[tuple[str, dict[str, tuple[RouteFloor, Placement]]]] = []
    skipped = []
    for product_id in wanted:
        options = {a: v for a, v in places[product_id].items() if a in reachable}
        if options:
            stops.append((product_id, options))
        else:
            reason = "NO_ROUTE" if places[product_id] else "LOCATION_UNCONFIRMED"
            skipped.append({"product": _product(products[product_id]), "reason": reason})
    if not stops:
        text = "Ни у одного предмета списка нет подтверждённого места, до которого можно дойти"
        raise Conflict("NOTHING_TO_COLLECT", text, {"skipped": skipped})

    table = {node: network.costs(node) for node in {origin, *(a for _, options in stops for a in options)}}

    def cost(a: str, b: str) -> float:
        return table[a].get(b, NOWHERE)

    choices = [sorted(options) for _, options in stops]
    tour = plan_tour(origin, choices, cost, finish_node_id)
    if tour is None:
        raise Conflict("NO_ROUTE", "Обойти все места списка нельзя: мешают закрытые или односторонние проходы")

    views = []
    at = origin
    for index, access in zip(tour.order, tour.places, strict=True):
        product_id, options = stops[index]
        floor, placement = options[access]
        views.append(
            {
                **_leg(ctx, network, floors, at, access, floor, placement, access_profile),
                "product": _product(products[product_id]),
                "quantity": placement.quantity,
                "placement_id": placement.id,
                "cell_id": placement.cell_id,
                "address": floor.graph.addresses[placement.cell_id].as_dict(),
                "listed": wanted.index(product_id) + 1,
            }
        )
        at = access
    back = _leg(ctx, network, floors, at, finish_node_id, here, None, access_profile) if finish_node_id else None
    tail = [finish_node_id] if finish_node_id else []
    total = _distance(network, floors, [origin, *tour.places, *tail])
    listed = _distance(network, floors, [origin, *in_listed_order(origin, choices, cost, finish_node_id), *tail])
    return {
        "map_version_id": version.id,
        "map_number": version.number,
        "stops": views,
        "back": back,
        "skipped": skipped,
        "total_distance_m": total,
        "listed_distance_m": listed,
        "exact": tour.exact,
        "warnings": sorted({w for v in views for w in v["warnings"]}),
    }


def _product(product: ProductType) -> dict[str, Any]:
    return {"id": product.id, "sku": product.sku, "name": product.name, "image_id": product.image_id}


def _places(
    ctx: Ctx, space_id: str, product_ids: list[str], floors: list[RouteFloor]
) -> dict[str, dict[str, tuple[RouteFloor, Placement]]]:
    """Точки доступа ко всем подтверждённым местам каждого предмета."""
    found: dict[str, dict[str, tuple[RouteFloor, Placement]]] = {i: {} for i in product_ids}
    query = select(Placement).where(Placement.space_id == space_id, Placement.product_id.in_(product_ids), Placement.valid_to.is_(None))
    for placement in ctx.session.scalars(query.order_by(Placement.id)):
        for floor in floors:
            if placement.cell_id in floor.graph.addresses:
                for access in floor.graph.access_points(placement.cell_id):
                    found[placement.product_id].setdefault(access.id, (floor, placement))
    return found


def _leg(
    ctx: Ctx,
    network: Network,
    floors: list[RouteFloor],
    start: str,
    target: str,
    floor: RouteFloor,
    placement: Placement | None,
    profile: str,
) -> dict[str, Any]:
    path = network.shortest(start, target)
    assert path is not None  # стоимость этого пути уже известна
    parts = [(next(f for f in floors if f.storey is leg.storey), leg) for leg in split(path, [f.storey for f in floors])]
    address = floor.graph.addresses[placement.cell_id] if placement else None
    steps, legs = walk(parts, address, profile)
    rack = floor.graph.ancestor(placement.cell_id, Kind.RACK) if placement else None
    side = rack_side(floor.graph, rack, floor.graph.entities[target]) if rack else "unknown"
    return {**length_of(path, floors), "steps": steps, "legs": legs, "warnings": route_warnings(ctx, parts, placement, side)}


def _distance(network: Network, floors: list[RouteFloor], nodes: list[str]) -> float | None:
    total = 0.0
    for a, b in pairwise(nodes):
        path = network.shortest(a, b)
        assert path is not None
        length = length_of(path, floors)["total_distance_m"]
        if length is None:
            return None
        total += length
    return round(total, 3)
