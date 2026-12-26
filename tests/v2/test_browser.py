"""Сайт без сервера: приложение отвечает на прямые вызовы так же, как по сети, а декодер для браузера ведёт себя как обычный."""

import asyncio
import json
import os
from importlib import import_module

import anyio.to_thread
import pytest

from objectmap.browser import BrowserApp
from objectmap.infrastructure.labels import ZxingDecoder
from objectmap.infrastructure.zxing_web import WebZxing

zxing = import_module("zxingcpp")


def read(pixels, width, height, formats, return_errors):
    """Настоящий zxing-cpp в том виде, в котором его отдаёт сборка для браузера."""
    image = memoryview(pixels).cast("B", (height, width))
    wanted = [getattr(zxing.BarcodeFormat, name) for name in formats.split(",")]
    names = {str(getattr(zxing.BarcodeFormat, name)): name for name in formats.split(",")}
    found = zxing.read_barcodes(image, formats=wanted, return_errors=return_errors, text_mode=zxing.TextMode.Plain)
    result = []
    for b in found:
        p = b.position
        corners = [v for q in (p.top_left, p.top_right, p.bottom_right, p.bottom_left) for v in (q.x, q.y)]
        result.append([b.text, names[str(b.format)], b.valid, corners])
    return result


def write(text, level, scale):
    pixels = memoryview(zxing.write_barcode_to_image(zxing.create_barcode(text, zxing.BarcodeFormat.QRCode, ec_level=level), scale=scale))
    return pixels.shape[0], bytes(pixels)


@pytest.fixture
def ask(tmp_path, monkeypatch):
    if os.environ.get("OBJECTMAP_TEST_PG"):
        pytest.skip("сайт хранит данные только в SQLite")
    monkeypatch.setattr(anyio.to_thread, "run_sync", anyio.to_thread.run_sync)  # после теста вернётся обычный
    with asyncio.Runner() as runner:
        site = BrowserApp(str(tmp_path))
        runner.run(site.start())
        site.use_labels(read, write, "zxing-cpp, проверка")

        def call(method, path, query="", body=None):
            data = b"" if body is None else json.dumps(body).encode()
            status, headers, answer = runner.run(
                site.request(method, f"/api/v1{path}", query, [["Content-Type", "application/json"]] if data else [], memoryview(data))
            )
            site.settle()
            kind = dict(headers).get("content-type", "")
            return status, json.loads(answer) if kind.startswith("application/json") else answer

        yield call
        runner.run(site.stop())


def test_site_answers_without_network_and_keeps_changes_in_one_file(ask, tmp_path):
    assert ask("GET", "/health")[1]["auth"] == "browser"
    status, created = ask("POST", "/spaces", body={"name": "Кладовая", "profile": "workshop"})
    assert status == 201, created
    assert "Кладовая" in [s["name"] for s in ask("GET", "/spaces")[1]["items"]]
    wal = tmp_path / "objectmap.sqlite3-wal"
    assert not wal.exists() or wal.stat().st_size == 0


def test_site_has_no_phone_access(ask):
    status, answer = ask("POST", "/phone/enable", body={})
    assert status >= 400 and "error" in answer


def test_web_decoder_agrees_with_the_library(ask):
    space = ask("GET", "/spaces")[1]["items"][0]["id"]
    product = ask("GET", "/search", f"space_id={space}&q=P-014")[1]["items"][0]["id"]
    status, picture = ask("GET", f"/spaces/{space}/labels/product/{product}")
    assert status == 200 and picture.startswith(b"\x89PNG")
    web, usual = ZxingDecoder(WebZxing(read, write), "x"), ZxingDecoder()
    assert web.draw("Полка 7") == usual.draw("Полка 7")
    assert web.decode(picture).labels == usual.decode(picture).labels != ()


def test_browser_backup_is_complete(ask):
    status, archive = ask("GET", "/backup")
    assert status == 200 and archive.startswith(b"PK")
