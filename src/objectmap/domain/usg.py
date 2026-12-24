"""Unified Spatial Graph — единственная модель пространства ObjectMap AI.

Граф хранит состояние одной версии карты этажа: сущности, связи и рамку координат.
Все проекции (навигационный граф, адреса, 3D-сцена, экспорт, контракт v0.4) строятся
из этого класса, поэтому подсистемы не могут разойтись в представлении пространства.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any

from . import geometry as geo

USG_SCHEMA_VERSION = 1


class Kind(StrEnum):
    ZONE = "zone"
    RACK = "rack"
    SECTION = "section"
    LEVEL = "level"
    CELL = "cell"
    WALL = "wall"
    OBSTACLE = "obstacle"
    ROUTE_NODE = "route_node"
    ACCESS_POINT = "access_point"


class Rel(StrEnum):
    # Хранятся в версии карты.
    CONNECTED_TO = "CONNECTED_TO"
    ACCESS_VIA = "ACCESS_VIA"
    # Выводится из parent_id: единственность активного родителя обеспечена структурой данных.
    CONTAINS = "CONTAINS"
    # Факты ObjectMemory; хранятся в своих таблицах и попадают в проекцию USG.
    LOCATED_AT = "LOCATED_AT"
    OBSERVED_AT = "OBSERVED_AT"
    INSTANCE_OF = "INSTANCE_OF"
    DERIVED_FROM = "DERIVED_FROM"
    # Вычисляются по геометрии, никогда не хранятся.
    NEAR = "NEAR"
    LEFT_OF = "LEFT_OF"
    BELOW = "BELOW"


STORED_RELATIONS = frozenset({Rel.CONNECTED_TO, Rel.ACCESS_VIA})
PASSABLE = frozenset({Kind.ROUTE_NODE, Kind.ACCESS_POINT})
SOLID = frozenset({Kind.RACK, Kind.OBSTACLE, Kind.WALL})

# None означает «непосредственно на этаже».
ALLOWED_PARENTS: dict[Kind, frozenset[Kind | None]] = {
    Kind.ZONE: frozenset({None, Kind.ZONE}),
    Kind.RACK: frozenset({None, Kind.ZONE}),
    Kind.SECTION: frozenset({Kind.RACK}),
    Kind.LEVEL: frozenset({Kind.SECTION}),
    Kind.CELL: frozenset({Kind.LEVEL}),
    Kind.WALL: frozenset({None, Kind.ZONE}),
    Kind.OBSTACLE: frozenset({None, Kind.ZONE}),
    Kind.ROUTE_NODE: frozenset({None, Kind.ZONE}),
    Kind.ACCESS_POINT: frozenset({None, Kind.ZONE}),
}
GEOMETRY_TYPES: dict[Kind, frozenset[str]] = {
    Kind.ZONE: frozenset({"polygon"}),
    Kind.RACK: frozenset({"box"}),
    Kind.WALL: frozenset({"polyline"}),
    Kind.OBSTACLE: frozenset({"polygon", "box"}),
    Kind.ROUTE_NODE: frozenset({"point"}),
    Kind.ACCESS_POINT: frozenset({"point"}),
}
# Размеры внутри стеллажа. None разрешён и означает «не измерено».
DIMENSIONS: dict[Kind, tuple[tuple[str, bool], ...]] = {
    Kind.RACK: (("height_m", True),),
    Kind.OBSTACLE: (("height_m", True),),
    Kind.WALL: (("height_m", True),),
    Kind.SECTION: (("offset_m", False), ("width_m", True)),
    Kind.LEVEL: (("z_m", False), ("height_m", True)),
    Kind.CELL: (("offset_m", False), ("width_m", True)),
}


@dataclass(frozen=True)
class Entity:
    id: str
    kind: Kind
    code: str
    name: str = ""
    parent_id: str | None = None
    geometry: dict[str, Any] | None = None
    props: dict[str, Any] = field(default_factory=dict)

    @property
    def title(self) -> str:
        return self.name or self.code

    @property
    def point(self) -> geo.XY:
        assert self.geometry is not None
        return (float(self.geometry["x"]), float(self.geometry["y"]))


@dataclass(frozen=True)
class Relation:
    id: str
    type: Rel
    source_id: str
    target_id: str
    props: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class Frame:
    """Рамка координат. unit='px' означает, что метрических расстояний не существует."""

    unit: str = "m"
    scale_verified: bool = False
    plan: dict[str, Any] | None = None
    # Габариты профилей движения на этой площадке: {профиль: {title, radius_m, margin_m, basis}}.
    passability: dict[str, dict[str, Any]] = field(default_factory=dict)

    @property
    def metric(self) -> bool:
        return self.unit == "m"

    def as_dict(self) -> dict[str, Any]:
        return {"unit": self.unit, "scale_verified": self.scale_verified, "plan": self.plan, "passability": self.passability}

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Frame:
        return cls(data.get("unit", "m"), bool(data.get("scale_verified", False)), data.get("plan"), data.get("passability") or {})


@dataclass(frozen=True)
class Address:
    rack: str
    section: str
    level: str
    cell: str

    def __str__(self) -> str:
        return f"{self.rack}/{self.section}/{self.level}/{self.cell}"

    def spoken(self, rack: str = "Стеллаж") -> str:
        """«Стеллаж R2, полка 3, место 4»: так адрес произносят. Полный код хранится рядом."""

        def number(code: str, letter: str) -> str:
            return code[1:] if code[:1] == letter and code[1:].isdigit() else code

        section = "" if self.section == "S1" else f", секция {number(self.section, 'S')}"
        return f"{rack} {self.rack}{section}, полка {number(self.level, 'L')}, место {number(self.cell, 'C')}"

    def as_dict(self) -> dict[str, str]:
        return {"rack": self.rack, "section": self.section, "level": self.level, "cell": self.cell, "text": str(self)}


class SpatialGraph:
    """Индексированный снимок одной версии карты."""

    def __init__(self, frame: Frame, entities: Iterable[Entity], relations: Iterable[Relation]) -> None:
        self.frame = frame
        self.entities: dict[str, Entity] = {e.id: e for e in entities}
        self.relations: dict[str, Relation] = {r.id: r for r in relations}
        self.children: dict[str | None, list[Entity]] = {}
        for entity in self.entities.values():
            self.children.setdefault(entity.parent_id, []).append(entity)
        for siblings in self.children.values():
            siblings.sort(key=lambda e: (e.kind, natural_key(e.code), e.id))
        self._addresses: dict[str, Address] | None = None

    def of_kind(self, *kinds: Kind) -> list[Entity]:
        return [e for e in self.entities.values() if e.kind in kinds]

    def of_relation(self, kind: Rel) -> list[Relation]:
        return [r for r in self.relations.values() if r.type == kind]

    def ancestors(self, entity_id: str) -> list[Entity]:
        """Предки от ближайшего к корню. На циклических данных останавливается."""
        found: list[Entity] = []
        seen = {entity_id}
        current = self.entities.get(entity_id)
        while current is not None and current.parent_id is not None and current.parent_id not in seen:
            seen.add(current.parent_id)
            current = self.entities.get(current.parent_id)
            if current is not None:
                found.append(current)
        return found

    def ancestor(self, entity_id: str, kind: Kind) -> Entity | None:
        return next((e for e in self.ancestors(entity_id) if e.kind == kind), None)

    def descendants(self, entity_id: str) -> list[Entity]:
        result: list[Entity] = []
        stack = list(self.children.get(entity_id, []))
        while stack:
            entity = stack.pop()
            result.append(entity)
            stack.extend(self.children.get(entity.id, []))
        return result

    @property
    def addresses(self) -> dict[str, Address]:
        if self._addresses is None:
            self._addresses = {}
            for cell in self.of_kind(Kind.CELL):
                codes = {e.kind: e.code for e in self.ancestors(cell.id)}
                if {Kind.RACK, Kind.SECTION, Kind.LEVEL} <= codes.keys():
                    self._addresses[cell.id] = Address(codes[Kind.RACK], codes[Kind.SECTION], codes[Kind.LEVEL], cell.code)
        return self._addresses

    def footprint(self, entity: Entity) -> list[geo.XY] | None:
        """Контур твёрдого тела, зоны, секции или ячейки на плане; None — размеры неизвестны."""
        if entity.kind in (Kind.SECTION, Kind.LEVEL, Kind.CELL):
            return self._shelf_footprint(entity)
        shape = entity.geometry
        if shape is None:
            return None
        if shape["type"] == "polygon":
            return [(float(p[0]), float(p[1])) for p in shape["points"]]
        if shape["type"] == "box":
            half_w, half_d = shape["width"] / 2, shape["depth"] / 2
            return geo.rect_corners(shape["x"], shape["y"], shape.get("rotation", 0), -half_w, half_w, -half_d, half_d)
        return None

    def shelf_span(self, entity: Entity) -> tuple[float, float] | None:
        """Интервал (левый край, правый край) вдоль фронта стеллажа, метры от левого края."""
        if entity.kind == Kind.SECTION:
            offset, width = entity.props.get("offset_m"), entity.props.get("width_m")
            return None if offset is None or width is None else (offset, offset + width)
        parent = self.entities.get(entity.parent_id or "")
        if parent is None:
            return None
        outer = self.shelf_span(parent)
        if entity.kind == Kind.LEVEL or outer is None:
            return outer
        offset, width = entity.props.get("offset_m"), entity.props.get("width_m")
        return None if offset is None or width is None else (outer[0] + offset, outer[0] + offset + width)

    def height_span(self, entity: Entity) -> tuple[float, float] | None:
        level = entity if entity.kind == Kind.LEVEL else self.ancestor(entity.id, Kind.LEVEL)
        if level is None or level.props.get("z_m") is None or level.props.get("height_m") is None:
            return None
        return (level.props["z_m"], level.props["z_m"] + level.props["height_m"])

    def _shelf_footprint(self, entity: Entity) -> list[geo.XY] | None:
        rack = self.ancestor(entity.id, Kind.RACK)
        span = self.shelf_span(entity)
        if rack is None or rack.geometry is None or span is None:
            return None
        box = rack.geometry
        left = -box["width"] / 2
        return geo.rect_corners(
            box["x"],
            box["y"],
            box.get("rotation", 0),
            left + span[0],
            left + span[1],
            -box["depth"] / 2,
            box["depth"] / 2,
        )

    def access_points(self, entity_id: str) -> list[Entity]:
        """Точки доступа самой сущности либо ближайшего предка, у которого они заданы."""
        for candidate in (entity_id, *(e.id for e in self.ancestors(entity_id))):
            found = [
                self.entities[r.target_id]
                for r in self.of_relation(Rel.ACCESS_VIA)
                if r.source_id == candidate and r.target_id in self.entities
            ]
            if found:
                return sorted(found, key=lambda e: e.id)
        return []

    def edge_polyline(self, relation: Relation) -> list[geo.XY]:
        via = [(float(p[0]), float(p[1])) for p in relation.props.get("via", [])]
        return [self.entities[relation.source_id].point, *via, self.entities[relation.target_id].point]


TRANSITIONS = {"stairs": "лестница", "elevator": "лифт"}


def transition_problem(value: Any) -> str | None:
    if not isinstance(value, dict) or value.get("type") not in TRANSITIONS:
        return "переход между этажами: укажите лестницу или лифт"
    code = value.get("code")
    if not isinstance(code, str) or not code.strip() or len(code) > 60:
        return "переходу между этажами нужно обозначение до 60 символов"
    return None


def transition_of(entity: Entity) -> tuple[str, str] | None:
    """Вид и обозначение перехода; регистр и крайние пробелы значения не имеют."""
    value = entity.props.get("transition")
    if entity.kind not in PASSABLE or not value or transition_problem(value):
        return None
    return value["type"], value["code"].strip().casefold()


def natural_key(text: str) -> tuple[tuple[int, int | str], ...]:
    """Ключ сортировки, при котором R2 идёт раньше R10."""
    parts: list[tuple[int, int | str]] = []
    buffer, numeric = "", False
    for char in text + "\0":
        is_digit = char.isascii() and char.isdigit()
        if buffer and (is_digit != numeric or char == "\0"):
            parts.append((0, int(buffer)) if numeric else (1, buffer.casefold()))
            buffer = ""
        buffer, numeric = buffer + char, is_digit
    return tuple(parts)
