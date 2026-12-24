"""Планарная геометрия в локальной правой системе координат этажа.

x вправо, y вверх по плану, z — высота. Единица задаётся рамкой версии карты
(метры либо пиксели, если масштаб неизвестен). Углы — градусы против часовой стрелки.
"""

from __future__ import annotations

import itertools
from collections.abc import Sequence
from math import atan2, cos, degrees, hypot, isfinite, radians, sin

XY = tuple[float, float]
EPS = 1e-6
# Предел координат отсекает значения, на которых евклидово расстояние теряет смысл
# или переполняется (в v0.4 координата 1e308 давала ребро бесконечной длины).
MAX_COORDINATE = 1e6


def is_number(value: object) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and isfinite(value)


def valid_coordinate(value: object) -> bool:
    return is_number(value) and abs(value) <= MAX_COORDINATE  # type: ignore[arg-type]


def distance(a: XY, b: XY) -> float:
    return hypot(a[0] - b[0], a[1] - b[1])


def polyline_length(points: Sequence[XY]) -> float:
    return sum(distance(a, b) for a, b in itertools.pairwise(points))


def _cross(o: XY, a: XY, b: XY) -> float:
    return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])


def point_segment_distance(p: XY, a: XY, b: XY) -> float:
    dx, dy = b[0] - a[0], b[1] - a[1]
    length2 = dx * dx + dy * dy
    if length2 == 0:
        return distance(p, a)
    t = max(0.0, min(1.0, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / length2))
    return distance(p, (a[0] + t * dx, a[1] + t * dy))


def nearest_on_polyline(p: XY, points: Sequence[XY]) -> tuple[int, XY]:
    """Ближайшее к p место ломаной: номер отрезка и сама точка."""
    best: tuple[float, int, XY] | None = None
    for index, (a, b) in enumerate(itertools.pairwise(points)):
        dx, dy = b[0] - a[0], b[1] - a[1]
        length2 = dx * dx + dy * dy
        t = 0.0 if length2 == 0 else max(0.0, min(1.0, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / length2))
        foot = (a[0] + t * dx, a[1] + t * dy)
        if best is None or distance(p, foot) < best[0] - EPS:
            best = (distance(p, foot), index, foot)
    assert best is not None
    return best[1], best[2]


def segments_intersect(a: XY, b: XY, c: XY, d: XY) -> bool:
    """Есть ли у отрезков общая точка, включая касание и наложение."""
    d1, d2, d3, d4 = _cross(c, d, a), _cross(c, d, b), _cross(a, b, c), _cross(a, b, d)
    if ((d1 > 0 > d2) or (d1 < 0 < d2)) and ((d3 > 0 > d4) or (d3 < 0 < d4)):
        return True
    return (
        min(
            point_segment_distance(a, c, d),
            point_segment_distance(b, c, d),
            point_segment_distance(c, a, b),
            point_segment_distance(d, a, b),
        )
        <= EPS
    )


def segment_distance(a: XY, b: XY, c: XY, d: XY) -> float:
    if segments_intersect(a, b, c, d):
        return 0.0
    return min(
        point_segment_distance(a, c, d),
        point_segment_distance(b, c, d),
        point_segment_distance(c, a, b),
        point_segment_distance(d, a, b),
    )


def polygon_area(points: Sequence[XY]) -> float:
    return abs(sum(a[0] * b[1] - b[0] * a[1] for a, b in edges_of(points))) / 2


def edges_of(points: Sequence[XY]) -> list[tuple[XY, XY]]:
    return [(points[i], points[(i + 1) % len(points)]) for i in range(len(points))]


def polygon_is_simple(points: Sequence[XY]) -> bool:
    edges = edges_of(points)
    count = len(edges)
    for i in range(count):
        for j in range(i + 1, count):
            if j == i + 1 or (i == 0 and j == count - 1):
                continue
            if segments_intersect(*edges[i], *edges[j]):
                return False
    return True


def boundary_distance(p: XY, polygon: Sequence[XY]) -> float:
    return min(point_segment_distance(p, a, b) for a, b in edges_of(polygon))


def point_in_polygon(p: XY, polygon: Sequence[XY], include_boundary: bool = True) -> bool:
    if boundary_distance(p, polygon) <= EPS:
        return include_boundary
    inside = False
    for a, b in edges_of(polygon):
        if (a[1] > p[1]) != (b[1] > p[1]) and p[0] < (b[0] - a[0]) * (p[1] - a[1]) / (b[1] - a[1]) + a[0]:
            inside = not inside
    return inside


def segment_enters_polygon(a: XY, b: XY, polygon: Sequence[XY]) -> bool:
    """Проходит ли отрезок через внутренность многоугольника. Скольжение по границе допустимо."""
    cuts = [0.0, 1.0]
    dx, dy = b[0] - a[0], b[1] - a[1]
    length2 = dx * dx + dy * dy
    if length2 == 0:
        return point_in_polygon(a, polygon, include_boundary=False)
    for c, d in edges_of(polygon):
        ex, ey = d[0] - c[0], d[1] - c[1]
        denominator = dx * ey - dy * ex
        if abs(denominator) > 1e-12:
            t = ((c[0] - a[0]) * ey - (c[1] - a[1]) * ex) / denominator
            if 0 < t < 1:
                cuts.append(t)
        else:
            cuts.extend(t for q in (c, d) if 0 < (t := ((q[0] - a[0]) * dx + (q[1] - a[1]) * dy) / length2) < 1)
    cuts.sort()
    for t0, t1 in itertools.pairwise(cuts):
        if (t1 - t0) ** 2 * length2 <= EPS * EPS:
            continue
        t = (t0 + t1) / 2
        if point_in_polygon((a[0] + t * dx, a[1] + t * dy), polygon, include_boundary=False):
            return True
    return False


def polygons_overlap(first: Sequence[XY], second: Sequence[XY]) -> bool:
    """Имеют ли многоугольники общую внутреннюю область. Общая граница перекрытием не считается."""
    if any(segment_enters_polygon(a, b, second) for a, b in edges_of(first)):
        return True
    if any(segment_enters_polygon(a, b, first) for a, b in edges_of(second)):
        return True
    centre = (sum(p[0] for p in first) / len(first), sum(p[1] for p in first) / len(first))
    return point_in_polygon(centre, first, False) and point_in_polygon(centre, second, False)


def to_world(x: float, y: float, rotation: float, local: XY) -> XY:
    angle = radians(rotation)
    return (
        x + local[0] * cos(angle) - local[1] * sin(angle),
        y + local[0] * sin(angle) + local[1] * cos(angle),
    )


def rect_corners(x: float, y: float, rotation: float, left: float, right: float, front: float, back: float) -> list[XY]:
    return [to_world(x, y, rotation, p) for p in ((left, front), (right, front), (right, back), (left, back))]


def turn_angle(a: XY, b: XY, c: XY) -> float:
    """Угол поворота в точке b, градусы: положительный — налево, отрицательный — направо."""
    heading_in = atan2(b[1] - a[1], b[0] - a[0])
    heading_out = atan2(c[1] - b[1], c[0] - b[0])
    delta = degrees(heading_out - heading_in)
    return (delta + 180) % 360 - 180
