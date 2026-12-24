"""Типовой прямоугольный план по нескольким числам: комната, ряды стеллажей, вход и проходы.

Это отправная точка для черновика, а не измеренная карта: расстановка условная, человек правит её на месте.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from math import floor

from .addressing import rack_template
from .errors import Invalid
from .passability import checked_profiles
from .pathgen import generate
from .usg import Entity, Frame, Kind, SpatialGraph

AISLE_M = 1.2
SIDE_M = 0.9
WALL_GAP_M = 0.05
PROFILES = {
    "walking": {"title": "Пешком", "radius_m": 0.25, "margin_m": 0.05, "basis": "assumed"},
    "cart": {"title": "С тележкой", "radius_m": 0.35, "margin_m": 0.1, "basis": "assumed"},
}


@dataclass(frozen=True)
class Room:
    width: float
    depth: float
    racks: int
    levels: int = 4
    cells: int = 4
    rack_width: float = 2.0
    rack_depth: float = 0.6
    rack_height: float = 2.0


def capacity(room: Room) -> tuple[int, int]:
    """Сколько рядов и стеллажей в ряду помещается с проходами 1,2 м перед фронтом и 0,9 м по бокам."""
    rows = floor((room.depth - WALL_GAP_M + 1e-9) / (room.rack_depth + AISLE_M))
    columns = floor((room.width - 2 * SIDE_M + 1e-9) / room.rack_width)
    return max(rows, 0), max(columns, 0)


def quick_plan(room: Room, new_id: Callable[[], str]) -> SpatialGraph:
    rows, columns = capacity(room)
    if room.racks > rows * columns:
        most = rows * columns
        text = f"Помещается не больше {most}: нужны проходы шириной 1,2 м" if most else "Комната мала для стеллажа такого размера"
        raise Invalid("ROOM_TOO_SMALL", text, {"capacity": most})
    outline = [[0, 0], [room.width, 0], [room.width, room.depth], [0, room.depth]]
    shape = {"type": "polygon", "points": outline}
    entities = [Entity(new_id(), Kind.ZONE, "Комната", "", None, shape, {"zone_type": "room", "contour_confirmed": True})]
    entities.append(Entity(new_id(), Kind.ROUTE_NODE, "Вход", "Вход", None, {"type": "point", "x": 0.6, "y": 0.6}, {}))
    left = (room.width - min(columns, room.racks) * room.rack_width) / 2
    for i in range(room.racks):
        row, column = divmod(i, columns)
        entities += rack_template(
            new_id,
            code=f"R{i + 1}",
            x=round(left + (column + 0.5) * room.rack_width, 3),
            y=round(room.depth - WALL_GAP_M - room.rack_depth / 2 - row * (room.rack_depth + AISLE_M), 3),
            width=room.rack_width,
            depth=room.rack_depth,
            height=room.rack_height,
            levels=room.levels,
            cells=room.cells,
        )
    bare = SpatialGraph(Frame("m", False, None, checked_profiles(PROFILES)), entities, [])
    paths = generate(bare, "cart", new_id)
    return SpatialGraph(bare.frame, [*entities, *paths.nodes], paths.relations)
