"""Запуск одной командой: занятый порт, готовность, открытие страницы."""

import json
import os
import socket
import subprocess
import sys
import time
import urllib.request

import pytest

from objectmap import cli, desktop
from objectmap.main import app_version


@pytest.fixture
def occupied():
    with socket.socket() as holder:
        holder.bind(("127.0.0.1", 0))
        holder.listen()
        yield holder.getsockname()[1]


def test_busy_port_is_replaced_and_page_opens(monkeypatch, tmp_path, occupied):
    started = {}
    monkeypatch.setattr(cli, "serve", lambda settings, host, port: started.update(host=host, port=port))
    monkeypatch.setattr(cli, "_open_when_ready", lambda port: started.update(opened=port))
    assert cli.main(["serve", "--open", "--port", str(occupied)]) == 0
    time.sleep(0.05)
    assert started["host"] == "127.0.0.1" and occupied < started["port"] < occupied + 20
    assert started["opened"] == started["port"]


def test_second_start_opens_the_running_program(monkeypatch):
    opened = []
    monkeypatch.setattr(cli, "_health", lambda port: {"version": app_version()})
    monkeypatch.setattr(cli.webbrowser, "open", opened.append)
    monkeypatch.setattr(cli, "serve", lambda *_: pytest.fail("вторая копия не нужна"))
    assert cli.main(["serve", "--open", "--port", "8000"]) == 0 and opened == ["http://127.0.0.1:8000"]


def test_real_server_opens_the_browser_after_it_is_ready(tmp_path, occupied):
    code = (
        "import json, webbrowser, urllib.request, os, sys\n"
        "def show(url):\n"
        "    page = urllib.request.urlopen(url + '/api/v1/ready').status\n"
        "    open('opened.json', 'w').write(json.dumps([url, page]))\n"
        "webbrowser.open = show\n"
        "from objectmap.cli import main\n"
        f"main(['serve', '--open', '--port', '{occupied}'])\n"
    )
    # Кодировка нерусской Windows: сообщения на русском в ней не представимы
    env = {
        **os.environ,
        "PYTHONUTF8": "0",
        "PYTHONIOENCODING": "cp1252",
        "OBJECTMAP_DATABASE_URL": "sqlite:///a.db",
        "OBJECTMAP_MEDIA_DIR": "media",
    }
    log = (tmp_path / "server.log").open("wb")
    server = subprocess.Popen([sys.executable, "-c", code], cwd=tmp_path, env=env, stdout=log, stderr=log)
    try:
        for _ in range(100):
            if (tmp_path / "opened.json").exists() and (tmp_path / "opened.json").read_text():
                break
            time.sleep(0.2)
        assert (tmp_path / "opened.json").exists(), (tmp_path / "server.log").read_text("cp1252", "replace")
        url, status = json.loads((tmp_path / "opened.json").read_text())
        assert status == 200 and url != f"http://127.0.0.1:{occupied}"
    finally:
        server.terminate()
        server.wait(10)
        log.close()


@pytest.fixture
def program(tmp_path, monkeypatch):
    """Программа для Windows на своей папке; вместо окна вызывается переданная функция."""
    monkeypatch.setenv("OBJECTMAP_HOME", str(tmp_path / "home"))
    monkeypatch.setattr(desktop, "edge", lambda: None)

    def run(window, *args):
        monkeypatch.setattr(desktop, "show", window)
        return desktop.main(list(args))

    return run


@pytest.mark.parametrize("handed", [False, True])
def test_window_is_watched_and_not_the_browser_process(monkeypatch, tmp_path, handed):
    """Процесс Edge после закрытия окна живёт ещё минуты, а при втором открытии сразу передаёт окно прежнему."""
    screens = iter([{1}, {1}, {1, 7}, {1, 7, 8}, {1}, {1}])  # чужое окно 1, наше 7, ещё одно наше 8, потом заголовок пропал
    left = iter([True, True, True, False, False])
    process = type("Edge", (), {"poll": lambda self: 0 if handed else None})
    monkeypatch.setattr(desktop, "edge", lambda: "msedge.exe")
    monkeypatch.setattr(desktop.subprocess, "Popen", lambda command: process())
    monkeypatch.setattr(desktop, "windows", lambda: next(screens))
    monkeypatch.setattr(desktop, "is_open", lambda window: next(left))
    monkeypatch.setattr(desktop.time, "sleep", lambda seconds: None)
    monkeypatch.setattr(desktop.webbrowser, "open", lambda url: pytest.fail("окно уже есть"))
    desktop.show(8000, tmp_path)
    assert next(left, None) is None


def ask(port, path, body=None):
    data = None if body is None else json.dumps(body).encode()
    request = urllib.request.Request(f"http://127.0.0.1:{port}/api/v1{path}", data, {"Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=10) as reply:
        return reply.read()


def test_program_stops_with_its_window_and_returns_a_copy(program, tmp_path, monkeypatch):
    seen = {}

    def first(port, folder):
        ask(port, "/spaces", {"name": "Кладовая", "profile": "workshop"})
        (tmp_path / "copy.zip").write_bytes(ask(port, "/backup"))
        ask(port, "/spaces", {"name": "Лишнее", "profile": "workshop"})
        monkeypatch.setattr(desktop.webbrowser, "open", lambda url: seen.update(second=url))
        assert desktop.main([]) == 0  # второй запуск только показывает окно первой программы
        assert desktop.main([str(tmp_path / "copy.zip")]) == 1  # копию нельзя вернуть под работающей программой
        seen["port"] = port

    assert program(first) == 0
    assert seen["second"] == f"http://127.0.0.1:{seen['port']}/" and not cli._busy(seen["port"])
    names = []
    window = lambda port, folder: names.extend(s["name"] for s in json.loads(ask(port, "/spaces"))["items"])  # noqa: E731
    assert program(window, str(tmp_path / "copy.zip")) == 0
    assert "Кладовая" in names and "Лишнее" not in names
    assert len(list((tmp_path / "home").glob("data-*/objectmap.sqlite3"))) == 1  # прежние данные отложены, а не удалены


def test_broken_copy_leaves_the_data_in_place(program, tmp_path):
    names = []
    window = lambda port, folder: names.append(ask(port, "/spaces"))  # noqa: E731
    assert program(window) == 0
    (tmp_path / "bad.zip").write_bytes(b"not a zip")
    assert program(window, str(tmp_path / "bad.zip")) == 1
    assert program(window) == 0 and names[0] == names[1]
