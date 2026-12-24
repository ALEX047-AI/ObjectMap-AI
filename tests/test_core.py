"""Проверки пространственного ядра без внешних зависимостей."""
import unittest
from objectmap.core import Cell, Item, Point, SpatialMap
from objectmap.demo import create_demo


class SpatialCoreTests(unittest.TestCase):
    def test_search(self):
        self.assertEqual([item.sku for item in create_demo().search('КРАСКА')], ['P-014'])
        self.assertEqual(create_demo().search(' '), [])

    def test_route_and_exact_cell(self):
        result = create_demo().locate('entrance', 'P-014')
        self.assertEqual(result['path'], ['entrance', 'crossing', 'rack_b'])
        self.assertEqual(result['distance_m'], 8)
        self.assertEqual(result['address'], 'R2 / S1 / L3 / C4')

    def test_unreachable(self):
        spatial_map = SpatialMap({'a': Point(0, 0), 'b': Point(1, 0)}, [], [], [])
        with self.assertRaisesRegex(ValueError, 'маршрута нет'):
            spatial_map.route('a', 'b')

    def test_invalid_cell_access(self):
        with self.assertRaisesRegex(ValueError, 'Точка доступа'):
            SpatialMap({'a': Point(0, 0)}, [], [Cell('c', 'r', 's', 'l', 'p', 'missing')], [])

    def test_invalid_coordinate(self):
        with self.assertRaises(ValueError):
            Point(float('nan'), 0)


if __name__ == '__main__':
    unittest.main()
