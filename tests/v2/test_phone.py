"""Телефон рядом: доступ открывает компьютер, телефон входит по одноразовому коду."""

import json
import time
from contextlib import contextmanager
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import pytest
from conftest import World, code_of
from fastapi.testclient import TestClient

from objectmap.infrastructure import lan
from objectmap.main import create_app

HOME = "127.0.0.2"


@pytest.fixture
def home(monkeypatch):
    """Вместо домашней сети служит второй адрес этого же компьютера: соединение с ним настоящее."""
    monkeypatch.setattr(lan, "private_addresses", lambda: [HOME])
    monkeypatch.setattr("objectmap.application.phone.private_addresses", lambda: [HOME])


@contextmanager
def outsider(client, host):
    yield TestClient(client.app, client=("192.168.1.50", 50000), base_url=f"http://{host}")


def pair(client, role="operator", device="iPhone"):
    invitation = client.post("/api/v1/phone/invitations", json={"role": role}).json()
    host = client.get("/api/v1/phone").json()["url"]
    with outsider(client, host.removeprefix("http://")) as phone:
        reply = phone.post("/api/v1/phone/claim", json={"code": invitation["code"], "device": device})
        assert reply.status_code == 201, reply.text
        phone.headers["Authorization"] = f"Bearer {reply.json()['token']}"
        return phone, invitation, reply.json()


def test_closed_until_the_computer_opens_it(client, home):
    with outsider(client, "localhost") as phone:
        assert code_of(phone.get("/api/v1/spaces")) == "LOCAL_ONLY"
        assert code_of(phone.post("/api/v1/phone/enable", json={})) == "LOCAL_ONLY"
    assert code_of(client.post("/api/v1/phone/invitations", json={})) == "PHONE_CLOSED"
    opened = client.post("/api/v1/phone/enable", json={}).json()
    assert opened["active"] and opened["url"].startswith(f"http://{HOME}:") and not opened["moved"]
    with outsider(client, opened["url"].removeprefix("http://")) as phone:
        assert phone.get("/api/v1/health").json()["auth"] == "code"
        for path in ("/spaces", "/phone", "/backup", "/me"):
            assert code_of(phone.get(f"/api/v1{path}")) == "UNAUTHORIZED", path
    assert not client.post("/api/v1/phone/disable").json()["active"]
    with outsider(client, "localhost") as phone:
        assert code_of(phone.get("/api/v1/spaces")) == "LOCAL_ONLY"


def test_phone_works_like_the_computer_but_does_not_manage_it(client, home):
    client.post("/api/v1/phone/enable", json={})
    phone, invitation, me = pair(client)
    assert me["role"] == "operator" and invitation["url"].endswith(f"/#pair={invitation['code']}")
    assert len(phone.get("/api/v1/spaces").json()["items"]) == 3
    later = client.post("/api/v1/spaces", json={"name": "Новая кладовая"}).json()
    assert later["id"] in {s["id"] for s in phone.get("/api/v1/spaces").json()["items"]}, "новые помещения видны сразу"
    world = World(phone)
    paint = world.product("P-014")
    done = world.confirm(world.observe(product_id=paint["id"], cell_id=world.cells["R1/S1/L1/C1"]).json(), "move")
    assert done.status_code == 200, done.text
    assert World(client).product("P-014")["placements"][0]["address"]["text"] == "R1/S1/L1/C1"
    # Планы, телефоны, копии и новые помещения остаются за компьютером
    refused = [
        phone.post("/api/v1/spaces", json={"name": "Чужое"}),
        phone.post(f"/api/v1/spaces/{world.sid}/maps", json={"floor_id": world.floor}),
        phone.get("/api/v1/phone"),
        phone.post("/api/v1/phone/disable"),
        phone.post("/api/v1/phone/invitations", json={"role": "admin"}),
        phone.get("/api/v1/backup"),
    ]
    assert [r.status_code for r in refused] == [403] * 6


def test_viewer_phone_only_looks(client, home):
    client.post("/api/v1/phone/enable", json={})
    phone, _, _ = pair(client, "viewer")
    world = World(phone)
    assert world.route(product_id=world.product("P-014")["id"]).status_code == 200
    assert world.observe(product_id=world.product("P-014")["id"], cell_id=world.cells["R1/S1/L1/C1"]).status_code == 403


def test_code_is_single_use_and_guessing_cancels_it(client, home, monkeypatch):
    client.post("/api/v1/phone/enable", json={})
    _, used, _ = pair(client)
    claim = lambda code: client.post("/api/v1/phone/claim", json={"code": code})  # noqa: E731
    assert code_of(claim(used["code"])) == "CODE_INVALID"
    typed = client.post("/api/v1/phone/invitations", json={}).json()["code"]
    assert claim(f"{typed[:4]}-{typed[4:]}".lower()).status_code == 201, "код можно ввести руками"
    fresh = client.post("/api/v1/phone/invitations", json={}).json()["code"]
    for _ in range(lan.MAX_MISSES):
        assert code_of(claim("AAAAAAAA")) == "CODE_INVALID"
    assert code_of(claim(fresh)) == "CODE_INVALID"
    late = client.post("/api/v1/phone/invitations", json={}).json()["code"]
    now = lan.time.monotonic()
    monkeypatch.setattr(lan.time, "monotonic", lambda: now + lan.CODE_LIFE_S + 1)
    assert code_of(claim(late)) == "CODE_INVALID"


def test_forgotten_phone_loses_access(client, home):
    client.post("/api/v1/phone/enable", json={})
    phone, _, _ = pair(client)
    second, _, me = pair(client)
    assert me["name"] == "iPhone 2"
    devices = client.get("/api/v1/phone").json()["devices"]
    assert [d["name"] for d in devices] == ["iPhone 2", "iPhone"]
    assert phone.get("/api/v1/me").status_code == 200
    assert client.get("/api/v1/phone").json()["devices"][1]["last_seen_at"]
    assert client.delete(f"/api/v1/phone/devices/{devices[1]['id']}").status_code == 204
    assert phone.get("/api/v1/me").status_code == 401 and second.get("/api/v1/me").status_code == 200
    assert code_of(client.delete(f"/api/v1/phone/devices/{devices[1]['id']}")) == "DEVICE_NOT_FOUND"


def test_foreign_host_name_is_refused(client, home):
    client.post("/api/v1/phone/enable", json={})
    for host in ("evil.example", "192.168.1.99"):
        with outsider(client, host) as phone:
            assert code_of(phone.get("/api/v1/health")) == "HOST_UNKNOWN"


def test_real_connection_and_restart(settings, home):
    """Настоящие запросы ко второму адресу, а после перезапуска телефон входит снова без кода."""
    from dataclasses import replace

    def ask(url, token=None, body=None):
        headers = {"Content-Type": "application/json", **({"Authorization": f"Bearer {token}"} if token else {})}
        data = json.dumps(body).encode() if body is not None else None
        with urlopen(Request(url, data, headers), timeout=5) as reply:
            return json.load(reply)

    settings = replace(settings, port=18431)
    with TestClient(create_app(settings)) as computer:
        url = computer.post("/api/v1/phone/enable", json={}).json()["url"]
        code = computer.post("/api/v1/phone/invitations", json={}).json()["code"]
        # Сам компьютер по домашнему адресу тоже считается чужим: иначе подмена адреса давала бы полные права.
        token = ask(f"{url}/api/v1/phone/claim", body={"code": code, "device": "iPhone"})["token"]
        assert ask(f"{url}/api/v1/me", token) == {"name": "iPhone", "is_admin": False}
        with pytest.raises(HTTPError, match="401"):
            ask(f"{url}/api/v1/me")
    with TestClient(create_app(settings)) as computer:
        assert computer.get("/api/v1/phone").json()["url"] == url
        assert ask(f"{url}/api/v1/me", token)["name"] == "iPhone"


def test_qr_leads_to_the_phone_address(client, home):
    client.post("/api/v1/phone/enable", json={})
    invitation = client.post("/api/v1/phone/invitations", json={}).json()
    picture = client.get(f"/api/v1/phone/qr/{invitation['code']}")
    assert picture.headers["content-type"] == "image/png"
    read = client.app.state.services.labels.decode(picture.content)
    assert [label.text for label in read.labels] == [invitation["url"]]


def test_no_network_and_unknown_address(client, home, monkeypatch):
    assert code_of(client.post("/api/v1/phone/enable", json={"address": "10.9.9.9"})) == "ADDRESS_UNKNOWN"
    monkeypatch.setattr(lan, "private_addresses", lambda: [])
    assert code_of(client.post("/api/v1/phone/enable", json={})) == "NO_NETWORK"


def test_only_private_addresses_are_offered():
    assert all(lan._is_home(a) for a in ("192.168.1.5", "10.0.0.7", "172.20.1.1"))
    assert not any(lan._is_home(a) for a in ("8.8.8.8", "127.0.0.1", "169.254.3.4"))


def test_slow_name_lookup_does_not_hold_the_screen(monkeypatch):
    monkeypatch.setattr(lan.socket, "gethostbyname_ex", lambda _: time.sleep(5) or ("", [], []))
    monkeypatch.setattr(lan, "_named", lan._NamedAddresses())
    started = time.monotonic()
    lan.private_addresses()
    lan.private_addresses()
    assert time.monotonic() - started < 2


def test_virtual_networks_come_last(monkeypatch):
    """Встретилось на компьютере с Windows 11: наружу ведёт VPN, а первым по имени стоит адрес WSL."""
    monkeypatch.setattr(lan._named, "get", lambda: ["172.24.224.1", "192.168.1.206", "100.78.126.121", "192.168.1.185"])
    monkeypatch.setattr(lan, "_way_out", lambda source="": "" if source == "172.24.224.1" else source or "100.78.126.121")
    assert lan.private_addresses() == ["192.168.1.206", "192.168.1.185", "172.24.224.1"]


def test_another_address_can_be_chosen(client, home, monkeypatch):
    for place in ("objectmap.infrastructure.lan", "objectmap.application.phone"):
        monkeypatch.setattr(f"{place}.private_addresses", lambda: [HOME, "127.0.0.3"])
    client.post("/api/v1/phone/enable", json={})
    moved = client.post("/api/v1/phone/enable", json={"address": "127.0.0.3"}).json()
    assert moved["url"].startswith("http://127.0.0.3:")
    pair(client)
    assert code_of(client.post("/api/v1/phone/enable", json={"address": "8.8.8.8"})) == "ADDRESS_UNKNOWN"
