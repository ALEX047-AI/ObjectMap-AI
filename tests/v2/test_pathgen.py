"""B3: предложение проходов по геометрии. Предложение не сохраняется, пока его не применил человек."""

from dataclasses import replace

import pytest
from conftest import code_of
from test_domain import box, link, node, wall
from test_passability import frame, room

from objectmap.domain.errors import Invalid
from objectmap.domain.passability import Surroundings, clearance_of
from objectmap.domain.pathgen import generate
from objectmap.domain.routing import build_network
from objectmap.domain.usg import Frame, Kind, Rel, SpatialGraph
from objectmap.infrastructure.db import new_id


def plan(*extra, relations=(), radius=0.25, margin=0.05):
    contour = room([0, 0], [10, 0], [10, 6], [0, 6])
    return SpatialGraph(frame(radius, margin), [contour, node("вход", 1, 1), *extra], relations)


def applied(graph, proposal):
    return SpatialGraph(graph.frame, [*graph.entities.values(), *proposal.nodes], [*graph.relations.values(), *proposal.relations])


def problems(proposal):
    return [i.code for i in proposal.warnings]


def test_rack_gets_access_and_a_passable_route():
    graph = plan(box("R", 8, 5, 2, 0.6, kind=Kind.RACK), box("O", 5, 2, 1, 4))
    proposal = generate(graph, "walking", new_id)
    after = applied(graph, proposal)
    access = after.access_points("R")[0]
    around, clearance = Surroundings(after), clearance_of(after, "walking")
    assert build_network(after).shortest("вход", access.id) is not None
    assert all(not around.obstructions(after.edge_polyline(r), clearance) for r in after.of_relation(Rel.CONNECTED_TO))
    assert proposal.reached == proposal.targets == 2 and problems(proposal) == []
    assert access.point[1] < 4.7  # перед фронтом, а не за стеллажом


def test_gap_too_narrow_for_the_profile_is_reported():
    parts = [wall((5, 0), (5, 2.6), thickness=0.1), replace(wall((5, 3.4), (5, 6), thickness=0.1), id="W2", code="W2")]
    rack = box("R", 8, 5, 2, 0.6, kind=Kind.RACK)
    assert generate(plan(rack, *parts), "walking", new_id).reached == 2
    wide = generate(plan(rack, *parts, radius=0.45), "walking", new_id)
    assert wide.reached == 1 and "TARGET_UNREACHABLE" in problems(wide)


def test_existing_network_is_kept_and_not_repeated():
    drawn = plan(node("цель", 9, 1, Kind.ACCESS_POINT), relations=[link("вход", "цель")])
    added = generate(drawn, "walking", new_id)
    assert frozenset(("вход", "цель")) not in {frozenset((r.source_id, r.target_id)) for r in added.relations}
    assert generate(applied(drawn, added), "walking", new_id).relations == []  # повторное предложение ничего не добавляет
    one_way = plan(node("цель", 9, 1, Kind.ACCESS_POINT), relations=[link("вход", "цель", direction="forward")])
    pairs = {frozenset((r.source_id, r.target_id)) for r in generate(one_way, "walking", new_id).relations}
    assert frozenset(("вход", "цель")) not in pairs


def test_backup_way_survives_a_closed_passage():
    graph = plan(node("цель", 9, 1, Kind.ACCESS_POINT), box("O", 5, 3, 2, 2))
    after = applied(graph, generate(graph, "walking", new_id))
    network = build_network(after)
    main = network.shortest("вход", "цель")
    for passage in main.edges:
        assert network.shortest("вход", "цель", without_edge=passage.id) is not None


def test_no_invented_bypass_where_the_room_has_none():
    # Единственный проём шириной 0,8 м: второй линии вдоль того же прохода быть не должно.
    parts = [wall((5, 0), (5, 2.6), thickness=0.1), replace(wall((5, 3.4), (5, 6), thickness=0.1), id="W2", code="W2")]
    graph = plan(node("цель", 9, 3, Kind.ACCESS_POINT), *parts)
    after = applied(graph, generate(graph, "walking", new_id))
    network = build_network(after)
    crossing = [
        r
        for r in after.of_relation(Rel.CONNECTED_TO)
        if min(p[0] for p in after.edge_polyline(r)) < 5 < max(p[0] for p in after.edge_polyline(r))
    ]
    assert len(crossing) == 1
    assert network.shortest("вход", "цель", without_edge=crossing[0].id) is None


@pytest.mark.parametrize(
    ("graph", "code"),
    [
        (SpatialGraph(Frame("px", False), [], []), "SCALE_UNKNOWN"),
        (SpatialGraph(Frame("m", True), [], []), "CLEARANCE_REQUIRED"),
        (SpatialGraph(frame(), [room([0, 0], [5, 0], [5, 5], confirmed=False)], []), "CONTOUR_REQUIRED"),
    ],
)
def test_unknown_area_is_not_crossed(graph, code):
    with pytest.raises(Invalid) as caught:
        generate(graph, "walking", new_id)
    assert caught.value.code == code


def test_proposal_is_not_saved_until_applied(world):
    draft = world.draft()
    url = f"/api/v1/maps/{draft['version']['id']}/propose-paths"
    keep = {world.by_code[c]["id"] for c in ("N1", "A1", "A2", "A3")}
    erase = [{"op": "delete_entity", "id": e["id"]} for e in draft["entities"] if e["kind"] == "route_node" and e["id"] not in keep]
    offer = world.http.post(url, json={"ops": erase}).json()
    assert offer["stats"]["reached"] == offer["stats"]["targets"] == 4 and offer["stats"]["passages"] > 0
    unchanged = world.http.get(f"/api/v1/maps/{draft['version']['id']}").json()
    assert unchanged["version"]["revision"] == draft["version"]["revision"] and len(unchanged["entities"]) == len(draft["entities"])
    saved = world.patch(draft, *erase, *offer["ops"])
    assert saved.status_code == 200, saved.text
    version = saved.json()["version"]
    published = world.http.post(f"/api/v1/maps/{version['id']}/publish", json={"expected_revision": version["revision"]})
    assert published.status_code == 200, published.text
    world.map_id = version["id"]
    assert world.route(product_id=world.product("P-014")["id"]).json()["distance_m"] == 8
    assert code_of(world.http.post(url, json={})) == "MAP_NOT_EDITABLE"
