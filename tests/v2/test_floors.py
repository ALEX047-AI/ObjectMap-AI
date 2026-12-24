"""Маршруты между этажами: лестница и лифт как общие точки карт."""

from dataclasses import replace

import pytest
from conftest import code_of

from objectmap.application.demo_data import mezzanine_graphs
from objectmap.domain.floors import Storey, join, split
from objectmap.domain.routing import build_network
from objectmap.domain.usg import SpatialGraph
from objectmap.domain.validation import publication_issues, structural_issues


class Building:
    def __init__(self, http):
        self.http = http
        self.space = next(s for s in http.get("/api/v1/spaces").json()["items"] if len(s["floors"]) == 2)
        self.sid = self.space["id"]
        self.maps = [http.get(f"/api/v1/maps/{f['active']['id']}").json() for f in self.space["floors"]]

    def node(self, floor, code):
        return next(e for e in self.maps[floor]["entities"] if e["code"] == code)

    def product(self, sku):
        return self.http.get("/api/v1/search", params={"space_id": self.sid, "q": sku}).json()["items"][0]["id"]

    def route(self, sku, floor=0, start="Вход", **extra):
        body = {"map_version_id": self.maps[floor]["version"]["id"], "product_id": self.product(sku), **extra}
        if "start_point" not in extra:
            body["start_node_id"] = self.node(floor, start)["id"]
        return self.http.post("/api/v1/routes/plan", json=body)

    def close(self, floor, a, b):
        ends = {self.node(floor, a)["id"], self.node(floor, b)["id"]}
        relation = next(r["id"] for r in self.maps[floor]["relations"] if {r["source_id"], r["target_id"]} == ends)
        done = self.http.post(f"/api/v1/spaces/{self.sid}/blocks", json={"relation_id": relation, "reason": "ремонт"})
        assert done.status_code == 201

    def edit(self, floor, code, transition):
        """Новая действующая карта этажа, где у точки другой переход."""
        draft = self.http.post(f"/api/v1/spaces/{self.sid}/maps", json={"floor_id": self.space["floors"][floor]["id"]}).json()["version"]
        node = self.node(floor, code)
        node = {**node, "props": {**node["props"], "transition": transition}}
        ops = [{"op": "upsert_entity", "entity": node}]
        url = f"/api/v1/maps/{draft['id']}"
        saved = self.http.patch(url, json={"expected_revision": draft["revision"], "ops": ops})
        assert saved.status_code == 200, saved.text
        issues = self.http.post(f"{url}/validate", json={}).json()["issues"]
        published = self.http.post(f"{url}/publish", json={"expected_revision": saved.json()["version"]["revision"]})
        assert published.status_code == 200, published.text
        self.maps[floor] = self.http.get(url).json()
        return [i["code"] for i in issues]


@pytest.fixture
def building(client):
    return Building(client)


def storeys(profile="walking"):
    return [Storey(name, graph, build_network(graph, (), profile)) for name, graph in mezzanine_graphs()]


def node(storey, code):
    return next(e for e in storey.graph.entities.values() if e.code == code)


def test_demo_floors_are_valid():
    for _, graph in mezzanine_graphs():
        assert not structural_issues(graph)
        assert not [i for i in publication_issues(graph) if i.severity == "error"]


def test_route_goes_up_by_stairs(building):
    route = building.route("B-101").json()
    # Цех: 8 м до лестницы. Антресоль: 5 м до середины и 3 м к стеллажу.
    assert [leg["total_distance_m"] for leg in route["legs"]] == [8, 8]
    assert route["total_distance_m"] == 16 and route["target_floor"] == "Антресоль"
    assert route["legs"][0]["transition"]["type"] == "stairs" and route["legs"][1]["transition"] is None
    assert [leg["map_version_id"] for leg in route["legs"]] == [m["version"]["id"] for m in building.maps]
    assert route["legs"][0]["full_polyline"][-1] == [9, 1] == route["legs"][1]["full_polyline"][0]
    kinds = [s["type"] for s in route["steps"]]
    assert kinds.index("transition") < kinds.index("shelf") == len(kinds) - 1
    assert "TRANSITION_LENGTH_UNKNOWN" in route["warnings"]
    assert route["target_address"]["text"] == "M1/S1/L1/C1"
    # Обход существует и виден по этажам.
    assert route["alternative"] and len(route["alternative"]["legs"]) == 2


def test_cart_takes_the_elevator(building):
    route = building.route("B-101", access_profile="cart").json()
    assert route["legs"][0]["transition"]["type"] == "elevator"


def test_closed_way_to_stairs_switches_to_elevator(building):
    building.close(0, "Т1", "ЛС")
    building.close(0, "ЛС", "ЛФ")
    route = building.route("B-101").json()
    assert route["legs"][0]["transition"]["type"] == "elevator"
    building.close(0, "П1", "ЛФ")
    assert code_of(building.route("B-101")) == "NO_ROUTE"


def test_nearest_place_counts_both_floors(building):
    near = building.route("B-103").json()
    assert near["target_floor"] == "Цех" and len(near["legs"]) == 1
    assert [o["floor"] for o in near["other_locations"]] == ["Антресоль"]
    upstairs = building.route("B-103", floor=1, start="Т2").json()
    assert upstairs["target_floor"] == "Антресоль"


def test_start_point_joins_only_its_own_floor(building):
    route = building.route("B-001", floor=1, start_point=[4, 2]).json()
    assert route["legs"][0]["full_polyline"][0] == [4, 2]
    assert route["map_version_id"] == building.maps[1]["version"]["id"] and route["target_floor"] == "Цех"
    own = {e["id"] for e in building.maps[1]["entities"]}
    assert route["start_node_id"] in own


def test_unlinked_floors_are_explained(building):
    assert building.edit(1, "ЛС", {"type": "stairs", "code": "Другая"}) == ["TRANSITION_NOT_LINKED"]
    assert building.route("B-101").json()["legs"][0]["transition"]["type"] == "elevator"
    building.edit(1, "ЛФ", None)
    assert code_of(building.route("B-101")) == "OTHER_FLOOR"
    assert building.route("B-001").status_code == 200  # свой этаж не пострадал


def test_same_name_of_stairs_and_elevator_is_not_a_link(building):
    building.edit(1, "ЛС", {"type": "elevator", "code": "Лестница"})
    assert building.route("B-101").json()["legs"][0]["transition"]["type"] == "elevator"


@pytest.mark.parametrize("value", [{"type": "ladder", "code": "1"}, {"type": "stairs", "code": " "}, "Лестница"])
def test_bad_transition_is_a_structural_error(value):
    _, graph = mezzanine_graphs()[0]
    stairs = next(e for e in graph.entities.values() if e.code == "ЛС")
    broken = SpatialGraph(
        graph.frame,
        [replace(e, props={"transition": value}) if e is stairs else e for e in graph.entities.values()],
        graph.relations.values(),
    )
    assert structural_issues(broken)


def test_repeated_transition_is_an_error_and_not_a_link():
    lower, upper = storeys()
    twice = [
        replace(e, props={"transition": {"type": "stairs", "code": "лестница "}}) if e.code == "Т1" else e
        for e in lower.graph.entities.values()
    ]
    graph = SpatialGraph(lower.graph.frame, twice, lower.graph.relations.values())
    assert "DUPLICATE_TRANSITION" in [i.code for i in publication_issues(graph)]
    path = join([Storey("a", graph, build_network(graph)), upper], "walking").shortest(node(lower, "Вход").id, node(upper, "П2").id)
    assert ":elevator:" in next(e.id for e in path.edges if e.id.startswith("@floor"))


def test_three_floors_by_elevator_or_by_stairs():
    floors = [storeys()[0], storeys()[1], storeys()[1]]
    start, goal = node(floors[0], "Вход").id, node(floors[2], "П2").id
    direct = split(join(floors, "walking").shortest(start, goal), floors)
    assert [leg.storey for leg in direct] == [floors[0], floors[2]] and direct[0].exit.code == "ЛФ"
    # Без лифта человек поднимается по двум пролётам, пустой средний этаж в пути не показан.
    plain = [
        Storey(
            f.key,
            SpatialGraph(
                f.graph.frame,
                [replace(e, props={}) if e.code == "ЛФ" else e for e in f.graph.entities.values()],
                f.graph.relations.values(),
            ),
            f.network,
        )
        for f in floors
    ]
    climb = split(join(plain, "walking").shortest(start, goal), plain)
    assert [leg.storey for leg in climb] == [plain[0], plain[2]] and climb[0].exit.code == "ЛС"
    assert join(plain, "cart").shortest(start, goal) is None


def test_csv_address_on_two_floors_is_refused(building):
    draft = building.http.post(f"/api/v1/spaces/{building.sid}/maps", json={"floor_id": building.space["floors"][1]["id"]}).json()[
        "version"
    ]
    rack = {**building.node(1, "M1"), "code": "P1"}
    url = f"/api/v1/maps/{draft['id']}"
    saved = building.http.patch(url, json={"expected_revision": draft["revision"], "ops": [{"op": "upsert_entity", "entity": rack}]})
    building.http.post(f"{url}/publish", json={"expected_revision": saved.json()["version"]["revision"]}).raise_for_status()
    body = {"text": "sku;name;address\nB-900;Втулка;P1/S1/L1/C1\n", "dry_run": False}
    report = building.http.post(f"/api/v1/spaces/{building.sid}/import.csv", json=body).json()
    assert [e["code"] for e in report["errors"]] == ["AMBIGUOUS_ADDRESS"] and not report["applied"]


def test_product_places_name_their_floor(building):
    item = building.http.get("/api/v1/search", params={"space_id": building.sid, "q": "B-103"}).json()["items"][0]
    assert {p["floor_id"] for p in item["placements"]} == {f["id"] for f in building.space["floors"]}
