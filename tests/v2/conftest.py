"""Изолированная база на каждый тест. PostgreSQL: OBJECTMAP_TEST_PG=postgresql+psycopg://user@host/postgres."""

import os
from dataclasses import replace
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

from objectmap.config import Settings
from objectmap.main import create_app


@pytest.fixture
def database_url(tmp_path):
    server = os.environ.get("OBJECTMAP_TEST_PG")
    if not server:
        yield f"sqlite:///{tmp_path / 'test.sqlite3'}"
        return
    name = f"om_{uuid4().hex}"
    admin = create_engine(server, isolation_level="AUTOCOMMIT")
    with admin.connect() as connection:
        connection.execute(text(f"CREATE DATABASE {name}"))
    yield make_url(server).set(database=name).render_as_string(hide_password=False)
    with admin.connect() as connection:
        connection.execute(text(f"DROP DATABASE {name} WITH (FORCE)"))
    admin.dispose()


@pytest.fixture
def settings(tmp_path, database_url):
    return Settings(database_url=database_url, media_dir=tmp_path / "media", max_upload_bytes=200_000, max_image_pixels=1_000_000)


@pytest.fixture
def client(settings):
    with TestClient(create_app(settings)) as c:
        yield c


@pytest.fixture
def empty_client(settings):
    with TestClient(create_app(replace(settings, seed_demo=False))) as c:
        yield c


class World:
    """Короткий доступ к демонстрационному складу через настоящий HTTP-контракт."""

    def __init__(self, client):
        self.http = client
        self.space = client.get("/api/v1/spaces").json()["items"][0]
        self.sid = self.space["id"]
        self.floor = self.space["floors"][0]["id"]
        self.map_id = self.space["floors"][0]["active"]["id"]
        self.reload_map()

    def reload_map(self):
        self.map = self.http.get(f"/api/v1/maps/{self.map_id}").json()
        self.by_code = {e["code"]: e for e in self.map["entities"] if e["kind"] not in ("section", "level", "cell")}
        self.cells = {a["text"]: i for i, a in self.map["addresses"].items()}

    def edge(self, a, b):
        ends = {self.by_code[a]["id"], self.by_code[b]["id"]}
        return next(r["id"] for r in self.map["relations"] if {r["source_id"], r["target_id"]} == ends)

    def product(self, sku):
        items = self.http.get("/api/v1/search", params={"space_id": self.sid, "q": sku}).json()["items"]
        return next(p for p in items if p["sku"] == sku)

    def route(self, start="N1", **target):
        body = {"map_version_id": self.map_id, "start_node_id": self.by_code[start]["id"], **target}
        return self.http.post("/api/v1/routes/plan", json=body)

    def observe(self, **data):
        return self.http.post("/api/v1/observations", json={"space_id": self.sid, **data})

    def confirm(self, observation, action, key=None, **data):
        body = {
            "action": action,
            "idempotency_key": key or uuid4().hex,
            "expected_revision": observation["product"]["revision"],
            **data,
        }
        return self.http.post(f"/api/v1/observations/{observation['id']}/confirm", json=body)

    def draft(self, **data):
        response = self.http.post(f"/api/v1/spaces/{self.sid}/maps", json={"floor_id": self.floor, **data})
        assert response.status_code == 201, response.text
        return response.json()

    def patch(self, draft, *ops):
        version = draft["version"]
        return self.http.patch(f"/api/v1/maps/{version['id']}", json={"expected_revision": version["revision"], "ops": list(ops)})

    def integrity(self):
        return self.http.get(f"/api/v1/spaces/{self.sid}/integrity").json()


@pytest.fixture
def world(client):
    return World(client)


def code_of(response):
    return response.json()["error"]["code"]
