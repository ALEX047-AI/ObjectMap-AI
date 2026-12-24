"""Чистые правила предметной области: геометрия, USG, маршруты, адресация, память."""

import random
from itertools import pairwise, permutations
from math import inf, nan

import pytest

from objectmap.domain import geometry as geo
from objectmap.domain.addressing import derived_relations, rack_template, resolve_address
from objectmap.domain.calibration import attach_plan, calibrate, metres_per_pixel, pixel_to_floor
from objectmap.domain.errors import Invalid
from objectmap.domain.memory import associate, compare_states, normalize_text, replay
from objectmap.domain.routing import Edge, Network, build_network, describe, rack_side
from objectmap.domain.usg import Entity, Frame, Kind, Rel, Relation, SpatialGraph, natural_key
from objectmap.domain.validation import publication_issues, structural_issues

ids = iter(range(10**9))


def nid():
    return f"id-{next(ids):09d}"


def node(name, x, y, kind=Kind.ROUTE_NODE):
    return Entity(name, kind, name, geometry={"type": "point", "x": x, "y": y})


def link(a, b, **props):
    return Relation(f"{a}{b}", Rel.CONNECTED_TO, a, b, props)


def control_graph(*extra_entities, relations=(), frame=None):
    """Контрольная задача из спецификации A3."""
    nodes = [node("A", 0, 0), node("B", 4, 0), node("C", 8, 0, Kind.ACCESS_POINT), node("D", 4, 3)]
    edges = [link("A", "B"), link("B", "C"), link("A", "D"), link("D", "C")]
    return SpatialGraph(frame or Frame("m", True), [*nodes, *extra_entities], [*edges, *relations])


def wall(*points, thickness=0.1):
    return Entity("W", Kind.WALL, "W", geometry={"type": "polyline", "points": [list(p) for p in points], "thickness": thickness})


def box(code, x, y, w, d, rotation=0, kind=Kind.OBSTACLE):
    return Entity(code, kind, code, geometry={"type": "box", "x": x, "y": y, "width": w, "depth": d, "rotation": rotation})


def codes(issues):
    return {i.code for i in issues}


# ---------- Q09, Q10 ----------


def test_control_route_8_then_10_then_none():
    graph = control_graph()
    first = build_network(graph).shortest("A", "C")
    assert first.nodes == ("A", "B", "C") and first.length == pytest.approx(8)
    second = build_network(graph, {"BC"}).shortest("A", "C")
    assert second.nodes == ("A", "D", "C") and second.length == pytest.approx(10)
    assert build_network(graph, {"BC", "DC"}).shortest("A", "C") is None
    assert build_network(graph).second_shortest(first).length == pytest.approx(10)


def test_route_avoids_wall_even_if_edge_is_drawn_through_it():
    graph = control_graph(wall((6, -1), (6, 1)))
    assert "EDGE_CROSSES_SOLID" in codes(publication_issues(graph))
    assert build_network(graph).shortest("A", "C").nodes == ("A", "D", "C")


def test_profile_direction_penalty():
    graph = SpatialGraph(
        Frame(), [node("A", 0, 0), node("B", 1, 0)], [link("A", "B", direction="forward", forbidden_profiles=["cart"], penalty=5)]
    )
    path = build_network(graph).shortest("A", "B")
    assert (path.length, path.cost) == (1, 6)
    assert build_network(graph).shortest("B", "A") is None
    assert build_network(graph, profile="cart").shortest("A", "B") is None


def test_dijkstra_matches_exhaustive_search():
    rng = random.Random(7)
    for _ in range(60):
        names = "abcdef"
        edges = [Edge(f"{a}{b}", a, b, rng.randint(0, 9)) for a in names for b in names if a != b and rng.random() < 0.4]
        cost = {(e.source, e.target): e.cost for e in edges}
        best = min(
            (
                sum(cost[p] for p in pairwise(("a", *middle, "f")))
                for size in range(5)
                for middle in permutations("bcde", size)
                if all(p in cost for p in pairwise(("a", *middle, "f")))
            ),
            default=None,
        )
        found = Network(names, edges).shortest("a", "f")
        assert (found.cost if found else None) == best


def test_equal_routes_are_deterministic():
    edges = [Edge("1", "a", "b", 1), Edge("2", "a", "c", 1), Edge("3", "b", "d", 1), Edge("4", "c", "d", 1)]
    results = {Network("abcd", random.Random(i).sample(edges, 4)).shortest("a", "d").nodes for i in range(20)}
    assert results == {("a", "b", "d")}


def test_steps_do_not_invent_first_turn_and_use_right_handed_plan():
    graph = control_graph()
    steps = describe(graph, build_network(graph, {"BC"}).shortest("A", "C"), None)
    assert steps[0]["turn"] is None and steps[1]["turn"] == "right"  # вверх-вправо, затем вниз-вправо
    pixel = control_graph(frame=Frame("px"))
    assert all(s["distance_m"] is None for s in describe(pixel, build_network(pixel).shortest("A", "C"), None))


def test_rack_side():
    rack = box("R", 0, 0, 2, 1, 270, Kind.RACK)
    sides = {p: rack_side(control_graph(), rack, node("n", *p)) for p in ((-2, 0), (2, 0), (0, 3))}
    assert sides == {(-2, 0): "front", (2, 0): "back", (0, 3): "side"}


# ---------- геометрия и целостность: Q04, Q06 ----------


def test_segment_polygon_edge_cases():
    square = [(0, 0), (2, 0), (2, 2), (0, 2)]
    assert geo.segment_enters_polygon((-1, 1), (3, 1), square)
    assert geo.segment_enters_polygon((0, 0), (2, 2), square)
    assert not geo.segment_enters_polygon((-1, 0), (3, 0), square)  # вдоль стороны
    assert not geo.segment_enters_polygon((-1, 1), (1, 3), square)  # касание угла
    assert geo.segment_enters_polygon((0.5, 1), (1.5, 1), square)  # целиком внутри
    notch = [(0, 0), (4, 0), (4, 4), (2, 1), (0, 4)]
    assert not geo.segment_enters_polygon((1.5, 3.5), (2.5, 3.5), notch)
    assert geo.polygons_overlap(square, square) and not geo.polygons_overlap(square, [(2, 0), (3, 0), (3, 2), (2, 2)])


@pytest.mark.parametrize("value", [nan, inf, -inf, 1e308, "1", None, True])
def test_bad_coordinates_are_structural_errors(value):
    graph = SpatialGraph(Frame(), [node("A", value, 0)], [])
    assert codes(structural_issues(graph)) == {"INVALID_GEOMETRY"}


def test_containment_rules():
    ring = [Entity("a", Kind.ZONE, "a", parent_id="b"), Entity("b", Kind.ZONE, "b", parent_id="a")]
    square = {"type": "polygon", "points": [[0, 0], [1, 0], [1, 1]]}
    ring = [Entity(e.id, e.kind, e.code, "", e.parent_id, square) for e in ring]
    assert codes(structural_issues(SpatialGraph(Frame(), ring, []))) == {"CONTAINMENT_CYCLE"}
    orphan = [Entity("c", Kind.CELL, "C1"), Entity("s", Kind.SECTION, "S", parent_id="missing")]
    assert codes(structural_issues(SpatialGraph(Frame(), orphan, []))) == {"INVALID_PARENT_KIND", "UNKNOWN_PARENT"}


def test_relation_rules():
    a, b = node("A", 0, 0), node("B", 1, 0)
    cases = {
        "DANGLING_RELATION": link("A", "missing"),
        "INVALID_RELATION": link("A", "B", penalty=-1),
        "RELATION_NOT_EDITABLE": Relation("r", Rel.LOCATED_AT, "A", "B"),
    }
    for code, relation in cases.items():
        assert codes(structural_issues(SpatialGraph(Frame(), [a, b], [relation]))) == {code}
    assert structural_issues(SpatialGraph(Frame(), [a, b], [link("A", "A")]))


def test_publication_finds_overlaps_duplicates_and_bounds():
    racks = rack_template(nid, code="R1", x=0, y=0, width=2, depth=1, height=2, levels=2, cells=2)
    twin = rack_template(nid, code="r1", x=1, y=0, width=2, depth=1, height=2)
    graph = SpatialGraph(Frame("m", True), [*racks, *twin, node("inside", 0, 0)], [])
    assert not structural_issues(graph)
    found = codes(publication_issues(graph))
    assert {"DUPLICATE_ADDRESS", "SOLIDS_OVERLAP", "NODE_INSIDE_SOLID", "NO_ACCESS_POINT"} <= found
    wide = [
        Entity(e.id, e.kind, e.code, "", e.parent_id, e.geometry, {**e.props, "width_m": 5}) if e.kind == Kind.CELL else e for e in racks
    ]
    assert {"OUT_OF_BOUNDS", "SHELF_OVERLAP"} <= codes(publication_issues(SpatialGraph(Frame("m", True), wide, [])))


def test_clean_template_has_no_errors():
    rack = rack_template(nid, code="R", x=3, y=3, width=3.1, depth=0.6, height=2.5, rotation=33, sections=3, levels=7, cells=3)
    issues = publication_issues(SpatialGraph(Frame("m", True), rack, []))
    assert [i for i in issues if i.severity == "error"] == []


def test_natural_order():
    assert sorted(["R10", "R2", "R1", "A"], key=natural_key) == ["A", "R1", "R2", "R10"]


# ---------- Q05, Q08 ----------


def test_calibration_scale_and_axis():
    assert metres_per_pixel((0, 0), (200, 0), 4) == 0.02
    frame = attach_plan(Frame(), {"id": "m", "width": 1000, "height": 500}, True)
    assert not frame.metric
    graph = SpatialGraph(frame, [node("A", 100, 100), box("O", 200, 200, 50, 20)], [])
    done = calibrate(graph, (0, 0), (200, 0), 4)
    assert done.frame.metric and done.entities["A"].point == pytest.approx((2, 2))
    assert done.entities["O"].geometry["width"] == pytest.approx(1)
    assert pixel_to_floor(done.frame.plan, (100, 400)) == pytest.approx((2, 2))  # тот же пиксель, что и узел A


def test_calibration_keeps_metric_map_and_rejects_degenerate():
    frame = attach_plan(Frame("m", True), {"id": "m", "width": 100, "height": 100}, False)
    graph = SpatialGraph(frame, [node("A", 5, 5)], [])
    assert calibrate(graph, (0, 0), (100, 0), 10).entities["A"].point == (5, 5)
    for args in (((1, 1), (1, 1), 4), ((0, 0), (200, 0), 0), ((0, 0), (200, 0), nan), ((0, 0), (inf, 0), 1)):
        with pytest.raises(Invalid):
            metres_per_pixel(*args)


def test_address_resolver_never_guesses():
    rack = rack_template(nid, code="R", x=0, y=0, width=2, depth=1, height=2, levels=2, cells=2)
    graph = SpatialGraph(Frame("m", True), rack, [])
    assert resolve_address(graph, -0.5, 0).status == "ambiguous"  # два уровня друг над другом, высоты нет
    exact = resolve_address(graph, -0.5, 0, 1.5)
    assert exact.status == "suggested" and exact.candidates[0].address == "R/S1/L2/C1"
    assert resolve_address(graph, 9, 9, 1).status == "unknown"
    assert resolve_address(graph, 0.02, 0, 1.5, uncertainty=0.1).status == "ambiguous"
    assert resolve_address(SpatialGraph(Frame("px"), rack, []), 0, 0).warnings == ("SCALE_UNKNOWN",)
    flat = rack_template(nid, code="R", x=0, y=0, width=2, depth=1, height=None, levels=2)
    assert resolve_address(SpatialGraph(Frame(), flat, []), 0, 0, 1).status == "ambiguous"


def test_derived_relations_use_rack_front():
    rack = rack_template(nid, code="R", x=0, y=0, width=2, depth=1, height=2, levels=2, cells=2, rotation=180)
    graph = SpatialGraph(Frame("m", True), rack, [])
    cell = {str(a): i for i, a in graph.addresses.items()}
    found = {(r["type"], r["source_id"], r["target_id"]) for r in derived_relations(graph, cell["R/S1/L1/C1"])}
    assert found == {("LEFT_OF", cell["R/S1/L1/C1"], cell["R/S1/L1/C2"]), ("BELOW", cell["R/S1/L1/C1"], cell["R/S1/L2/C1"])}


# ---------- память ----------


def candidate(i, distance=None, age=None, tag=None):
    return {"instance_id": i, "external_id": tag, "distance_m": distance, "age_s": age}


def test_association_two_identical_items_stay_ambiguous():
    same = associate([candidate("a", 1, 10), candidate("b", 1, 10)], external_id=None)
    assert same["status"] == "ambiguous"
    assert associate([candidate("a", 0, 10), candidate("b", 20, 10)], external_id=None)["status"] == "suggested"
    assert associate([candidate("a", None, 10)], external_id=None)["status"] == "ambiguous"
    assert associate([], external_id=None)["status"] == "unknown"


def test_association_tag_beats_geometry_and_excludes_others():
    pool = [candidate("a", 0, 1, "T1"), candidate("b", 50, 1, "T2")]
    assert associate(pool, external_id="T2")["candidates"][0]["instance_id"] == "b"
    assert associate(pool, external_id="T3")["status"] == "unknown"


def test_replay_and_compare():
    p1 = {"id": "1", "product_id": "x", "instance_id": None, "cell_id": "A", "quantity": 5}
    p2 = {**p1, "id": "2", "cell_id": "B"}
    events = [{"seq": 2, "before": [p1], "after": [p2]}, {"seq": 1, "before": [], "after": [p1]}]
    assert replay(events).keys() == {"2"}
    assert [r["status"] for r in compare_states({"1": p1}, {"2": p2})] == ["removed", "added"]
    i1, i2 = ({**p, "instance_id": "i"} for p in (p1, p2))
    assert compare_states({"1": i1}, {"2": i2})[0]["status"] == "moved"


def test_normalize():
    assert normalize_text("  Чёрная   КРАСКА ") == "черная краска"
