"""Сбор по списку: порядок обхода, честное сравнение и предметы, которые собрать нельзя."""

import itertools
import random

import pytest
from test_floors import Building

from objectmap.domain.tour import EXACT_STOPS, in_listed_order, plan_tour


def plane(seed, count):
    rng = random.Random(seed)
    at = {str(i): (rng.random(), rng.random()) for i in range(count)}
    return lambda a, b: ((at[a][0] - at[b][0]) ** 2 + (at[a][1] - at[b][1]) ** 2) ** 0.5


def length(cost, nodes):
    return sum(cost(a, b) for a, b in itertools.pairwise(nodes))


@pytest.mark.parametrize("seed", range(12))
@pytest.mark.parametrize("finish", [None, "0"])
def test_exact_order_equals_brute_force(seed, finish):
    """Полный перебор порядков и мест даёт ту же длину: часть предметов лежит в двух местах."""
    cost = plane(seed, 12)
    stops = [["1", "7"], ["2"], ["3", "8"], ["4"], ["5"]]
    tail = [finish] if finish else []
    best = min(
        length(cost, ["0", *(places[i] for i in order), *tail])
        for places in itertools.product(*stops)
        for order in itertools.permutations(range(len(stops)))
    )
    tour = plan_tour("0", stops, cost, finish)
    assert tour.exact
    assert tour.cost == pytest.approx(best)
    assert length(cost, ["0", *tour.places, *tail]) == pytest.approx(best)
    assert sorted(tour.order) == list(range(len(stops)))


def test_long_list_is_marked_as_approximate_and_beats_the_listed_order():
    cost = plane(1, 30)
    stops = [[str(i)] for i in range(1, 25)]
    tour = plan_tour("0", stops, cost)
    assert len(stops) > EXACT_STOPS and not tour.exact
    assert tour.cost < length(cost, ["0", *in_listed_order("0", stops, cost)])


def test_unreachable_stop_gives_no_tour():
    assert plan_tour("a", [["b"], ["c"]], lambda x, y: float("inf") if "c" in (x, y) else 1.0) is None


def collect(world, *skus, **extra):
    body = {"map_version_id": world.map_id, "product_ids": [world.product(s)["id"] for s in skus], **extra}
    if "start_point" not in extra:
        body.setdefault("start_node_id", world.by_code["N1"]["id"])
    return world.http.post("/api/v1/routes/tour", json=body)


def test_every_item_is_visited_once_and_legs_join(world):
    done = collect(world, "E-205", "S-301", "P-014", "F-101").json()
    assert sorted(s["product"]["sku"] for s in done["stops"]) == ["E-205", "F-101", "P-014", "S-301"]
    assert done["exact"] and done["skipped"] == []
    assert done["total_distance_m"] <= done["listed_distance_m"]
    assert done["total_distance_m"] == pytest.approx(sum(s["total_distance_m"] for s in done["stops"]))
    for a, b in itertools.pairwise(done["stops"]):
        assert a["legs"][-1]["full_polyline"][-1] == b["legs"][0]["full_polyline"][0]
    assert all(s["steps"][-1]["text"] for s in done["stops"])


def test_first_leg_equals_ordinary_route(world):
    only = collect(world, "P-014").json()
    assert only["total_distance_m"] == pytest.approx(world.route(product_id=world.product("P-014")["id"]).json()["distance_m"])


def test_item_without_place_is_reported_not_hidden(world):
    lost = world.http.post(f"/api/v1/spaces/{world.sid}/products", json={"sku": "X-1", "name": "Без места"}).json()
    done = collect(world, "P-014", "X-1").json()
    assert [s["product"]["sku"] for s in done["stops"]] == ["P-014"]
    assert done["skipped"] == [
        {"product": {"id": lost["id"], "sku": "X-1", "name": "Без места", "image_id": None}, "reason": "LOCATION_UNCONFIRMED"}
    ]
    nothing = collect(world, "X-1")
    assert nothing.status_code == 409 and nothing.json()["error"]["code"] == "NOTHING_TO_COLLECT"


def test_finish_point_is_part_of_the_plan(world):
    done = collect(world, "P-014", "S-301", finish_node_id=world.by_code["N1"]["id"]).json()
    home = world.by_code["N1"]["geometry"]
    assert done["back"]["legs"][-1]["full_polyline"][-1] == [home["x"], home["y"]]
    stops = sum(s["distance_m"] for s in done["stops"])
    assert done["total_distance_m"] == pytest.approx(stops + done["back"]["distance_m"])


def test_foreign_and_unknown_products_are_refused(world):
    other = world.http.get("/api/v1/spaces").json()["items"][1]["id"]
    foreign = world.http.get("/api/v1/search", params={"space_id": other}).json()["items"][0]["id"]
    body = {"map_version_id": world.map_id, "product_ids": [foreign], "start_node_id": world.by_code["N1"]["id"]}
    assert world.http.post("/api/v1/routes/tour", json=body).status_code == 404


def test_tour_goes_through_floors(client):
    b = Building(client)
    body = {
        "map_version_id": b.maps[0]["version"]["id"],
        "start_node_id": b.node(0, "Вход")["id"],
        "product_ids": [b.product("B-101"), b.product("B-001"), b.product("B-102")],
    }
    done = client.post("/api/v1/routes/tour", json=body).json()
    assert len(done["stops"]) == 3
    assert "TRANSITION_LENGTH_UNKNOWN" in done["warnings"]
    floors = [s["legs"][-1]["floor"] for s in done["stops"]]
    assert floors == sorted(floors, key=floors.index) and len(set(floors)) == 2  # этажи не чередуются


def test_start_from_a_point(world):
    home = world.by_code["N1"]["geometry"]
    done = collect(world, "P-014", "S-301", start_point=[home["x"], home["y"]])
    assert done.status_code == 200, done.text
    # Из точки можно выйти прямо на середину видимого прохода, поэтому путь не длиннее пути от узла.
    assert 0 < done.json()["total_distance_m"] <= collect(world, "P-014", "S-301").json()["total_distance_m"]
