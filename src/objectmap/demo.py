"""Демонстрация поиска и маршрута по подготовленной карте."""
from .core import Cell, Item, Point, SpatialMap


def create_demo() -> SpatialMap:
    return SpatialMap(
        nodes={'entrance': Point(0, 0), 'crossing': Point(4, 0), 'rack_a': Point(4, 3), 'rack_b': Point(8, 0)},
        edges=[('entrance', 'crossing'), ('crossing', 'rack_a'), ('crossing', 'rack_b')],
        cells=[Cell('C4', 'R2', 'S1', 'L3', 'C4', 'rack_b')],
        items=[Item('P-014', 'Краска красная', 'C4')],
    )


if __name__ == '__main__':
    result = create_demo().locate('entrance', 'P-014')
    for key, value in result.items():
        print(f'{key}: {value}')
