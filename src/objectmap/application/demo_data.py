"""Демонстрационные пространства. Все данные синтетические и помечены признаком is_demo."""

from __future__ import annotations

import itertools

from sqlalchemy import select

from ..domain.addressing import rack_template
from ..domain.passability import checked_profiles
from ..domain.usg import Entity, Frame, Kind, Rel, Relation, SpatialGraph
from ..infrastructure.db import Floor, Space, new_id
from . import catalog, maps, memory
from .context import SYSTEM, Ctx, Services
from .demo_pictures import picture

# Артикул, название, категория, описание, свойства, размещения (адрес, количество)
WAREHOUSE_ITEMS = [
    ("P-014", "Краска красная", "Краски", "Эмаль алкидная глянцевая", {"color": "красный", "volume": "2,5 л"}, [("R2/S1/L3/C4", 6)]),
    (
        "P-015",
        "Краска белая",
        "Краски",
        "Водоэмульсионная матовая",
        {"color": "белый", "volume": "10 л"},
        [("R2/S1/L1/C1", 4), ("R3/S1/L1/C2", 8)],
    ),
    ("P-016", "Краска синяя", "Краски", "Эмаль алкидная", {"color": "синий", "volume": "2,5 л"}, [("R2/S1/L3/C3", 5)]),
    ("P-017", "Краска чёрная", "Краски", "Эмаль термостойкая", {"color": "чёрный", "volume": "0,8 л"}, [("R2/S1/L3/C2", 9)]),
    ("P-018", "Грунтовка", "Краски", "Глубокого проникновения", {"volume": "5 л"}, [("R2/S1/L1/C2", 7)]),
    ("P-019", "Лак паркетный", "Краски", "Полуматовый", {"volume": "2,5 л"}, [("R2/S1/L2/C1", 3)]),
    ("P-020", "Растворитель", "Краски", "Уайт-спирит", {"volume": "1 л"}, [("R2/S1/L2/C3", 12)]),
    ("T-001", "Кисть плоская 50 мм", "Малярный инструмент", "Смешанная щетина", {}, [("R2/S1/L2/C4", 30)]),
    ("T-002", "Валик 180 мм", "Малярный инструмент", "Полиакрил", {}, [("R2/S1/L2/C2", 14)]),
    ("T-003", "Лента малярная", "Малярный инструмент", "Ширина 48 мм", {}, [("R1/S1/L2/C1", 40), ("R2/S1/L1/C3", 18)]),
    ("F-101", "Саморез 3,5×35", "Крепёж", "По дереву, чёрный", {"volume": "1000 шт."}, [("R1/S1/L1/C1", 10), ("R3/S1/L2/C1", 6)]),
    ("F-102", "Саморез 4,2×16", "Крепёж", "По металлу", {"volume": "500 шт."}, [("R1/S1/L1/C2", 8)]),
    ("F-103", "Дюбель 6×40", "Крепёж", "Полипропилен", {"volume": "200 шт."}, [("R1/S1/L1/C3", 11)]),
    ("F-104", "Анкер 10×80", "Крепёж", "Клиновой", {"volume": "50 шт."}, [("R1/S1/L1/C4", 5)]),
    ("F-105", "Болт М8×40", "Крепёж", "Оцинкованный", {"volume": "100 шт."}, [("R1/S1/L2/C2", 9)]),
    ("F-106", "Гайка М8", "Крепёж", "Оцинкованная", {"volume": "200 шт."}, [("R1/S1/L2/C3", 9)]),
    ("F-107", "Шайба М8", "Крепёж", "Плоская", {"volume": "200 шт."}, [("R1/S1/L2/C4", 9)]),
    ("E-201", "Кабель ВВГ 3×1,5", "Электрика", "Бухта", {"volume": "100 м"}, [("R3/S1/L1/C1", 2)]),
    ("E-202", "Кабель ВВГ 3×2,5", "Электрика", "Бухта", {"volume": "100 м"}, [("R3/S1/L1/C3", 2)]),
    ("E-203", "Розетка двойная", "Электрика", "С заземлением", {"color": "белый"}, [("R3/S1/L2/C2", 24)]),
    ("E-204", "Выключатель", "Электрика", "Одноклавишный", {"color": "белый"}, [("R3/S1/L2/C3", 26)]),
    ("E-205", "Лампа LED E27", "Электрика", "10 Вт, 4000 К", {}, [("R3/S1/L3/C1", 60)]),
    ("E-206", "Изолента", "Электрика", "ПВХ 19 мм", {"color": "синий"}, [("R3/S1/L3/C2", 35)]),
    ("E-207", "Автомат 16 А", "Электрика", "Однополюсный", {}, [("R3/S1/L3/C3", 15)]),
    ("S-301", "Перчатки рабочие", "Средства защиты", "Хлопок с ПВХ", {}, [("R1/S1/L3/C1", 80)]),
    ("S-302", "Очки защитные", "Средства защиты", "Прозрачные", {}, [("R1/S1/L3/C2", 20)]),
    ("S-303", "Респиратор", "Средства защиты", "Класс FFP2", {}, [("R1/S1/L3/C3", 45)]),
    ("S-304", "Каска строительная", "Средства защиты", "Регулируемая", {"color": "оранжевый"}, [("R1/S1/L3/C4", 12)]),
    ("K-401", "Клей монтажный", "Химия", "Универсальный", {"volume": "300 мл"}, [("R3/S1/L2/C4", 22)]),
    ("K-402", "Герметик силиконовый", "Химия", "Санитарный", {"volume": "280 мл", "color": "прозрачный"}, [("R3/S1/L3/C4", 19)]),
    ("K-403", "Пена монтажная", "Химия", "Всесезонная", {"volume": "750 мл"}, [("R3/S1/L1/C4", 16)]),
    ("D-501", "Дрель аккумуляторная", "Электроинструмент", "18 В, учёт по меткам", {}, []),
]
WORKSHOP_ITEMS = [
    ("M-001", "Ключ рожковый 13", "Ключи", "Хром-ванадий", {"size": "13 мм", "condition": "исправен"}, [("A/S1/L1/C1", 2)]),
    ("M-002", "Ключ рожковый 17", "Ключи", "Хром-ванадий", {"size": "17 мм", "condition": "исправен"}, [("A/S1/L1/C2", 2)]),
    ("M-003", "Штангенциркуль", "Измерение", "0–150 мм", {"size": "150 мм", "condition": "исправен"}, [("A/S1/L2/C1", 1)]),
    ("M-004", "Набор свёрл", "Режущий инструмент", "По металлу", {"material": "HSS", "size": "1–10 мм"}, [("B/S1/L1/C1", 3)]),
    ("M-005", "Напильник плоский", "Режущий инструмент", "", {"size": "200 мм"}, [("B/S1/L1/C2", 4)]),
    ("M-006", "Паяльная станция", "Электроника", "", {"condition": "исправна"}, [("B/S1/L2/C1", 1)]),
]

MEZZANINE_ITEMS = [
    ("B-001", "Подшипник 6204", "Подшипники", "Закрытый, 20×47×14 мм", {}, [("P1/S1/L1/C1", 24)]),
    ("B-002", "Ремень клиновой A-1250", "Ремни", "", {}, [("P1/S1/L2/C2", 6)]),
    ("B-101", "Фильтр масляный", "Фильтры", "", {}, [("M1/S1/L1/C1", 12)]),
    ("B-102", "Фильтр воздушный", "Фильтры", "", {}, [("M1/S1/L2/C1", 8)]),
    ("B-103", "Смазка литиевая", "Химия", "Картридж", {"volume": "400 г"}, [("P1/S1/L1/C2", 10), ("M1/S1/L1/C2", 15)]),
]


class _Plan:
    """Небольшой построитель графа с короткими именами вместо UUID."""

    def __init__(self) -> None:
        self.entities: list[Entity] = []
        self.relations: list[Relation] = []
        self.ids: dict[str, str] = {}

    def add(self, kind: Kind, code: str, name: str, shape: dict[str, object], **props: object) -> None:
        self.ids[code] = new_id()
        self.entities.append(Entity(self.ids[code], kind, code, name, None, dict(shape), dict(props)))

    def node(self, code: str, name: str, x: float, y: float, access: bool = False) -> None:
        self.add(Kind.ACCESS_POINT if access else Kind.ROUTE_NODE, code, name, {"type": "point", "x": x, "y": y})

    def transition(self, code: str, kind: str, name: str, x: float, y: float) -> None:
        self.add(Kind.ROUTE_NODE, code, name, {"type": "point", "x": x, "y": y}, transition={"type": kind, "code": name})

    def connect(self, *codes: str) -> None:
        for a, b in itertools.pairwise(codes):
            self.relations.append(Relation(new_id(), Rel.CONNECTED_TO, self.ids[a], self.ids[b], {}))

    def rack(self, code: str, access: str, **options: object) -> None:
        parts = rack_template(new_id, code=code, **options)  # type: ignore[arg-type]
        self.ids[code] = parts[0].id
        self.entities += parts
        self.relations.append(Relation(new_id(), Rel.ACCESS_VIA, parts[0].id, self.ids[access], {}))

    def graph(self) -> SpatialGraph:
        # Синтетические размеры демонстрации, не рекомендация для настоящей площадки.
        profiles = {
            "walking": {"title": "Пешком", "radius_m": 0.25, "margin_m": 0.05, "basis": "assumed"},
            "cart": {"title": "С тележкой", "radius_m": 0.35, "margin_m": 0.1, "basis": "assumed"},
        }
        return SpatialGraph(Frame("m", True, None, checked_profiles(profiles)), self.entities, self.relations)


def warehouse_graph() -> SpatialGraph:
    """12 × 8 м. Контроль: вход → R2 равен 8 м; при закрытом проходе N2–A2 — 10 м через N3."""
    p = _Plan()
    p.add(
        Kind.ZONE,
        "Склад",
        "Технический склад",
        {"type": "polygon", "points": [[-1, -1], [11, -1], [11, 7], [-1, 7]]},
        zone_type="room",
        contour_confirmed=True,
    )
    outline = [[-1, 0.7], [-1, 7], [11, 7], [11, -1], [-1, -1], [-1, -0.7]]
    p.add(Kind.WALL, "W1", "Наружная стена", {"type": "polyline", "points": outline, "thickness": 0.2}, height_m=3.0)
    p.add(Kind.OBSTACLE, "O1", "Колонна", {"type": "box", "x": 5.6, "y": 5.2, "width": 0.6, "depth": 0.6, "rotation": 0}, height_m=3.0)
    p.node("N1", "Вход", 0, 0)
    p.node("N2", "Центральный перекрёсток", 4, 0)
    p.node("A2", "Подход к R2", 8, 0, access=True)
    p.node("N3", "Поворот к стеллажу R1", 4, 3)
    p.node("A1", "Подход к R1", 2, 3, access=True)
    p.node("N5", "Дальний проход", 8, 3)
    p.node("A3", "Подход к R3", 8, 4, access=True)
    p.connect("N1", "N2", "A2")
    p.connect("N2", "N3", "A1")
    p.connect("N1", "N3", "A2")
    p.connect("N3", "N5", "A2")
    p.connect("N5", "A3")
    size = {"depth": 0.6, "height": 2.4, "sections": 1, "levels": 3, "cells": 4}
    p.rack("R1", "A1", name="Крепёж и защита", x=2, y=4, width=2.4, **size)
    p.rack("R2", "A2", name="Краски", x=9.2, y=0, width=1.6, rotation=270, **size)
    p.rack("R3", "A3", name="Электрика и химия", x=8, y=5.2, width=2.8, **size)
    return p.graph()


def workshop_graph() -> SpatialGraph:
    p = _Plan()
    p.add(
        Kind.ZONE,
        "Мастерская",
        "Учебная мастерская",
        {"type": "polygon", "points": [[0, 0], [6, 0], [6, 5], [0, 5]]},
        zone_type="room",
        contour_confirmed=True,
    )
    p.add(Kind.OBSTACLE, "Верстак", "Верстак", {"type": "box", "x": 3, "y": 2.5, "width": 1.6, "depth": 0.8, "rotation": 0}, height_m=0.9)
    p.node("Дверь", "Дверь", 0.5, 1)
    p.node("Угол", "Угол у окна", 5.2, 1)
    p.node("ТА", "У шкафа A", 1.2, 3.8, access=True)
    p.node("ТБ", "У шкафа B", 4.8, 3.8, access=True)
    p.connect("Дверь", "ТА", "ТБ", "Угол", "Дверь")
    size = {"width": 1.2, "depth": 0.5, "height": 1.8, "sections": 1, "levels": 2, "cells": 2}
    p.rack("A", "ТА", name="Ручной инструмент", x=1.2, y=4.6, **size)
    p.rack("B", "ТБ", name="Электроника и резание", x=4.8, y=4.6, **size)
    return p.graph()


def mezzanine_graphs() -> list[tuple[str, SpatialGraph]]:
    """Цех 10 × 6 м и антресоль над ним. Лестница и лифт отмечены на обоих этажах одинаково."""
    size = {"width": 2.0, "depth": 0.6, "height": 1.8, "sections": 1, "levels": 2, "cells": 2}
    lower, upper = _Plan(), _Plan()
    for p, name in ((lower, "Цех"), (upper, "Антресоль")):
        outline = [[0, 0], [10, 0], [10, 6], [0, 6]]
        p.add(Kind.ZONE, name, name, {"type": "polygon", "points": outline}, zone_type="room", contour_confirmed=True)
        p.transition("ЛС", "stairs", "Лестница", 9, 1)
        p.transition("ЛФ", "elevator", "Лифт", 9, 5)
    lower.node("Вход", "Вход", 1, 1)
    lower.node("Т1", "Середина цеха", 5, 1)
    lower.node("П1", "Подход к P1", 5, 4, access=True)
    lower.connect("Вход", "Т1", "ЛС", "ЛФ", "П1", "Т1")
    lower.rack("P1", "П1", name="Запчасти", x=5, y=5, **size)
    upper.node("П2", "Подход к M1", 4, 4, access=True)
    upper.node("Т2", "Середина антресоли", 4, 1)
    upper.connect("ЛС", "Т2", "П2", "ЛФ", "ЛС")
    upper.rack("M1", "П2", name="Фильтры", x=4, y=5, **size)
    return [("Цех", lower.graph()), ("Антресоль", upper.graph())]


def _fill(ctx: Ctx, space: Space, storeys: list[tuple[str, SpatialGraph]], items: list[tuple[object, ...]]) -> None:
    floors = list(ctx.session.scalars(select(Floor).where(Floor.space_id == space.id)))
    cells: dict[str, str] = {}
    for number, (title, graph) in enumerate(storeys, 1):
        floor = floors[0] if number == 1 else maps.add_floor(ctx, space.id, str(number), title)
        floor.name = title
        maps.install_graph(ctx, space.id, floor.id, graph, "Демонстрационный план")
        cells |= {str(address): cell_id for cell_id, address in graph.addresses.items()}
    for sku, name, category, description, attributes, places in items:
        drawn = picture(str(sku), str(name), attributes.get("color", ""))  # type: ignore[attr-defined]
        data = {
            "sku": sku,
            "name": name,
            "category": category,
            "description": description,
            "attributes": attributes,
            "image_id": catalog.save_media(ctx, space.id, drawn, f"{sku}.png").id,
        }
        product = catalog.create_product(ctx, space.id, data)
        for address, quantity in places:  # type: ignore[attr-defined]
            memory.add_placement(
                ctx, product.id, product.revision, cells[address], quantity, reason="Начальная инвентаризация", source="demo"
            )
        if sku == "D-501":
            for tag, address in (("TAG-0001", "R1/S1/L2/C1"), ("TAG-0002", "R3/S1/L2/C4")):
                instance = catalog.create_instance(ctx, product.id, tag, f"Дрель {tag[-1]}")
                memory.add_placement(
                    ctx, product.id, product.revision, cells[address], 1, instance.id, reason="Начальная инвентаризация", source="demo"
                )


def seed(services: Services) -> list[str]:
    """Создать демонстрационные пространства в пустой базе; существующие данные не затрагиваются."""
    with services.scenario(SYSTEM) as ctx:
        if ctx.session.scalar(select(Space.id).limit(1)):
            return []
        created = []
        for name, profile, storeys, items in (
            ("Технический склад", "warehouse", [("Этаж 1", warehouse_graph())], WAREHOUSE_ITEMS),
            ("Учебная мастерская", "workshop", [("Этаж 1", workshop_graph())], WORKSHOP_ITEMS),
            ("Цех с антресолью", "warehouse", mezzanine_graphs(), MEZZANINE_ITEMS),
        ):
            space = maps.create_space(ctx, name, profile, "Синтетический демонстрационный набор", is_demo=True)
            _fill(ctx, space, storeys, items)  # type: ignore[arg-type]
            created.append(space.id)
        return created
