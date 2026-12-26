"""Сайт без сервера: та же программа внутри вкладки браузера.

Интерпретатор Python в WebAssembly (Pyodide) запускает обычное приложение, а страница передаёт ему
запросы напрямую, без сети. База и снимки лежат в хранилище браузера. Потоков в браузере нет,
поэтому работа, которую сервер отдаёт потокам, выполняется сразу.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from pathlib import Path
from typing import Any

import anyio.to_thread
from fastapi import FastAPI

from .config import Settings
from .infrastructure.labels import ZxingDecoder
from .infrastructure.vision import load_matcher
from .infrastructure.zxing_web import Read, WebZxing, Write
from .main import create_app

HOST = "localhost"


async def _run_here(func: Callable[..., Any], *args: Any, **_: Any) -> Any:
    return func(*args)


class BrowserApp:
    def __init__(self, folder: str) -> None:
        root = Path(folder)
        self.settings = Settings(
            database_url=f"sqlite:///{root}/objectmap.sqlite3", media_dir=root / "media", auth="browser", studio_dir=root / "none"
        )
        self.app: FastAPI = create_app(self.settings)
        self._life = self.app.router.lifespan_context(self.app)

    async def start(self) -> None:
        anyio.to_thread.run_sync = _run_here  # type: ignore[assignment]
        await self._life.__aenter__()

    async def stop(self) -> None:
        await self._life.__aexit__(None, None, None)

    def use_labels(self, read: Read, write: Write, version: str) -> None:
        self.app.state.services.labels = ZxingDecoder(WebZxing(read, write), version)

    def use_vision(self) -> None:
        """OpenCV большая, поэтому загружается после первого экрана."""
        self.app.state.services.matcher = load_matcher()

    def settle(self) -> None:
        """Собрать базу в один файл перед записью в хранилище браузера."""
        with self.app.state.services.db.engine.connect() as connection:
            connection.connection.driver_connection.execute("PRAGMA wal_checkpoint(TRUNCATE)")

    async def request(
        self, method: str, path: str, query: str, headers: Iterable[Iterable[str]], body: bytes | memoryview
    ) -> tuple[int, list[tuple[str, str]], bytes]:
        status, answer_headers, chunks = 0, [], []
        waiting = [{"type": "http.request", "body": bytes(body), "more_body": False}]

        async def receive() -> dict[str, Any]:
            return waiting.pop() if waiting else {"type": "http.disconnect"}

        async def send(message: Any) -> None:
            nonlocal status, answer_headers
            if message["type"] == "http.response.start":
                status = message["status"]
                answer_headers = [(k.decode("latin-1"), v.decode("latin-1")) for k, v in message["headers"]]
            else:
                chunks.append(bytes(message.get("body", b"")))

        given = [(k.lower().encode("latin-1"), v.encode("latin-1")) for k, v in headers]
        scope = {
            "type": "http",
            "asgi": {"version": "3.0"},
            "http_version": "1.1",
            "method": method,
            "scheme": "http",
            "path": path,
            "raw_path": path.encode(),
            "query_string": query.encode("latin-1"),
            "root_path": "",
            "headers": [(b"host", HOST.encode()), (b"content-length", str(len(body)).encode()), *given],
            "client": ("127.0.0.1", 0),
            "server": (HOST, 80),
        }
        await self.app(scope, receive, send)
        return status, answer_headers, b"".join(chunks)
