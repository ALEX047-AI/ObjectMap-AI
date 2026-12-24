"""Версии карты: черновик, проверка, публикация, план, конфликты."""

import io
from uuid import uuid4

import pytest
from conftest import code_of
from PIL import Image


def uid():
    return str(uuid4())


def entity(kind, code, geometry=None, parent=None, **props):
    data = {"id": uid(), "kind": kind, "code": code, "parent_id": parent, "geometry": geometry, "props": props}
    return {"op": "upsert_entity", "entity": data}


def point(x, y):
    return {"type": "point", "x": x, "y": y}


def connect(a, b):
    relation = {"id": uid(), "type": "CONNECTED_TO", "source_id": a["entity"]["id"], "target_id": b["entity"]["id"]}
    return {"op": "upsert_relation", "relation": relation}


def png(width=400, height=200):
    buffer = io.BytesIO()
    Image.new("RGB", (width, height), "white").save(buffer, "PNG")
    return buffer.getvalue()


def test_seed_meets_demo_scope(world):
    racks = [e for e in world.map["entities"] if e["kind"] == "rack"]
    total = world.http.get("/api/v1/search", params={"space_id": world.sid}).json()["total"]
    assert len(racks) >= 3 and len(world.cells) >= 20 and total >= 30
    report = world.http.post(f"/api/v1/maps/{world.map_id}/validate", json={}).json()
    assert report == {"publishable": True, "issues": []}


def test_create_save_reopen_publish(world):
    space = world.http.post("/api/v1/spaces", json={"name": "Новый", "profile": "workshop"}).json()
    floor = space["floors"][0]["id"]
    draft = world.http.post(f"/api/v1/spaces/{space['id']}/maps", json={"floor_id": floor}).json()
    a, b = entity("route_node", "A", point(0, 0)), entity("access_point", "B", point(3, 4))
    saved = world.patch(draft, a, b, connect(a, b)).json()
    assert saved["version"]["revision"] == draft["version"]["revision"] + 1
    reopened = world.http.get(f"/api/v1/maps/{draft['version']['id']}").json()
    assert reopened == saved
    body = {"expected_revision": saved["version"]["revision"], "note": "первая"}
    published = world.http.post(f"/api/v1/maps/{draft['version']['id']}/publish", json=body)
    assert published.json()["state"] == "published"
    again = world.http.patch(f"/api/v1/maps/{draft['version']['id']}", json={"expected_revision": 3, "ops": []})
    assert again.status_code == 409 and code_of(again) == "MAP_NOT_EDITABLE"


def test_invalid_patch_changes_nothing(world):
    draft = world.draft()
    good, bad = entity("route_node", "X", point(1, 1)), entity("cell", "C9")
    response = world.patch(draft, good, bad)
    assert response.status_code == 422 and code_of(response) == "INVALID_MAP"
    assert world.http.get(f"/api/v1/maps/{draft['version']['id']}").json() == draft


@pytest.mark.parametrize("raw", ["NaN", "Infinity", "1e400"])
def test_non_finite_json_is_rejected(world, raw):
    draft = world.draft()
    text = (
        f'{{"expected_revision":1,"ops":[{{"op":"upsert_entity","entity":{{"id":"{uid()}","kind":"route_node","code":"X",'
        f'"geometry":{{"type":"point","x":{raw},"y":0}}}}}}]}}'
    )
    response = world.http.patch(f"/api/v1/maps/{draft['version']['id']}", content=text, headers={"content-type": "application/json"})
    assert response.status_code == 422


def test_concurrent_edit_conflict(world):
    draft = world.draft()
    assert world.patch(draft, entity("route_node", "X", point(1, 1))).status_code == 200
    stale = world.patch(draft, entity("route_node", "Y", point(2, 1)))
    assert stale.status_code == 409 and stale.json()["error"]["details"] == {"expected": 1, "current": 2}
    assert code_of(world.http.post(f"/api/v1/spaces/{world.sid}/maps", json={"floor_id": world.floor})) == "DRAFT_EXISTS"


def test_delete_cascades_but_occupied_cells_block_publication(world):
    draft = world.draft()
    rack = world.by_code["R1"]["id"]
    saved = world.patch(draft, {"op": "delete_entity", "id": rack}).json()
    assert not [e for e in saved["entities"] if e["parent_id"] == rack]
    assert not [r for r in saved["relations"] if rack in (r["source_id"], r["target_id"])]
    url = f"/api/v1/maps/{draft['version']['id']}/publish"
    refused = world.http.post(url, json={"expected_revision": saved["version"]["revision"]})
    assert refused.status_code == 422
    assert "CELL_HAS_PLACEMENTS" in {i["code"] for i in refused.json()["error"]["details"]["issues"]}
    assert world.http.get(f"/api/v1/maps/{world.map_id}").json()["version"]["state"] == "published"


def test_validate_unsaved_ops_is_dry_run(world):
    draft = world.draft()
    n1, a2 = world.by_code["N1"], world.by_code["A3"]
    through = {"id": uid(), "type": "CONNECTED_TO", "source_id": n1["id"], "target_id": a2["id"]}
    wall = entity("wall", "W9", {"type": "polyline", "points": [[2, 0.5], [2, 2]], "thickness": 0.1})
    body = {"ops": [wall, {"op": "upsert_relation", "relation": through}]}
    report = world.http.post(f"/api/v1/maps/{draft['version']['id']}/validate", json=body).json()
    assert not report["publishable"] and "EDGE_CROSSES_SOLID" in {i["code"] for i in report["issues"]}
    assert world.http.get(f"/api/v1/maps/{draft['version']['id']}").json() == draft


def test_publish_makes_old_version_stale(world):
    draft = world.draft()
    world.http.post(f"/api/v1/maps/{draft['version']['id']}/publish", json={"expected_revision": 1})
    stale = world.route(product_id=world.product("P-014")["id"])
    assert stale.status_code == 409 and code_of(stale) == "MAP_STALE"
    assert stale.json()["error"]["details"]["active_map_version_id"] == draft["version"]["id"]
    assert world.integrity()["ok"]


def test_ids_cannot_cross_spaces(world):
    other = world.http.get("/api/v1/spaces").json()["items"][1]
    draft = world.http.post(f"/api/v1/spaces/{other['id']}/maps", json={"floor_id": other["floors"][0]["id"]}).json()
    stolen = entity("route_node", "X", point(1, 1))
    stolen["entity"]["id"] = world.by_code["N1"]["id"]
    assert code_of(world.patch(draft, stolen)) == "ID_CONFLICT"


def test_discard_draft(world):
    draft = world.draft()
    assert world.http.delete(f"/api/v1/maps/{draft['version']['id']}").status_code == 204
    assert world.http.get(f"/api/v1/maps/{draft['version']['id']}").status_code == 404
    assert world.http.delete(f"/api/v1/maps/{world.map_id}").status_code == 409


def test_plan_calibration_flow(world):
    space = world.http.post("/api/v1/spaces", json={"name": "План"}).json()
    floor = space["floors"][0]["id"]
    media = world.http.post(f"/api/v1/spaces/{space['id']}/media", files={"file": ("план.png", png())}).json()
    version = world.http.post(f"/api/v1/spaces/{space['id']}/maps", json={"floor_id": floor}).json()["version"]
    url = f"/api/v1/maps/{version['id']}"
    doc = world.http.post(f"{url}/plan", json={"expected_revision": 1, "media_id": media["id"]}).json()
    assert doc["version"]["frame"]["unit"] == "px"
    a, b = entity("route_node", "A", point(0, 100)), entity("access_point", "B", point(200, 100))
    doc = world.patch(doc, a, b, connect(a, b)).json()
    body = {"expected_revision": 3, "p1": [0, 100], "p2": [200, 100], "length_m": 4}
    doc = world.http.post(f"{url}/calibrate", json=body).json()
    assert doc["version"]["frame"]["unit"] == "m" and doc["version"]["frame"]["plan"]["units_per_px"] == 0.02
    assert {e["code"]: e["geometry"]["x"] for e in doc["entities"]} == {"A": 0, "B": 4}
    foreign = world.draft()["version"]["id"]
    assert world.http.post(f"/api/v1/maps/{foreign}/plan", json={"expected_revision": 1, "media_id": media["id"]}).status_code == 404


def test_uncalibrated_map_has_no_metres(world):
    space = world.http.post("/api/v1/spaces", json={"name": "Пиксели"}).json()
    floor = space["floors"][0]["id"]
    media = world.http.post(f"/api/v1/spaces/{space['id']}/media", files={"file": ("p.png", png())}).json()
    version = world.http.post(f"/api/v1/spaces/{space['id']}/maps", json={"floor_id": floor}).json()["version"]
    url = f"/api/v1/maps/{version['id']}"
    doc = world.http.post(f"{url}/plan", json={"expected_revision": 1, "media_id": media["id"]}).json()
    a, b = entity("route_node", "A", point(0, 100)), entity("access_point", "B", point(200, 100))
    rack = world.http.post("/api/v1/tools/rack-template", json={"code": "R", "x": 200, "y": 150, "width": 40, "depth": 20}).json()[
        "entities"
    ]
    via = {"id": uid(), "type": "ACCESS_VIA", "source_id": rack[0]["id"], "target_id": b["entity"]["id"]}
    ops = [{"op": "upsert_entity", "entity": e} for e in rack]
    doc = world.patch(doc, a, b, connect(a, b), *ops, {"op": "upsert_relation", "relation": via}).json()
    world.http.post(f"{url}/publish", json={"expected_revision": 3})
    body = {"map_version_id": version["id"], "start_node_id": a["entity"]["id"], "cell_id": rack[-1]["id"]}
    route = world.http.post("/api/v1/routes/plan", json=body).json()
    assert route["distance_m"] is None and "SCALE_UNKNOWN" in route["warnings"]


@pytest.mark.parametrize("data", [b"", b"GIF89a....", b"<svg onload=alert(1)>", png()[:60], b"x" * 200_001, png(2000, 2000)])
def test_bad_media_is_rejected_and_cleaned(world, settings, data):
    before = set(settings.media_dir.iterdir())
    response = world.http.post(f"/api/v1/spaces/{world.sid}/media", files={"file": ("../../x.png", data)})
    assert response.status_code == 422
    assert set(settings.media_dir.iterdir()) == before


def test_media_is_served_with_detected_type(world):
    media = world.http.post(f"/api/v1/spaces/{world.sid}/media", files={"file": ("x.html", png(), "text/html")}).json()
    response = world.http.get(f"/api/v1/media/{media['id']}")
    assert response.headers["content-type"] == "image/png" and response.headers["x-content-type-options"] == "nosniff"
