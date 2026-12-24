"""SpatialGuide: от известного старта до точки доступа, затем до ячейки."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import func, select

from ..domain.addressing import derived_relations
from ..domain.errors import Conflict, Invalid, NotFound
from ..domain.floors import Leg, Storey, join, split, transitions
from ..domain.passability import Clearance, Surroundings, clearance_of
from ..domain.routing import START, Edge, Network, Path, build_network, describe, passages_used, rack_side, start_edges
from ..domain.usg import PASSABLE, Address, Entity, Kind, SpatialGraph, natural_key
from ..infrastructure.db import Floor, ItemInstance, MapVersion, Observation, Placement, ProductType, Space
from .catalog import instance_view, product_views
from .catalog import search as catalog_search
from .context import Ctx
from .maps import active_addresses, active_graphs, active_version, entity_view, get_version, load_graph
from .memory import blocked_passages, placements_at
from .profiles import PROFILES

START_SNAP_RADIUS_M = 5.0
STALE_AFTER = timedelta(days=90)
ATTENTION = 6


def _around(ctx: Ctx, version: MapVersion, graph: SpatialGraph) -> Surroundings:
    around: Surroundings = ctx.services.cached(("around", version.id), lambda: Surroundings(graph))
    return around


def _network(ctx: Ctx, version: MapVersion, graph: SpatialGraph, blocked: frozenset[str], profile: str) -> Network:
    key = ("network", version.id, blocked, profile)
    network: Network = ctx.services.cached(key, lambda: build_network(graph, blocked, profile, _around(ctx, version, graph)))
    return network


@dataclass(frozen=True)
class RouteFloor:
    """Действующая карта этажа вместе с сетью проходов выбранного профиля."""

    version: MapVersion
    title: str
    storey: Storey
    around: Surroundings
    clearance: Clearance | None
    rack: str
    """Как в этом помещении называют стеллаж."""

    @property
    def graph(self) -> SpatialGraph:
        return self.storey.graph

    def view(self) -> dict[str, Any]:
        return {
            "map_version_id": self.version.id,
            "map_number": self.version.number,
            "floor_id": self.version.floor_id,
            "floor": self.title,
        }


@dataclass(frozen=True)
class _Option:
    path: Path
    access: Entity
    floor: RouteFloor
    cell_id: str
    placement: Placement | None

    @property
    def address(self) -> str:
        return str(self.floor.graph.addresses[self.cell_id])


def route_floors(ctx: Ctx, start: MapVersion, blocks: frozenset[str], profile: str) -> list[RouteFloor]:
    """Этажи пространства по порядку их кодов. Непубликованные этажи в маршруте не участвуют."""
    floors = {f.id: f for f in ctx.session.scalars(select(Floor).where(Floor.space_id == start.space_id))}
    space = ctx.session.get_one(Space, start.space_id)
    rack = PROFILES[space.profile]["terms"]["rack"]
    result = []
    for version, graph in active_graphs(ctx, start.space_id):
        floor = floors[version.floor_id]
        storey = Storey(floor.id, graph, _network(ctx, version, graph, blocks, profile))
        around = _around(ctx, version, graph)
        result.append(RouteFloor(version, floor.name or floor.code, storey, around, clearance_of(graph, profile), rack))
    return sorted(result, key=lambda f: (natural_key(floors[f.storey.key].code), f.storey.key))


def plan_route(
    ctx: Ctx,
    *,
    map_version_id: str,
    start_node_id: str | None = None,
    start_point: tuple[float, float] | None = None,
    product_id: str | None = None,
    placement_id: str | None = None,
    cell_id: str | None = None,
    access_profile: str = "walking",
) -> dict[str, Any]:
    """Путь от места на карте map_version_id до ячейки, при необходимости через другие этажи."""
    version = get_version(ctx, map_version_id)
    if version.state != "published":
        current = active_version(ctx, version.floor_id)
        raise Conflict(
            "MAP_STALE", "Карта обновилась. Постройте маршрут заново", {"active_map_version_id": current.id if current else None}
        )
    if (start_node_id is None) == (start_point is None):
        raise Invalid("UNKNOWN_START", "Укажите начальную точку, которая есть на карте")
    blocks = frozenset(blocked_passages(ctx, version.space_id))
    floors = route_floors(ctx, version, blocks, access_profile)
    here = next(f for f in floors if f.version.id == version.id)
    targets = route_targets(ctx, version, floors, product_id, placement_id, cell_id)
    storeys = [f.storey for f in floors]
    network = join(storeys, access_profile) if len(floors) > 1 else here.storey.network
    if start_point is not None:
        origin = START
        network = network.with_start(start_joins(here, start_point, access_profile, blocks))
    else:
        origin = start_node(here.graph, start_node_id).id

    options = [
        _Option(path, access, floor, target_cell, placement)
        for floor, target_cell, placement in targets
        for access in floor.graph.access_points(target_cell)
        if (path := network.shortest(origin, access.id))
    ]
    options.sort(key=lambda o: (o.path.cost, o.address, o.access.id))
    if not options:
        raise _no_way(here, floors, targets, blocks)
    best = options[0]
    legs = [(next(f for f in floors if f.storey is leg.storey), leg) for leg in split(best.path, storeys)]
    second = _alternative(here, network, best.path, start_point, access_profile, blocks)
    steps, leg_views = walk(legs, best.floor.graph.addresses[best.cell_id], access_profile)
    # Самый тесный участок относительно требуемой ширины, а не просто самое узкое место.
    clearance = min((v["clearance"] for v in leg_views), key=_spare)
    rack = best.floor.graph.ancestor(best.cell_id, Kind.RACK)
    side = rack_side(best.floor.graph, rack, best.access) if rack else "unknown"
    lead = best.path.edges[0] if best.path.nodes[0] == START else None
    first = leg_views[0]
    seen: set[str] = {best.cell_id}
    others = []
    for option in options[1:]:
        if option.cell_id not in seen:
            seen.add(option.cell_id)
            others.append(
                {
                    "cell_id": option.cell_id,
                    "address": option.address,
                    "floor": option.floor.title,
                    **length_of(option.path, floors),
                    "placement_id": option.placement.id if option.placement else None,
                }
            )
    return {
        "status": "ok",
        "map_version_id": version.id,
        "map_number": version.number,
        "start_node_id": best.path.nodes[1] if lead else best.path.nodes[0],
        "start_snap_m": _metres(lead.length if lead else 0.0, here.graph),
        "start_attachment": _attachment(lead) if lead else None,
        "start_connector_polyline": [list(q) for q in lead.connector] if lead else [],
        "access_point_id": best.access.id,
        "access_side": side,
        "node_ids": [n for n in best.path.nodes if n != START],
        # Линии прежних полей относятся к этажу старта, длины — ко всему пути.
        "edge_ids": [e for v in leg_views for e in v["edge_ids"]],
        "polyline": first["polyline"],
        "full_polyline": first["full_polyline"],
        **length_of(best.path, floors),
        "legs": leg_views,
        "steps": steps,
        "clearance": clearance,
        "target_map_version_id": best.floor.version.id,
        "target_floor": best.floor.title,
        "target_cell_id": best.cell_id,
        "target_placement_id": best.placement.id if best.placement else None,
        "target_address": best.floor.graph.addresses[best.cell_id].as_dict(),
        "alternative": _alternative_view(second, floors) if second else None,
        "other_locations": others,
        "blocked_relation_ids": sorted(blocks),
        "warnings": route_warnings(ctx, legs, best.placement, side),
    }


def _metres(value: float, *graphs: SpatialGraph) -> float | None:
    return round(value, 3) if all(g.frame.metric for g in graphs) else None


def _spare(clearance: dict[str, Any]) -> float:
    if clearance["narrowest_m"] is None:
        return float("inf")
    return float(clearance["narrowest_m"] - (clearance["required_m"] or 0))


def _no_way(
    here: RouteFloor, floors: list[RouteFloor], targets: list[tuple[RouteFloor, str, Placement | None]], blocks: frozenset[str]
) -> Conflict:
    if not any(floor.graph.access_points(cell) for floor, cell, _ in targets):
        return Conflict("NO_ACCESS_POINT", "Для этого места не задан подход. Добавьте его в разделе «План»")
    away = {floor.title for floor, _, _ in targets if floor is not here}
    linked = any(transitions(here.graph).keys() & transitions(f.graph).keys() for f in floors if f is not here)
    if len(away) == len({floor.title for floor, _, _ in targets}) and not linked:
        where = ", ".join(f"«{t}»" for t in sorted(away))
        text = f"Предмет находится на другом этаже: {where}. Отметьте лестницу или лифт на картах обоих этажей, тогда маршрут построится"
        return Conflict("OTHER_FLOOR", text)
    return Conflict("NO_ROUTE", "Доступного пути нет", {"blocked_relation_ids": sorted(blocks)})


def length_of(path: Path, floors: list[RouteFloor]) -> dict[str, float | None]:
    """distance_m считается от первого узла карты, total_distance_m — от места, где стоит человек."""
    graphs = [f.graph for f in floors if any(n in f.graph.entities for n in path.nodes)]
    lead = path.edges[0].length if path.nodes[0] == START else 0.0
    return {"distance_m": _metres(path.length - lead, *graphs), "total_distance_m": _metres(path.length, *graphs)}


def _lines(path: Path, graph: SpatialGraph) -> dict[str, Any]:
    lead = path.edges[0] if path.nodes[0] == START else None
    tail = Path(path.nodes[1:], path.edges[1:], 0) if lead else path
    first = graph.entities[tail.nodes[0]].point
    return {
        "edge_ids": [e.id for e in tail.edges],
        "polyline": [list(q) for q in tail.polyline] or [list(first)],
        "distance_m": _metres(tail.length, graph),
        "full_polyline": [list(q) for q in path.polyline] or [list(first)],
        "total_distance_m": _metres(path.length, graph),
    }


def walk(legs: list[tuple[RouteFloor, Leg]], address: Address | None, profile: str) -> tuple[list[dict[str, object]], list[dict[str, Any]]]:
    """Указания подряд по всем этажам и те же части пути для карт."""
    steps: list[dict[str, object]] = []
    views = []
    for index, (floor, leg) in enumerate(legs):
        final = index == len(legs) - 1
        part = describe(floor.graph, leg.path, address if final else None, floor.rack)
        transition = None
        if not final and leg.exit is not None:
            onto = legs[index + 1][0].title
            transition = {**leg.exit.props["transition"], "node_id": leg.exit.id, "to_floor": onto}
            how = "Перейдите по лестнице" if transition["type"] == "stairs" else "Поезжайте на лифте"
            text = f"{how} «{transition['code']}» на другой этаж: {onto}"
            part.append({"type": "transition", "turn": None, "distance_m": None, "to": onto, "text": text})
        steps += [{**step, "floor": floor.title} for step in part]
        required = floor.clearance
        views.append(
            {
                **floor.view(),
                **_lines(leg.path, floor.graph),
                "transition": transition,
                "clearance": {
                    "profile": profile,
                    "required_m": round(required.required, 3) if required else None,
                    "basis": required.basis if required else None,
                    "narrowest_m": _narrowest(floor.around, leg.path) if floor.graph.frame.metric else None,
                },
            }
        )
    return steps, views


def _alternative_view(path: Path, floors: list[RouteFloor]) -> dict[str, Any]:
    legs = split(path, [f.storey for f in floors])
    views = [{**f.view(), **_lines(leg.path, f.graph)} for leg in legs for f in floors if f.storey is leg.storey]
    return {**{k: views[0][k] for k in ("edge_ids", "polyline", "full_polyline")}, **length_of(path, floors), "legs": views}


def start_node(graph: SpatialGraph, node_id: str | None) -> Entity:
    node = graph.entities.get(node_id or "")
    if node is None or node.kind not in PASSABLE:
        raise Invalid("UNKNOWN_START", "Укажите начальную точку, которая есть на карте")
    return node


def start_joins(floor: RouteFloor, point: tuple[float, float], profile: str, closed: frozenset[str]) -> list[Edge]:
    """Выходы из точки только на своём этаже: координаты другого этажа к ней не относятся."""
    graph = floor.graph
    joins = start_edges(graph, floor.storey.network, point, _snap_radius(graph), profile, floor.around, closed)
    if joins:
        return joins
    tight = floor.around.obstructions([point, point], floor.clearance)
    if tight:
        near = tight[0]
        place = "находится за границей помещения" if near.entity_id is None else f"слишком близко к «{near.label}» или внутри него"
        raise Invalid("UNKNOWN_START", f"Выбранная точка {place}. Укажите место в проходе")
    raise Invalid("UNKNOWN_START", f"От выбранной точки нельзя выйти ни на один открытый проход в пределах {START_SNAP_RADIUS_M:g} м")


def _attachment(lead: Edge) -> dict[str, Any]:
    """Куда именно человек выходит: в узел карты или на середину прохода."""
    foot = list(lead.connector[-1])
    if lead.id.startswith(START):
        return {"type": "node", "node_id": lead.target, "relation_id": None, "point": foot}
    return {"type": "passage", "node_id": None, "relation_id": lead.id, "point": foot}


def _alternative(
    here: RouteFloor,
    network: Network,
    path: Path,
    point: tuple[float, float] | None,
    profile: str,
    closed: frozenset[str],
) -> Path | None:
    """Лучший путь, который обходится без одного из проходов основного, включая участок выхода со старта."""
    if point is None:
        return network.second_shortest(path) if path.edges else None
    options = []
    for passage in passages_used(here.graph, path):
        joins = start_edges(here.graph, here.storey.network, point, _snap_radius(here.graph), profile, here.around, closed | {passage})
        found = network.with_start(joins).shortest(START, path.nodes[-1], without_edge=passage)
        if found:
            options.append(found)
    return min(options, key=lambda p: (p.cost, p.nodes), default=None)


def _snap_radius(graph: SpatialGraph) -> float:
    return START_SNAP_RADIUS_M if graph.frame.metric else float("inf")


def _narrowest(around: Surroundings, path: Path) -> float | None:
    gap = around.narrowest(path.polyline) if len(path.polyline) > 1 else None
    return None if gap is None else round(gap, 3)


def route_targets(
    ctx: Ctx,
    version: MapVersion,
    floors: list[RouteFloor],
    product_id: str | None,
    placement_id: str | None,
    cell_id: str | None,
) -> list[tuple[RouteFloor, str, Placement | None]]:
    if sum(x is not None for x in (product_id, placement_id, cell_id)) != 1:
        raise Invalid("TARGET_REQUIRED", "Укажите ровно одну цель: предмет, размещение или ячейку")
    if cell_id:
        found = [(f, cell_id, None) for f in floors if cell_id in f.graph.addresses]
        if not found:
            raise NotFound("CELL_NOT_FOUND", "Ячейки нет на действующих картах")
        return list(found)
    query = select(Placement).where(Placement.space_id == version.space_id, Placement.valid_to.is_(None)).order_by(Placement.id)
    if placement_id:
        placements = list(ctx.session.scalars(query.where(Placement.id == placement_id)))
        if not placements:
            raise Conflict("LOCATION_UNCONFIRMED", "Это размещение больше не действует. Обновите карточку предмета")
    else:
        product = ctx.session.get(ProductType, product_id)
        if product is None or product.space_id != version.space_id:
            raise NotFound("PRODUCT_NOT_FOUND", "Предмет не найден")
        placements = list(ctx.session.scalars(query.where(Placement.product_id == product_id)))
        if not placements:
            pending = ctx.session.scalar(select(func.count()).where(Observation.product_id == product_id, Observation.status == "pending"))
            raise Conflict("LOCATION_UNCONFIRMED", "Подтверждённого места у предмета нет", {"pending_observations": pending})
    placed = [(f, p.cell_id, p) for p in placements for f in floors if p.cell_id in f.graph.addresses]
    if not placed:
        raise Conflict("LOCATION_UNCONFIRMED", "Ячейки с этим предметом нет на действующих картах")
    return list(placed)


def route_warnings(ctx: Ctx, legs: list[tuple[RouteFloor, Leg]], placement: Placement | None, side: str) -> list[str]:
    warnings = ["ACCESS_METHOD_NOT_VERIFIED"]
    if len(legs) > 1:
        warnings.append("TRANSITION_LENGTH_UNKNOWN")
    graphs = [floor.graph for floor, _ in legs]
    if not all(g.frame.metric for g in graphs):
        warnings.append("SCALE_UNKNOWN")
    elif not all(g.frame.scale_verified for g in graphs):
        warnings.append("SCALE_NOT_VERIFIED")
    limits = [floor.clearance for floor, _ in legs]
    if any(c is None for c in limits):
        warnings.append("CLEARANCE_UNKNOWN")
    elif any(c is not None and c.basis != "measured" for c in limits):
        warnings.append("CLEARANCE_ASSUMED")
    if any(r.geometry is None for g in graphs for r in g.of_kind(Kind.RACK)):
        warnings.append("GEOMETRY_NOT_VERIFIED")
    if side == "back":
        warnings.append("ACCESS_FROM_BACK")
    if placement is not None:
        if ctx.clock() - placement.last_verified_at > STALE_AFTER:
            warnings.append("LOCATION_STALE")
        if ctx.session.scalar(
            select(Observation.id).where(Observation.product_id == placement.product_id, Observation.status == "pending").limit(1)
        ):
            warnings.append("PENDING_OBSERVATION")
    return warnings


def rack_detail(ctx: Ctx, version_id: str, rack_id: str, as_of: datetime | None = None) -> dict[str, Any]:
    """Фронтальная схема стеллажа с подтверждённым содержимым ячеек.

    Для действующей карты и черновика без as_of показано нынешнее содержимое. Для архивной версии оно
    восстанавливается по журналу на конец её действия, а адреса берутся из неё самой: иначе сегодняшние
    размещения выглядели бы историческими.
    """
    version = get_version(ctx, version_id)
    moment = _contents_moment(version, as_of)
    graph = load_graph(ctx, version)
    rack = graph.entities.get(rack_id)
    if rack is None or rack.kind != Kind.RACK:
        raise NotFound("RACK_NOT_FOUND", "Стеллаж не найден")
    cells = [e for e in graph.descendants(rack_id) if e.kind == Kind.CELL]
    held = _held_in(ctx, version, {c.id for c in cells}, moment)
    products = {p.id: p for p in ctx.session.scalars(select(ProductType).where(ProductType.id.in_({p["product_id"] for p in held})))}
    contents: dict[str, list[dict[str, Any]]] = {}
    for p in held:
        address = graph.addresses.get(p["cell_id"])
        product = products[p["product_id"]]
        view = {**p, "address": address.as_dict() if address else None, "sku": product.sku, "name": product.name}
        contents.setdefault(p["cell_id"], []).append(view)
    return {
        "rack": entity_view(rack),
        "map_version_id": version.id,
        "map_number": version.number,
        "contents_source": "journal" if moment else "current",
        "contents_as_of": moment or ctx.clock(),
        "sections": [
            {
                **entity_view(section),
                "levels": [
                    {
                        **entity_view(level),
                        "cells": [
                            {**entity_view(cell), "address": str(graph.addresses[cell.id]), "contents": contents.get(cell.id, [])}
                            for cell in graph.children.get(level.id, [])
                        ],
                    }
                    for level in graph.children.get(section.id, [])
                ],
            }
            for section in graph.children.get(rack_id, [])
            if section.kind == Kind.SECTION
        ],
    }


def _contents_moment(version: MapVersion, as_of: datetime | None) -> datetime | None:
    """Момент, на который восстанавливается содержимое; None означает нынешнее состояние."""
    if as_of is None:
        return version.archived_at
    since, until = version.published_at, version.archived_at
    if since is None or as_of < since or (until is not None and as_of > until):
        raise Invalid(
            "AS_OF_OUT_OF_RANGE",
            "Эта версия карты в указанный момент не действовала",
            {"published_at": since.isoformat() if since else None, "archived_at": until.isoformat() if until else None},
        )
    return as_of


def _held_in(ctx: Ctx, version: MapVersion, cells: set[str], moment: datetime | None) -> list[dict[str, Any]]:
    """Размещения в ячейках: открытые сейчас или воспроизведённые по журналу на заданный момент."""
    keys = ("id", "product_id", "cell_id", "quantity", "position", "source", "evidence_id", "valid_from", "last_verified_at")
    if moment is None:
        current = ctx.session.scalars(
            select(Placement).where(Placement.space_id == version.space_id, Placement.valid_to.is_(None), Placement.cell_id.in_(cells))
        )
        rows = [{**{k: getattr(p, k) for k in keys}, "instance_id": p.instance_id} for p in current]
    else:
        # Дата последней проверки журналом не фиксируется отдельно, поэтому в истории её нет.
        replayed, _ = placements_at(ctx, version.space_id, moment)
        rows = [{**{k: p.get(k) for k in keys}, "instance_id": p.get("instance_id")} for p in replayed.values() if p["cell_id"] in cells]
    instances = {
        i.id: i
        for i in ctx.session.scalars(select(ItemInstance).where(ItemInstance.id.in_({r["instance_id"] for r in rows if r["instance_id"]})))
    }
    for row in rows:
        instance_id = row.pop("instance_id")
        row["instance"] = instance_view(instances[instance_id]) if instance_id else None
    return sorted(rows, key=lambda r: (r["cell_id"], r["position"] or "", r["id"]))


def neighbours(ctx: Ctx, version_id: str, entity_id: str) -> list[dict[str, Any]]:
    graph = load_graph(ctx, get_version(ctx, version_id))
    if entity_id not in graph.entities:
        raise NotFound("ENTITY_NOT_FOUND", "Сущность не найдена")
    result = derived_relations(graph, entity_id)
    for relation in result:
        for side in ("source", "target"):
            entity = graph.entities[relation[f"{side}_id"]]
            address = graph.addresses.get(entity.id)
            relation[f"{side}_label"] = str(address) if address else entity.title
    return result


def analytics(ctx: Ctx, space_id: str) -> dict[str, Any]:
    """Только счётчики по сохранённым данным: ни оценок, ни прогнозов."""
    ctx.space(space_id)
    session = ctx.session
    cells = active_addresses(ctx, space_id)
    open_placements = list(session.scalars(select(Placement).where(Placement.space_id == space_id, Placement.valid_to.is_(None))))
    used = {p.cell_id for p in open_placements}
    racks: dict[str, dict[str, int]] = {}
    for cell_id, address in cells.items():
        row = racks.setdefault(address.rack, {"cells": 0, "occupied": 0})
        row["cells"] += 1
        row["occupied"] += cell_id in used
    statuses = dict(
        session.execute(select(Observation.status, func.count()).where(Observation.space_id == space_id).group_by(Observation.status))
        .tuples()
        .all()
    )
    now = ctx.clock()
    stale = sorted((p for p in open_placements if now - p.last_verified_at > STALE_AFTER), key=lambda p: (p.last_verified_at, p.id))
    oldest = list(dict.fromkeys(p.product_id for p in stale))[:ATTENTION]
    unplaced = catalog_search(ctx, space_id, placed=False, limit=ATTENTION)
    cards = {p.id: p for p in session.scalars(select(ProductType).where(ProductType.id.in_(oldest)))}
    return {
        "stale_products": product_views(ctx, space_id, [cards[i] for i in oldest]),
        "unplaced_products": unplaced["items"],
        "products": session.scalar(select(func.count()).where(ProductType.space_id == space_id)),
        "products_without_place": unplaced["total"],
        "open_placements": len(open_placements),
        "stale_placements": len(stale),
        "stale_after_days": STALE_AFTER.days,
        "cells": len(cells),
        "occupied_cells": len(used),
        "racks": [{"rack": k, **v} for k, v in sorted(racks.items())],
        "observations": {s: statuses.get(s, 0) for s in ("pending", "confirmed", "rejected")},
        "blocked_passages": len(blocked_passages(ctx, space_id)),
    }
