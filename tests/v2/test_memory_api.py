"""Каталог, маршруты, наблюдения, история."""

import threading
from itertools import pairwise

import pytest
from conftest import code_of
from sqlalchemy import text
from sqlalchemy.exc import DatabaseError


def move_paint(world, target="R3/S1/L3/C4", key=None):
    paint = world.product("P-014")
    seen = world.observe(product_id=paint["id"], cell_id=world.cells[target]).json()
    return paint, seen, world.confirm(seen, "move", key)


# ---------- Q07 ----------


def search(world, **params):
    return world.http.get("/api/v1/search", params={"space_id": world.sid, **params}).json()


def test_search_rules(world):
    assert search(world, q="p-014")["items"][0]["sku"] == "P-014"
    assert {p["sku"] for p in search(world, q="КРАСКА черная")["items"]} == {"P-017"}
    assert {p["sku"] for p in search(world, q="красный")["items"]} == {"P-014"}
    assert search(world, q="нет такого") == {"items": [], "total": 0, "next_offset": None, "corrected": None}
    assert search(world, q="%")["total"] == 0 and search(world, q="_")["total"] == 0
    white = search(world, q="P-015")["items"][0]
    assert [p["address"]["text"] for p in white["placements"]] == ["R2/S1/L1/C1", "R3/S1/L1/C2"] and white["total_quantity"] == 12
    assert {p["sku"] for p in search(world, category="Краски", rack="R3")["items"]} == {"P-015"}
    assert search(world, level="L3", rack="R2")["total"] == 3


def test_search_forgives_typos_but_not_in_codes(world):
    def found(q, **params):
        r = search(world, q=q, **params)
        return [p["sku"] for p in r["items"]], (r["corrected"] or {}).get("kind")

    assert found("гермитик") == (["K-402"], "typo")
    assert found("респиартор") == (["S-303"], "typo")
    assert found("кравка чёрная") == (["P-017"], "typo")
    assert found("rhfcrf rhfcyfz") == (["P-014"], "layout")
    assert found("краска чёрная") == (["P-017"], None)
    # Код с ошибкой не подменяется похожим: это был бы другой предмет.
    assert found("P-099") == ([], None) and found("краска P-0144") == ([], None)
    assert found("гермитик", rack="R1") == ([], None)
    first = search(world, q="крассках", limit=2)
    assert first["corrected"] is None or first["total"] >= len(first["items"])


def test_search_pages_cover_everything_once(world):
    seen, offset = [], 0
    while offset is not None:
        page = search(world, limit=7, offset=offset)
        seen += [p["sku"] for p in page["items"]]
        offset = page["next_offset"]
    assert len(seen) == len(set(seen)) == page["total"]


def test_product_crud(world):
    url = f"/api/v1/spaces/{world.sid}/products"
    new = world.http.post(url, json={"sku": "X-1", "name": "Тест"}).json()
    assert code_of(world.http.post(url, json={"sku": "x-1", "name": "Дубль"})) == "SKU_EXISTS"
    changed = world.http.patch(f"/api/v1/products/{new['id']}", json={"expected_revision": 1, "name": "Щётка"}).json()
    assert changed["name"] == "Щётка" and search(world, q="щетка")["total"] == 1
    assert code_of(world.http.patch(f"/api/v1/products/{new['id']}", json={"expected_revision": 1, "name": "Б"})) == "REVISION_CONFLICT"
    assert world.http.delete(f"/api/v1/products/{new['id']}").status_code == 204
    assert code_of(world.http.delete(f"/api/v1/products/{world.product('P-014')['id']}")) == "PRODUCT_HAS_HISTORY"
    assert world.http.post(url, json={"sku": "X-2", "name": "Т", "extra": 1}).status_code == 422


def test_placement_quantity_rules(world):
    paint = world.product("P-014")
    place = paint["placements"][0]
    url = f"/api/v1/placements/{place['id']}"
    split = {"expected_revision": paint["revision"], "cell_id": world.cells["R1/S1/L1/C1"], "quantity": 2}
    assert code_of(world.http.patch(url, json={**split, "quantity": 99})) == "INVALID_QUANTITY"
    after = world.http.patch(url, json=split).json()
    assert {p["address"]["text"]: p["quantity"] for p in after["placements"]} == {"R1/S1/L1/C1": 2, "R2/S1/L3/C4": 4}
    assert code_of(world.http.patch(url, json=split)) == "REVISION_CONFLICT"
    assert code_of(world.http.patch(url, json={**split, "expected_revision": after["revision"]})) == "PLACEMENT_CLOSED"
    body = {"product_id": paint["id"], "expected_revision": after["revision"], "cell_id": world.cells["R1/S1/L1/C1"], "quantity": 0}
    assert code_of(world.http.post("/api/v1/placements", json=body)) == "INVALID_QUANTITY"
    back = after["placements"][0]
    body = {"expected_revision": after["revision"], "cell_id": world.cells["R2/S1/L3/C4"]}
    merged = world.http.patch(f"/api/v1/placements/{back['id']}", json=body).json()
    assert [p["quantity"] for p in merged["placements"]] == [6]
    assert world.integrity()["ok"]


# ---------- Q09, Q11, Q12 ----------


def test_route_block_and_reroute(world):
    paint = world.product("P-014")["id"]
    route = world.route(product_id=paint).json()
    assert route["distance_m"] == 8 and route["target_address"]["text"] == "R2/S1/L3/C4" and route["access_side"] == "front"
    assert route["polyline"][-1] == [8, 0] and route["steps"][-1]["type"] == "shelf"
    assert route["alternative"]["distance_m"] == 10 and route["map_version_id"] == world.map_id
    blocks = f"/api/v1/spaces/{world.sid}/blocks"
    for pair, expected in ((("N2", "A2"), 10), (("N3", "A2"), 12), (("N5", "A2"), None)):
        assert world.http.post(blocks, json={"relation_id": world.edge(*pair), "reason": "ремонт"}).status_code == 201
        answer = world.route(product_id=paint)
        if expected:
            assert answer.json()["distance_m"] == expected
        else:
            assert answer.status_code == 409 and code_of(answer) == "NO_ROUTE"
    assert code_of(world.http.post(blocks, json={"relation_id": world.edge("N2", "A2")})) == "PASSAGE_ALREADY_BLOCKED"
    assert world.http.delete(f"{blocks}/{world.edge('N2', 'A2')}").status_code == 204
    assert world.route(product_id=paint).json()["distance_m"] == 8


def test_route_picks_nearest_of_several_places(world):
    white = world.product("P-015")["id"]
    near = world.route("N1", product_id=white).json()
    far = world.route("A3", product_id=white).json()
    assert near["target_address"]["rack"] == "R2" and [o["address"] for o in near["other_locations"]] == ["R3/S1/L1/C2"]
    assert far["target_address"]["rack"] == "R3" and far["distance_m"] == 0


def test_route_errors(world):
    paint = world.product("P-014")["id"]
    base = {"map_version_id": world.map_id}
    post = lambda **b: world.http.post("/api/v1/routes/plan", json={**base, **b})  # noqa: E731
    assert code_of(post(product_id=paint)) == "UNKNOWN_START"
    assert code_of(post(product_id=paint, start_node_id=world.by_code["R1"]["id"])) == "UNKNOWN_START"
    assert code_of(post(product_id=paint, start_point=[500, 500])) == "UNKNOWN_START"
    assert code_of(post(start_node_id=world.by_code["N1"]["id"])) == "TARGET_REQUIRED"
    lost = world.http.post(f"/api/v1/spaces/{world.sid}/products", json={"sku": "Z", "name": "Без места"}).json()
    assert code_of(world.route(product_id=lost["id"])) == "LOCATION_UNCONFIRMED"


def test_route_from_a_point_is_complete(world):
    """D02: длина и линия начинаются там, где стоит человек, прежние поля сохраняют смысл."""
    paint = world.product("P-014")["id"]
    here = [0.3, 0.2]
    r = world.http.post("/api/v1/routes/plan", json={"map_version_id": world.map_id, "product_id": paint, "start_point": here})
    route = r.json()
    assert r.status_code == 200, r.text
    assert route["full_polyline"][0] == here and route["full_polyline"][-1] == route["polyline"][-1]
    line = route["full_polyline"]
    length = sum(((a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2) ** 0.5 for a, b in pairwise(line))
    assert abs(length - route["total_distance_m"]) <= 0.05
    assert abs(route["start_snap_m"] + route["distance_m"] - route["total_distance_m"]) <= 0.1
    assert route["start_connector_polyline"][0] == here
    assert route["start_attachment"]["point"] == route["start_connector_polyline"][-1]
    assert abs(sum(s["distance_m"] or 0 for s in route["steps"]) - route["total_distance_m"]) <= 0.3
    assert route["alternative"]["full_polyline"][0] == here
    assert "CLEARANCE_ASSUMED" in route["warnings"] and route["clearance"]["required_m"] == 0.3
    # Из узла оба набора полей совпадают.
    plain = world.route(product_id=paint).json()
    assert plain["total_distance_m"] == plain["distance_m"] and plain["full_polyline"] == plain["polyline"]
    assert plain["start_attachment"] is None and plain["start_connector_polyline"] == []


def test_passability_is_a_property_of_the_map_version(world):
    paint = world.product("P-014")["id"]
    draft = world.draft()
    url = f"/api/v1/maps/{draft['version']['id']}/passability"
    wide = {"walking": {"title": "Погрузчик", "radius_m": 1.4, "margin_m": 0.1, "basis": "measured"}}
    assert world.http.put(url, json={"expected_revision": 99, "profiles": wide}).status_code == 409
    assert (
        world.http.put(url, json={"expected_revision": draft["version"]["revision"], "profiles": {"walking": {"radius_m": 0}}}).status_code
        == 422
    )
    saved = world.http.put(url, json={"expected_revision": draft["version"]["revision"], "profiles": wide}).json()["version"]
    issues = world.http.post(f"/api/v1/maps/{saved['id']}/validate", json={"ops": []}).json()["issues"]
    assert {i["severity"] for i in issues if i["code"] == "EDGE_TOO_NARROW"} == {"warning"}
    assert world.route(product_id=paint).status_code == 200  # действующая карта не изменилась
    world.http.post(f"/api/v1/maps/{saved['id']}/publish", json={"expected_revision": saved["revision"]}).raise_for_status()
    world.map_id = saved["id"]
    assert code_of(world.route(product_id=paint)) == "NO_ROUTE"
    assert world.http.put(url, json={"expected_revision": saved["revision"], "profiles": {}}).status_code == 409


def test_archived_rack_shows_its_own_history(world):
    """D04: размещения после архивации и новые имена ячеек не попадают в старую версию."""
    old, rack_id = world.map_id, world.by_code["R2"]["id"]
    source = world.cells["R2/S1/L3/C4"]
    other = world.cells["R2/S1/L1/C1"]

    def skus(map_id, cell_id, **params):
        detail = world.http.get(f"/api/v1/maps/{map_id}/racks/{rack_id}", params=params).json()
        cells = {c["id"]: c for s in detail["sections"] for level in s["levels"] for c in level["cells"]}
        return detail, cells[cell_id]["address"], [c["sku"] for c in cells[cell_id]["contents"]]

    detail, _, before = skus(old, source)
    assert detail["contents_source"] == "current" and "P-014" in before
    draft = world.draft()
    cell = next(e for e in draft["entities"] if e["id"] == source)
    draft = world.patch(draft, {"op": "upsert_entity", "entity": {**cell, "code": "C9"}}).json()["version"]
    published = world.http.post(f"/api/v1/maps/{draft['id']}/publish", json={"expected_revision": draft["revision"]})
    assert published.status_code == 200, published.text
    seen = world.observe(product_id=world.product("P-014")["id"], cell_id=other).json()
    moved = world.confirm(seen, "move")
    assert moved.status_code == 200, moved.text

    detail, address, contents = skus(old, source)
    assert (detail["contents_source"], address, contents) == ("journal", "R2/S1/L3/C4", before)
    assert detail["contents_as_of"] == world.http.get(f"/api/v1/maps/{old}").json()["version"]["archived_at"]
    assert "P-014" not in skus(old, other)[2]
    detail, address, contents = skus(draft["id"], source)
    assert detail["contents_source"] == "current" and address == "R2/S1/L3/C9" and "P-014" not in contents
    assert "P-014" in skus(draft["id"], other)[2]
    # Действующая карта на момент её публикации — ещё до переноса.
    since = published.json()["published_at"]
    assert "P-014" in skus(draft["id"], source, as_of=since)[2]
    late = world.http.get(f"/api/v1/maps/{old}/racks/{rack_id}", params={"as_of": "2999-01-01T00:00:00Z"})
    assert code_of(late) == "AS_OF_OUT_OF_RANGE"


# ---------- Q14–Q18 ----------


def test_observation_alone_changes_nothing(world):
    paint = world.product("P-014")
    seen = world.observe(product_id=paint["id"], cell_id=world.cells["R1/S1/L1/C1"])
    assert seen.status_code == 201 and seen.json()["status"] == "pending"
    after = world.product("P-014")
    assert after["placements"] == paint["placements"] and after["revision"] == paint["revision"] and after["pending_observations"] == 1
    route = world.route(product_id=paint["id"]).json()
    assert route["distance_m"] == 8 and "PENDING_OBSERVATION" in route["warnings"]


def test_confirmed_move_updates_history_and_route(world):
    before = world.http.get("/api/v1/snapshots", params={"space_id": world.sid}).json()
    paint, seen, response = move_paint(world)
    event = response.json()["event"]
    assert event["kind"] == "moved" and event["before"][0]["address"] == "R2/S1/L3/C4" and event["after"][0]["address"] == "R3/S1/L3/C4"
    assert world.route(product_id=paint["id"]).json()["target_address"]["rack"] == "R3"
    past = world.http.get("/api/v1/snapshots", params={"space_id": world.sid, "as_of": before["as_of"]}).json()
    assert past["placements"] == before["placements"]
    now = world.http.get("/api/v1/snapshots", params={"space_id": world.sid}).json()
    assert [p["address"] for p in now["placements"] if p["product"]["sku"] == "P-014"] == ["R3/S1/L3/C4"]
    params = {"space_id": world.sid, "start": before["as_of"], "end": now["as_of"]}
    diff = world.http.get("/api/v1/snapshots/compare", params=params).json()
    assert sorted(i["status"] for i in diff["items"]) == ["added", "removed"]
    changes = world.http.get("/api/v1/changes", params={"space_id": world.sid, "product_id": paint["id"]}).json()["items"]
    assert [c["kind"] for c in changes] == ["moved", "placed"] and changes[0]["evidence_id"] == seen["id"]
    assert world.integrity()["ok"]


def test_confirm_is_idempotent(world):
    paint, seen, first = move_paint(world, key="same-key-1")
    second = world.confirm(seen, "move", "same-key-1")
    assert second.json() == {**first.json(), "replayed": True}
    assert code_of(world.confirm(seen, "add", "same-key-1")) == "IDEMPOTENCY_MISMATCH"
    assert code_of(world.confirm(seen, "move", "other-key")) == "ALREADY_REVIEWED"
    history = world.http.get("/api/v1/changes", params={"space_id": world.sid, "product_id": paint["id"]}).json()["items"]
    assert len(history) == 2


def test_parallel_confirmations_create_one_event(world):
    paint = world.product("P-014")
    seen = world.observe(product_id=paint["id"], cell_id=world.cells["R3/S1/L3/C4"]).json()
    codes = []
    threads = [
        threading.Thread(target=lambda k=k: codes.append(world.confirm(seen, "move", f"parallel-{k}").status_code)) for k in range(6)
    ]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert sorted(codes) == [200, 409, 409, 409, 409, 409]
    assert world.integrity()["ok"]


def test_stale_revision_blocks_confirmation(world):
    paint = world.product("P-014")
    seen = world.observe(product_id=paint["id"], cell_id=world.cells["R3/S1/L3/C4"]).json()
    world.http.patch(f"/api/v1/products/{paint['id']}", json={"expected_revision": paint["revision"], "name": "Краска алая"})
    assert code_of(world.confirm(seen, "move")) == "REVISION_CONFLICT"
    assert world.http.get("/api/v1/observations", params={"space_id": world.sid}).json()["items"][0]["status"] == "pending"


def test_not_seen_is_not_disappearance(world):
    paint = world.product("P-014")
    missing = world.observe(product_id=paint["id"], cell_id=world.cells["R2/S1/L3/C4"], kind="not_seen").json()
    assert world.product("P-014")["placements"] == paint["placements"]
    assert code_of(world.confirm(missing, "move")) == "ACTION_MISMATCH"
    assert world.confirm(missing, "remove", reason="проверено дважды").status_code == 200
    assert world.product("P-014")["placements"] == []


def test_ambiguous_source_requires_choice(world):
    white = world.product("P-015")
    seen = world.observe(product_id=white["id"], cell_id=world.cells["R1/S1/L1/C1"]).json()
    refused = world.confirm(seen, "move")
    assert code_of(refused) == "AMBIGUOUS_SOURCE" and len(refused.json()["error"]["details"]["placement_ids"]) == 2
    done = world.confirm(seen, "move", from_placement_id=white["placements"][1]["id"], quantity=3)
    assert done.status_code == 200
    places = {p["address"]["text"]: p["quantity"] for p in world.product("P-015")["placements"]}
    assert places == {"R1/S1/L1/C1": 3, "R2/S1/L1/C1": 4, "R3/S1/L1/C2": 5}


def test_verify_updates_freshness_only(world):
    paint = world.product("P-014")
    seen = world.observe(product_id=paint["id"], cell_id=world.cells["R2/S1/L3/C4"]).json()
    assert world.confirm(seen, "verify").status_code == 200
    place = world.product("P-014")["placements"][0]
    assert place["id"] == paint["placements"][0]["id"] and place["last_verified_at"] > paint["placements"][0]["last_verified_at"]
    assert world.integrity()["ok"]


def test_two_instances_are_never_merged(world):
    drill = world.product("D-501")
    assert len(drill["placements"]) == 2
    tagged = world.observe(external_id="TAG-0002", cell_id=world.cells["R1/S1/L1/C1"], source="barcode").json()
    assert tagged["instance"]["external_id"] == "TAG-0002" and tagged["association"]["method"] == "external_id"
    other = next(i["id"] for i in drill["instances"] if i["external_id"] == "TAG-0001")
    assert code_of(world.confirm(tagged, "move", instance_id=other)) == "IDENTITY_CONFLICT"
    assert world.confirm(tagged, "move").status_code == 200
    places = {p["instance"]["external_id"]: p["address"]["text"] for p in world.product("D-501")["placements"]}
    assert places == {"TAG-0001": "R1/S1/L2/C1", "TAG-0002": "R1/S1/L1/C1"}
    placed = {"product_id": drill["id"], "expected_revision": world.product("D-501")["revision"], "cell_id": world.cells["R1/S1/L1/C2"]}
    assert code_of(world.http.post("/api/v1/placements", json={**placed, "instance_id": other})) == "INSTANCE_ALREADY_PLACED"
    assert code_of(world.observe(external_id="НЕИЗВЕСТНО")) == "OBSERVATION_SUBJECT_REQUIRED"


def test_point_observation_uses_resolver(world):
    paint = world.product("P-014")["id"]
    flat = world.observe(product_id=paint, point={"floor_id": world.floor, "x": 9.2, "y": 0.6}).json()
    assert flat["cell_id"] is None and flat["address_resolution"]["status"] == "ambiguous"
    exact = world.observe(product_id=paint, point={"floor_id": world.floor, "x": 9.2, "y": 0.6, "z": 2}).json()
    assert exact["address_resolution"]["status"] == "suggested" and exact["address"]["level"] == "L3"


def test_reject_and_validation(world):
    paint = world.product("P-014")
    seen = world.observe(product_id=paint["id"], cell_id=world.cells["R1/S1/L1/C1"]).json()
    url = f"/api/v1/observations/{seen['id']}/reject"
    assert world.http.post(url, json={"reason": ""}).status_code == 422
    assert world.http.post(url, json={"reason": "ошибка"}).json()["status"] == "rejected"
    assert world.product("P-014")["placements"] == paint["placements"]
    assert world.observe(product_id=paint["id"], source="photo").status_code == 422
    assert code_of(world.observe(product_id=paint["id"], observed_at="2099-01-01T00:00:00Z")) == "OBSERVED_IN_FUTURE"
    assert world.observe(product_id=paint["id"], observed_at="2026-01-01T00:00:00").status_code == 422


def test_journal_is_append_only(world):
    engine = world.http.app.state.services.db.engine
    for statement in ("UPDATE change_event SET reason='x'", "DELETE FROM change_event"):
        with pytest.raises(DatabaseError, match="append-only"), engine.begin() as connection:
            connection.execute(text(statement))


def test_rack_detail_neighbours_usg_analytics(world):
    rack = world.http.get(f"/api/v1/maps/{world.map_id}/racks/{world.by_code['R2']['id']}").json()
    cell = rack["sections"][0]["levels"][2]["cells"][3]
    assert cell["address"] == "R2/S1/L3/C4" and cell["contents"][0]["sku"] == "P-014"
    near = world.http.get(f"/api/v1/maps/{world.map_id}/entities/{cell['id']}/relations").json()["items"]
    assert {(r["type"], r["source_label"]) for r in near} == {("BELOW", "R2/S1/L2/C4"), ("LEFT_OF", "R2/S1/L3/C3")}
    usg = world.http.get(f"/api/v1/spaces/{world.sid}/usg").json()
    known = {n["id"] for n in usg["nodes"]} | {world.floor}
    assert all(r["from"] in known and r["to"] in known for r in usg["relations"])
    assert {"CONTAINS", "CONNECTED_TO", "ACCESS_VIA", "LOCATED_AT", "INSTANCE_OF"} <= {r["type"] for r in usg["relations"]}
    stats = world.http.get(f"/api/v1/spaces/{world.sid}/analytics").json()
    assert stats["cells"] == 36 and stats["open_placements"] == sum(len(p["placements"]) for p in search(world, limit=200)["items"])
