"""Быстрый план: черновик по размерам комнаты сразу проходим и публикуется."""

import pytest

from objectmap.domain.errors import Invalid
from objectmap.domain.quickplan import Room, capacity, quick_plan
from objectmap.domain.routing import build_network
from objectmap.domain.usg import Kind
from objectmap.domain.validation import publication_issues, structural_issues
from objectmap.infrastructure.db import new_id


@pytest.mark.parametrize("room", [Room(4, 3, 1), Room(6, 5, 2), Room(12, 8, 8), Room(9, 14, 13), Room(5, 5, 3, 1, 1, 1.0, 0.4, 1.5)])
def test_every_rack_is_reachable_with_a_cart(room):
    graph = quick_plan(room, new_id)
    assert not structural_issues(graph)
    assert not [i for i in publication_issues(graph) if i.severity == "error"]
    assert len(graph.addresses) == room.racks * room.levels * room.cells
    entrance = next(e for e in graph.of_kind(Kind.ROUTE_NODE) if e.code == "Вход")
    reached = build_network(graph, profile="cart").costs(entrance.id)
    for cell in graph.addresses:
        assert any(a.id in reached for a in graph.access_points(cell))


def test_too_many_racks_are_refused_with_the_limit():
    room = Room(6, 5, 99)
    rows, columns = capacity(room)
    with pytest.raises(Invalid) as error:
        quick_plan(room, new_id)
    assert error.value.details == {"capacity": rows * columns}
    assert quick_plan(Room(6, 5, rows * columns), new_id)


def test_preview_apply_and_publish(empty_client):
    http = empty_client
    space = http.post("/api/v1/spaces", json={"name": "Моя кладовая"}).json()
    sketch = {"width": 6, "depth": 5, "racks": 3}
    preview = http.post("/api/v1/tools/quick-plan", json=sketch).json()
    assert preview["capacity"] == 4 and sum(e["kind"] == "rack" for e in preview["entities"]) == 3
    crowded = http.post("/api/v1/tools/quick-plan", json={**sketch, "racks": 9}).json()
    assert crowded == {"capacity": 4, "entities": [], "relations": []}

    draft = http.post(f"/api/v1/spaces/{space['id']}/maps", json={"floor_id": space["floors"][0]["id"]}).json()["version"]
    url = f"/api/v1/maps/{draft['id']}"
    body = {**sketch, "expected_revision": draft["revision"]}
    made = http.post(f"{url}/quick-plan", json=body)
    assert made.status_code == 200, made.text
    version = made.json()["version"]
    assert not version["frame"]["scale_verified"]  # расстановка условная, пока её не проверили на месте
    again = http.post(f"{url}/quick-plan", json={**body, "expected_revision": version["revision"]})
    assert again.json()["error"]["code"] == "DRAFT_NOT_EMPTY"
    assert http.post(f"{url}/publish", json={"expected_revision": version["revision"]}).status_code == 200
