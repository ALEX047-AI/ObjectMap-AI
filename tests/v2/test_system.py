"""Безопасность, перенос v0.4, экспорт, резервные копии, перезапуск, профили."""

import hashlib
import json
import sqlite3
from dataclasses import replace
from pathlib import Path

import pytest
from conftest import World, code_of
from fastapi.testclient import TestClient

from objectmap import cli
from objectmap.application import access, maps
from objectmap.application.context import SYSTEM, Services
from objectmap.application.legacy_import import import_legacy
from objectmap.demo import create_demo
from objectmap.main import create_app
from objectmap.storage import MapStore, payload_from_spatial

# ---------- Q02: миграция v0.4 ----------


@pytest.fixture
def legacy_db(tmp_path):
    path = tmp_path / "old.sqlite3"
    store = MapStore(path)
    demo = payload_from_spatial(create_demo())
    store.save_map("demo", demo)
    store.add_observation("demo", "P-014", "C4", "ручная проверка")
    twin = json.loads(json.dumps(demo))
    twin["cells"].append({**twin["cells"][0], "id": "C4-dup"})
    store.save_map("broken", twin)  # v0.4 принимала два ID с одним адресом
    lost = {**demo, "items": []}
    store.save_map("lost", demo)
    store.add_observation("lost", "P-014", "C4", "до удаления")
    store.save_map("lost", lost)
    return path


def test_legacy_import(empty_client, legacy_db, tmp_path):
    digest = hashlib.sha256(legacy_db.read_bytes()).hexdigest()
    services = empty_client.app.state.services
    report = import_legacy(services, legacy_db, tmp_path / "backup")
    result = {m["map"]: m for m in report["maps"]}
    assert result["demo"]["counts"] == {"nodes": 4, "edges": 3, "cells": 1, "items": 1, "observations": 1}
    assert result["demo"]["routes_compared"] == 1
    assert result["broken"]["status"] == "failed" and "DUPLICATE_ADDRESS" in json.dumps(result["broken"])
    assert result["lost"]["orphaned_observations"] == [2]
    assert report["source_unchanged"] and hashlib.sha256(legacy_db.read_bytes()).hexdigest() == digest
    with sqlite3.connect(report["backup"]) as copy:
        assert copy.execute("SELECT count(*) FROM maps").fetchone() == (3,)
    again = {m["map"]: m["status"] for m in import_legacy(services, legacy_db, tmp_path / "backup")["maps"]}
    assert again == {"demo": "already_imported", "lost": "already_imported", "broken": "failed"}
    assert len(empty_client.get("/api/v1/spaces").json()["items"]) == 2

    # Старый контракт на чтение отвечает так же, как v0.4.
    assert empty_client.get("/api/maps").json()["maps"].count("demo") == 1
    route = empty_client.get("/api/maps/demo/locate/P-014", params={"start": "entrance"}).json()
    assert route == create_demo().locate("entrance", "P-014")
    old, new = payload_from_spatial(create_demo()), empty_client.get("/api/maps/demo").json()
    assert (new["nodes"], new["cells"], new["items"]) == (old["nodes"], old["cells"], old["items"])
    assert {frozenset(e) for e in new["edges"]} == {frozenset(e) for e in old["edges"]}
    assert empty_client.get("/api/maps/demo/search", params={"q": "краска"}).json()["items"][0]["cell_id"] == "C4"
    assert empty_client.get("/api/maps/demo/locate/none").status_code == 404
    space = next(s for s in empty_client.get("/api/v1/spaces").json()["items"] if s["name"].endswith("demo"))
    pending = empty_client.get("/api/v1/observations", params={"space_id": space["id"]}).json()["items"]
    assert [o["status"] for o in pending] == ["pending"]


# ---------- Q20: экспорт и копии ----------


def canonical(document):
    """Представление без случайных идентификаторов и времени."""
    codes = {e["entity_id"]: e["code"] for e in document["entity_states"]}
    skus = {p["id"]: p["sku"] for p in document["products"]}
    return {
        "entities": sorted(
            (e["code"], codes.get(e["parent_id"]), json.dumps(e["geometry"]), json.dumps(e["props"])) for e in document["entity_states"]
        ),
        "relations": sorted((r["type"], codes[r["source_id"]], codes[r["target_id"]]) for r in document["relation_states"]),
        "placements": sorted(
            (skus[p["product_id"]], codes[p["cell_id"]], p["quantity"], p["valid_from"], p["valid_to"] or "")
            for p in document["placements"]
        ),
        "events": [(e["seq"], e["kind"], e["recorded_at"]) for e in sorted(document["events"], key=lambda e: e["seq"])],
        "observations": sorted((o["source"], o["status"], o["observed_at"]) for o in document["observations"]),
    }


def test_json_round_trip(world):
    paint = world.product("P-014")
    seen = world.observe(product_id=paint["id"], cell_id=world.cells["R3/S1/L3/C4"]).json()
    world.confirm(seen, "move")
    world.http.post(f"/api/v1/spaces/{world.sid}/blocks", json={"relation_id": world.edge("N2", "A2")})
    first = world.http.get(f"/api/v1/spaces/{world.sid}/export").json()
    made = world.http.post("/api/v1/spaces/import", json={"document": first, "name": "Копия"})
    assert made.status_code == 201, made.text
    copy_id = made.json()["space"]["id"]
    second = world.http.get(f"/api/v1/spaces/{copy_id}/export").json()
    assert canonical(first) == canonical(second)
    assert not {p["id"] for p in first["products"]} & {p["id"] for p in second["products"]}
    assert len(world.http.get(f"/api/v1/spaces/{copy_id}/blocks").json()["items"]) == 1
    assert world.http.get(f"/api/v1/spaces/{copy_id}/integrity").json()["ok"]


def test_broken_import_leaves_nothing(world):
    good = world.http.get(f"/api/v1/spaces/{world.sid}/export").json()
    count = len(world.http.get("/api/v1/spaces").json()["items"])
    cases = [{}, {**good, "version": 99}, {**good, "placements": good["placements"][1:]}, {**good, "products": []}]
    cases.append({**good, "entity_states": [e for e in good["entity_states"] if e["code"] != "L2"]})
    for document in cases:
        response = world.http.post("/api/v1/spaces/import", json={"document": document})
        assert response.status_code == 422, response.text
    assert len(world.http.get("/api/v1/spaces").json()["items"]) == count


def test_csv_round_trip_and_errors(world):
    text = world.http.get(f"/api/v1/spaces/{world.sid}/export.csv").content.decode()
    url = f"/api/v1/spaces/{world.sid}/import.csv"
    same = world.http.post(url, json={"text": text, "dry_run": False}).json()
    assert same["applied"] and (same["products_created"], same["placements_changed"]) == (0, 0)
    bad = "sku;name;address;quantity\nN-1;Новый;R1/S1/L1/C1;5\nN-2;;R1/S1/L1/C1;1\nN-3;Три;НЕТ;1\nN-4;Четыре;R1/S1/L1/C1;x\n"
    report = world.http.post(url, json={"text": bad, "dry_run": False}).json()
    assert not report["applied"] and [(e["line"], e["code"]) for e in report["errors"]] == [
        (3, "PRODUCT_FIELDS_REQUIRED"), (4, "CELL_NOT_FOUND"), (5, "INVALID_QUANTITY"),
    ]  # fmt: skip
    good = "sku,name,address,quantity,external_id\n=N-1,Новый,r1/s1/l1/c1,5,\nN-2,Меченый,R1/S1/L1/C1,1,TAG-9\n"
    assert world.http.post(url, json={"text": good}).json()["applied"] is False
    assert world.http.get("/api/v1/search", params={"space_id": world.sid, "q": "N-1"}).json()["total"] == 0
    assert world.http.post(url, json={"text": good, "dry_run": False}).json()["placements_changed"] == 2
    assert world.http.post(url, json={"text": good, "dry_run": False}).json()["placements_changed"] == 0
    assert "'=N-1" in world.http.get(f"/api/v1/spaces/{world.sid}/export.csv").text
    assert world.integrity()["ok"]


def test_backup_restore_and_restart(tmp_path, monkeypatch, capsys):
    def use(folder):
        monkeypatch.setenv("OBJECTMAP_DATABASE_URL", f"sqlite:///{tmp_path / folder / 'db.sqlite3'}")
        monkeypatch.setenv("OBJECTMAP_MEDIA_DIR", str(tmp_path / folder / "media"))

    (tmp_path / "one").mkdir()
    use("one")
    with TestClient(create_app()) as client:
        world = World(client)
        from test_maps_api import png

        media = client.post(f"/api/v1/spaces/{world.sid}/media", files={"file": ("a.png", png())}).json()["id"]
        paint = world.product("P-014")
        world.confirm(world.observe(product_id=paint["id"], cell_id=world.cells["R3/S1/L3/C4"]).json(), "move")
        expected = client.get(f"/api/v1/spaces/{world.sid}/export").json()
    with TestClient(create_app()) as client:  # перезапуск на той же базе
        assert canonical(client.get(f"/api/v1/spaces/{world.sid}/export").json()) == canonical(expected)
    archive = tmp_path / "copy.zip"
    assert cli.main(["backup", str(archive)]) == 0
    with pytest.raises(SystemExit, match="уже существуют"):
        cli.main(["restore", str(archive)])
    use("two")
    assert cli.main(["restore", str(archive)]) == 0
    with TestClient(create_app()) as client:
        assert canonical(client.get(f"/api/v1/spaces/{world.sid}/export").json()) == canonical(expected)
        assert client.get(f"/api/v1/media/{media}").content == png()


# ---------- Q21: доступ ----------


def test_roles_and_scope(settings):
    app = create_app(replace(settings, auth="token"))
    with TestClient(app) as client:
        services: Services = app.state.services
        with services.scenario(SYSTEM) as ctx:
            first, second, *_ = [s["id"] for s in maps.list_spaces(ctx)]
            tokens = {}
            for role in ("viewer", "operator", "admin"):
                user, tokens[role] = access.create_user(ctx, role)
                maps.grant(ctx, user.id, first, role)
        assert code_of(client.get("/api/v1/spaces")) == "UNAUTHORIZED"
        head = {r: {"Authorization": f"Bearer {t}"} for r, t in tokens.items()}
        assert client.get("/api/v1/spaces", headers={"Authorization": "Bearer nope"}).status_code == 401
        visible = client.get("/api/v1/spaces", headers=head["viewer"]).json()["items"]
        assert [s["id"] for s in visible] == [first]
        for path in (f"spaces/{second}", f"search?space_id={second}", f"changes?space_id={second}", f"spaces/{second}/export"):
            assert client.get(f"/api/v1/{path}", headers=head["admin"]).status_code == 404, path
        foreign = visible[0]["floors"][0]["active"]["id"]
        with services.scenario(SYSTEM) as ctx:
            other_map = maps.space_view(ctx, ctx.space(second))["floors"][0]["active"]["id"]
        assert client.get(f"/api/v1/maps/{foreign}", headers=head["viewer"]).status_code == 200
        assert client.get(f"/api/v1/maps/{other_map}", headers=head["admin"]).status_code == 404
        product = {"sku": "Q", "name": "Q"}
        url = f"/api/v1/spaces/{first}/products"
        assert [client.post(url, json=product, headers=head[r]).status_code for r in ("viewer", "operator")] == [403, 201]
        from test_maps_api import png

        pixel = {"file": ("a.png", png())}
        scans = [client.post(f"/api/v1/spaces/{first}/scan", files=pixel, headers=head[r]).status_code for r in ("viewer", "operator")]
        assert scans == [403, 200]
        draft = {"floor_id": visible[0]["floors"][0]["id"]}
        assert [client.post(f"/api/v1/spaces/{first}/maps", json=draft, headers=head[r]).status_code for r in head] == [403, 403, 201]
        assert client.post("/api/v1/spaces", json={"name": "x"}, headers=head["admin"]).status_code == 403


def test_local_mode_guards(settings):
    app = create_app(settings)
    with TestClient(app) as client:
        evil = client.post("/api/v1/spaces", json={"name": "x"}, headers={"Origin": "http://evil.example"})
        assert evil.status_code == 403 and code_of(evil) == "FOREIGN_ORIGIN"
        assert client.get("/api/v1/health", headers={"Host": "evil.example"}).status_code == 400
        remote = TestClient(app, client=("10.0.0.5", 1000))
        assert code_of(remote.get("/api/v1/spaces")) == "LOCAL_ONLY"
        response = client.get("/api/v1/health")
        assert response.headers["x-frame-options"] == "DENY" and response.headers["x-request-id"]
    with pytest.raises(SystemExit, match="без входа"):
        cli.serve(settings, "0.0.0.0", 1)


# ---------- прочее ----------


def test_import_of_main_has_no_side_effects(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    create_app()
    assert list(tmp_path.iterdir()) == []


def test_profiles_share_core(client):
    """Q30: мастерская работает через те же API, что и склад."""
    spaces = client.get("/api/v1/spaces").json()["items"]
    assert {s["profile"] for s in spaces} == {"warehouse", "workshop"}
    shop = next(s for s in spaces if s["profile"] == "workshop")
    doc = client.get(f"/api/v1/maps/{shop['floors'][0]['active']['id']}").json()
    door = next(e["id"] for e in doc["entities"] if e["code"] == "Дверь")
    tool = client.get("/api/v1/search", params={"space_id": shop["id"], "q": "штангенциркуль"}).json()["items"][0]
    body = {"map_version_id": doc["version"]["id"], "start_node_id": door, "product_id": tool["id"]}
    assert client.post("/api/v1/routes/plan", json=body).json()["target_address"]["text"] == "A/S1/L2/C1"


def test_error_contract_and_capabilities(client):
    missing = client.get("/api/v1/nothing").json()["error"]
    assert missing.keys() == {"code", "message", "request_id", "details"}
    invalid = client.post("/api/v1/spaces", json={"name": " "})
    assert invalid.status_code == 422 and invalid.json()["error"]["details"]["fields"][0]["field"] == "name"
    items = {c["id"]: c["status"] for c in client.get("/api/v1/capabilities").json()["items"]}
    assert items["detection"] == items["spatial_agent"] == "not_implemented"
    assert client.get("/api/v1/ready").json()["schema"] == "0003_photos"


def test_openapi_snapshot(client):
    """docs/api/openapi.json описывает те же операции, что и код. Обновление: python scripts/export_openapi.py."""

    def operations(schema):
        return {(path, method): sorted(body["responses"]) for path, item in schema["paths"].items() for method, body in item.items()}

    saved = json.loads((Path(__file__).parents[2] / "docs/api/openapi.json").read_text(encoding="utf-8"))
    assert operations(saved) == operations(client.app.openapi())
