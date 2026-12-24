"""Запуск одной командой: занятый порт, готовность, открытие страницы."""

import json
import os
import socket
import subprocess
import sys
import time
from pathlib import Path

import pytest

from objectmap import cli
from objectmap.main import app_version

PACKAGING = Path(__file__).parents[2] / "packaging" / "windows"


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


def test_start_file_is_plain_ascii_with_windows_line_ends():
    # cmd.exe читает файл в кодировке системы: кириллица внутри или конец строки LF ломают запуск.
    raw = (PACKAGING / "start_objectmap.cmd").read_bytes()
    raw.decode("ascii")
    assert raw.count(b"\n") == raw.count(b"\r\n") > 10


@pytest.mark.skipif(sys.platform != "win32", reason="окно консоли есть только в Windows")
def test_click_in_the_window_cannot_freeze_the_program(tmp_path):
    code = (
        "import ctypes, sys\n"
        f"sys.path.insert(0, {str(PACKAGING)!r})\n"
        "import start\n"
        "k = ctypes.WinDLL('kernel32'); k.GetStdHandle.restype = ctypes.c_void_p\n"
        "def quick():\n"
        "    mode = ctypes.c_ulong()\n"
        "    assert k.GetConsoleMode(ctypes.c_void_p(k.GetStdHandle(-10)), ctypes.byref(mode))\n"
        "    return bool(mode.value & 0x40)\n"
        "seen = []\n"
        "for allowed in (True, False, True):\n"
        "    start.selection(allowed); seen.append(quick())\n"
        "open('seen.txt', 'w').write(repr(seen))\n"
    )
    flags = getattr(subprocess, "CREATE_NEW_CONSOLE", 0)
    subprocess.run([sys.executable, "-c", code], cwd=tmp_path, creationflags=flags, check=True, timeout=60)
    assert (tmp_path / "seen.txt").read_text() == "[True, False, True]"
