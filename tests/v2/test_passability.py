"""D01 и D02: ширина прохода и путь от произвольной точки."""

import pytest
from test_domain import box, control_graph, link, node, wall

from objectmap.domain.errors import Invalid
from objectmap.domain.passability import Clearance, Surroundings, checked_profiles, clearance_issues
from objectmap.domain.routing import START, build_network, describe, passages_used, start_edges
from objectmap.domain.usg import Entity, Frame, Kind, SpatialGraph

PERSON = {"walking": {"radius_m": 0.25, "margin_m": 0.05, "basis": "measured"}}


def frame(radius=0.25, margin=0.05):
    return Frame("m", True, None, checked_profiles({"walking": {"radius_m": radius, "margin_m": margin, "basis": "measured"}}))


def room(*points, confirmed=True):
    return Entity("Z", Kind.ZONE, "Z", geometry={"type": "polygon", "points": points}, props={"contour_confirmed": confirmed})


def corridor(gap, **options):
    """Прямой проход A–B длиной 4 м между двумя ящиками с зазором gap."""
    boxes = [box("O1", 2, gap / 2 + 0.5, 1, 1), box("O2", 2, -gap / 2 - 0.5, 1, 1)]
    return SpatialGraph(frame(**options), [node("A", 0, 0), node("B", 4, 0), *boxes], [link("A", "B")])


def length(graph, a="A", b="B", profile="walking"):
    path = build_network(graph, profile=profile).shortest(a, b)
    return None if path is None else round(path.length, 3)


def route(graph, point, target, closed=(), radius=5.0):
    network = build_network(graph, closed)
    return network.with_start(start_edges(graph, network, point, radius, closed=closed)).shortest(START, target)


# ---------- D01: ширина ----------


def test_audit_a01_gap_of_20_cm_is_closed_for_a_person():
    assert length(corridor(0.2)) is None
    assert length(corridor(1.0)) == 4
    # Без заданных габаритов остаётся прежняя проверка осевой линии и явное предупреждение.
    axis_only = SpatialGraph(Frame("m", True), corridor(0.2).entities.values(), corridor(0.2).relations.values())
    assert length(axis_only) == 4
    assert [i.code for i in clearance_issues(axis_only)] == ["CLEARANCE_NOT_SET"]


def test_exact_fit_is_allowed_and_a_millimetre_less_is_not():
    assert length(corridor(0.6)) == 4
    assert length(corridor(0.598)) is None


def test_margin_and_profiles_are_independent():
    graph = corridor(0.8)
    profiles = {"walking": {"radius_m": 0.25, "margin_m": 0.05}, "cart": {"radius_m": 0.35, "margin_m": 0.1}}
    graph = SpatialGraph(Frame("m", True, None, checked_profiles(profiles)), graph.entities.values(), graph.relations.values())
    assert length(graph, profile="walking") == 4
    assert length(graph, profile="cart") is None
    assert [i.code for i in clearance_issues(graph)] == ["EDGE_TOO_NARROW"] * 2


def test_wall_thickness_counts():
    def beside(thickness):
        return SpatialGraph(frame(), [node("A", 0, 0), node("B", 4, 0), wall((0, 0.4), (4, 0.4), thickness=thickness)], [link("A", "B")])

    assert length(beside(0.2)) == 4  # до поверхности 0,30 м
    assert length(beside(0.3)) is None  # 0,25 м


def test_turn_around_a_corner_needs_room():
    def around(via):
        nodes = [node("A", 0, 0), node("B", 4, 4), box("O", 2, 2, 2, 2)]
        return SpatialGraph(frame(), nodes, [link("A", "B", via=via)])

    assert length(around([[3.1, 0.9]])) is None  # срезает угол (3; 1) на 0,14 м
    assert length(around([[3.5, 0.5]])) is not None


def test_wall_end_is_an_obstacle():
    def past(tip):
        return SpatialGraph(frame(), [node("A", 0, 0), node("B", 4, 0), wall((2, 3), (2, tip), thickness=0.1)], [link("A", "B")])

    assert length(past(0.4)) == 4
    assert length(past(0.2)) is None


def test_narrow_access_point_is_unreachable_but_the_route_goes_to_another():
    rack = box("R", 6, 0, 1, 1, kind=Kind.RACK)
    nodes = [node("A", 0, 0), node("near", 5.3, 0, Kind.ACCESS_POINT), node("far", 6, 1.2, Kind.ACCESS_POINT), rack]
    tight = SpatialGraph(frame(), nodes, [link("A", "near"), link("A", "far")])
    assert length(tight, "A", "far") is not None
    assert length(tight, "A", "near") is None  # до стеллажа 0,2 м


def test_blocked_narrow_passage_gives_detour_then_nothing():
    # B–C перегорожен узким местом: остаётся путь через D, 10 м.
    boxes = [box("O1", 6, 0.35, 1, 0.5), box("O2", 6, -0.35, 1, 0.5)]
    graph = control_graph(*boxes, frame=frame())
    assert length(graph, "A", "C") == 10
    assert build_network(graph, {"DC"}).shortest("A", "C") is None


def test_control_distances_survive_with_clearance():
    graph = control_graph(frame=frame())
    assert length(graph, "A", "C") == 8
    assert round(build_network(graph, {"BC"}).shortest("A", "C").length, 3) == 10


def test_confirmed_room_limits_movement():
    outside = [link("A", "B", via=[[2, -3]])]
    nodes = [node("A", 0, 0), node("B", 4, 0)]
    square = [[-1, -1], [5, -1], [5, 5], [-1, 5]]
    assert length(SpatialGraph(frame(), [*nodes, room(*square)], outside)) is None
    assert length(SpatialGraph(frame(), [*nodes, room(*square, confirmed=False)], outside)) is not None
    # Контур ближе полуширины тоже мешает.
    assert length(SpatialGraph(frame(), [*nodes, room([-1, -0.2], [5, -0.2], [5, 5], [-1, 5])], [link("A", "B")])) is None


def test_passage_between_two_confirmed_rooms():
    left = room([-1, -1], [2, -1], [2, 1], [-1, 1])
    right = Entity("Z2", Kind.ZONE, "Z2", geometry={"type": "polygon", "points": [[2, -1], [5, -1], [5, 1], [2, 1]]}, props=left.props)
    assert length(SpatialGraph(frame(), [node("A", 0, 0), node("B", 4, 0), left, right], [link("A", "B")])) == 4


@pytest.mark.parametrize("bad", [{"radius_m": 0}, {"radius_m": -1}, {"radius_m": 4, "margin_m": 2}, {"radius_m": 1, "basis": "guess"}, {}])
def test_bad_profiles(bad):
    with pytest.raises(Invalid):
        checked_profiles({"walking": bad})


def test_pixels_have_no_physical_width():
    graph = SpatialGraph(Frame("px", False, None, PERSON), corridor(0.2).entities.values(), corridor(0.2).relations.values())
    assert length(graph) == 4


def test_narrowest_place_is_reported():
    assert Surroundings(corridor(1.0)).narrowest([(0, 0), (4, 0)]) == pytest.approx(0.5)
    assert Surroundings(corridor(1.0)).obstructions([(0, 0), (4, 0)], Clearance(0.5, 0, "measured")) == []


# ---------- D02: старт ----------


def test_start_on_node_is_the_same_route():
    path = route(control_graph(frame=frame()), (0, 0), "C")
    assert round(path.length, 3) == 8 and path.nodes[1] in ("A", "B")


def test_start_on_edge_goes_the_short_way():
    path = route(control_graph(frame=frame()), (5.6, 0), "C")
    assert round(path.length, 3) == 2.4
    assert path.polyline[0] == (5.6, 0)


def test_start_beside_edge_includes_the_way_to_it():
    path = route(control_graph(frame=frame()), (1, 1), "C", radius=1.2)
    assert path.polyline[0] == (1, 1)
    assert path.length > 7  # путь начинается от человека, а не от узла


def test_nearest_node_may_lead_nowhere():
    """Аудит A02: ближайший узел X не связан с целью, путь обязан начаться с другого."""
    graph = control_graph(node("X", 0.4, -0.8), node("Y", 0.4, -3), relations=[link("X", "Y")], frame=frame())
    path = route(graph, (0.5, -0.7), "C")
    assert "X" not in path.nodes and round(path.length, 2) == round(((3.5**2 + 0.7**2) ** 0.5) + 4, 2)


def test_total_cost_beats_nearest_point():
    """До узла B ближе, но дальше от него к цели только длинный обход."""
    nodes = [node("B", 1, 0), node("F", 1, 9), node("E", 3, 0), node("T", 6, 0)]
    graph = SpatialGraph(frame(), nodes, [link("B", "F"), link("F", "T"), link("E", "T")])
    path = route(graph, (1.5, 0), "T", radius=2)
    assert path.nodes == (START, "E", "T") and round(path.length, 3) == 4.5


def test_start_behind_wall_and_out_of_reach():
    graph = SpatialGraph(frame(), [node("A", 0, 0), node("B", 3, 0), node("T", 6, 0), wall((0.5, -9), (0.5, 9))], [link("B", "T")])
    network = build_network(graph)
    assert {e.target for e in start_edges(graph, network, (1.5, 0), 5)} <= {"B", "T"}
    assert start_edges(graph, network, (1.5, 0), 1) == []
    assert start_edges(graph, network, (0.6, 0), 5) == []  # точка вплотную к стене


def test_one_way_passage_is_not_entered_backwards():
    graph = SpatialGraph(frame(), [node("A", 0, 0), node("B", 6, 0)], [link("A", "B", direction="forward")])
    assert round(route(graph, (3, 0), "B").length, 3) == 3
    assert route(graph, (3, 0), "A") is None


def test_direct_line_does_not_replace_a_closed_passage():
    graph = control_graph(frame=frame())
    path = route(graph, (5.6, 0.2), "C", closed={"BC"})
    assert path is None or "BC" not in passages_used(graph, path)
    # С закрытого прохода выходят поперёк, на соседний открытый, а не по нему самому.
    path = route(graph, (6, 0), "C", closed={"BC"})
    assert path.edges[0].id == "DC"
    assert route(graph, (6, 0), "C", closed={"BC", "DC"}) is None


def test_penalty_is_shared_and_steps_start_at_the_person():
    graph = SpatialGraph(frame(), [node("A", 0, 0), node("B", 8, 0)], [link("A", "B", penalty=4)])
    network = build_network(graph)
    joined = next(e for e in start_edges(graph, network, (6, 1), 1.5) if e.target == "B" and e.id == "AB")
    assert joined.cost == pytest.approx(1 + 2 + 1) and joined.length == pytest.approx(3)
    steps = describe(graph, network.with_start([joined]).shortest(START, "B"), None)
    assert steps[0]["text"] == "Выйдите на проход и пройдите 1 м" and steps[1]["distance_m"] == 2
