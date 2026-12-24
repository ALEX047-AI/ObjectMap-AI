"""Проверяемая базовая модель карты, адресации и маршрутов."""
from dataclasses import dataclass
from math import hypot, isfinite

from .domain.routing import Edge, Network


@dataclass(frozen=True)
class Point:
    x: float
    y: float

    def __post_init__(self):
        if not isfinite(self.x) or not isfinite(self.y):
            raise ValueError('Координаты должны быть конечными числами')


@dataclass(frozen=True)
class Cell:
    id: str
    rack: str
    section: str
    level: str
    position: str
    access_node: str

    @property
    def address(self) -> str:
        return f'{self.rack} / {self.section} / {self.level} / {self.position}'


@dataclass(frozen=True)
class Item:
    sku: str
    name: str
    cell_id: str


class SpatialMap:
    def __init__(self, nodes: dict[str, Point], edges: list[tuple[str, str]], cells: list[Cell], items: list[Item]):
        self.nodes = dict(nodes)
        self.adj: dict[str, dict[str, float]] = {name: {} for name in nodes}
        for a, b in edges:
            if a not in nodes or b not in nodes or a == b:
                raise ValueError('Некорректное ребро графа')
            distance = hypot(nodes[a].x - nodes[b].x, nodes[a].y - nodes[b].y)
            if distance <= 0 or not isfinite(distance):
                raise ValueError('Длина ребра должна быть положительной и конечной')
            self.adj[a][b] = distance
            self.adj[b][a] = distance
        self.cells = {cell.id: cell for cell in cells}
        if len(self.cells) != len(cells):
            raise ValueError('Повторяющийся идентификатор ячейки')
        if any(cell.access_node not in nodes for cell in cells):
            raise ValueError('Точка доступа к ячейке отсутствует')
        self.items = {item.sku: item for item in items}
        if len(self.items) != len(items):
            raise ValueError('Повторяющийся артикул')
        if any(item.cell_id not in self.cells for item in items):
            raise ValueError('Товар привязан к несуществующей ячейке')

    def search(self, query: str) -> list[Item]:
        query = query.strip().casefold()
        if not query:
            return []
        return sorted((item for item in self.items.values() if query in item.name.casefold() or query in item.sku.casefold()), key=lambda item: item.sku)

    def route(self, start: str, target: str) -> tuple[list[str], float]:
        if start not in self.nodes or target not in self.nodes:
            raise ValueError('Неизвестная точка маршрута')
        # Маршрутизатор один на всю систему: v0.4 использует ядро SpatialGuide 2.0.
        network = Network(self.nodes, (
            Edge(f'{a}->{b}', a, b, weight) for a, neighbors in self.adj.items() for b, weight in neighbors.items()
        ))
        path = network.shortest(start, target)
        if path is None:
            raise ValueError('Доступного маршрута нет')
        return list(path.nodes), path.cost

    def locate(self, start: str, sku: str) -> dict:
        item = self.items.get(sku)
        if item is None:
            raise ValueError('Товар не найден')
        cell = self.cells[item.cell_id]
        path, distance = self.route(start, cell.access_node)
        return {'sku': sku, 'name': item.name, 'address': cell.address, 'cell_id': cell.id, 'path': path, 'distance_m': round(distance, 3)}
