"""Командная строка: запуск, перенос v0.4, резервные копии, пользователи."""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import shutil
import socket
import sqlite3
import sys
import tempfile
import time
import webbrowser
import zipfile
from contextlib import closing
from pathlib import Path, PurePosixPath
from threading import Thread
from urllib.request import urlopen

from sqlalchemy import select
from sqlalchemy.engine import make_url

from .application import access, maps
from .application.context import SYSTEM, Services
from .application.demo_data import seed
from .application.legacy_import import import_legacy
from .config import Settings
from .domain.errors import DomainError
from .infrastructure.db import User, utcnow

LOOPBACK = ("127.0.0.1", "localhost", "::1")


def _sqlite_path(settings: Settings) -> Path:
    url = make_url(settings.database_url)
    if url.get_backend_name() != "sqlite" or not url.database:
        raise SystemExit("Команда работает с файловой базой SQLite. Для PostgreSQL используйте pg_dump и pg_restore")
    return Path(url.database)


def _services(settings: Settings) -> Services:
    services = Services(settings)
    services.db.migrate()
    return services


def backup(settings: Settings, target: Path) -> None:
    """Согласованная копия базы и медиа с контрольными суммами. Сервер можно не останавливать."""
    if target.exists():
        raise SystemExit(f"Файл уже существует: {target}")
    with tempfile.TemporaryDirectory() as folder:
        copy = Path(folder) / "database.sqlite3"
        with closing(sqlite3.connect(_sqlite_path(settings))) as source, closing(sqlite3.connect(copy)) as destination:
            source.backup(destination)
            destination.execute("PRAGMA journal_mode=DELETE")
        files = {"database.sqlite3": copy}
        if settings.media_dir.is_dir():
            files |= {f"media/{p.name}": p for p in sorted(settings.media_dir.iterdir()) if p.is_file() and p.suffix != ".part"}
        manifest = {
            "format": "objectmap-backup",
            "version": 1,
            "created_at": utcnow().isoformat(),
            "files": {name: hashlib.sha256(path.read_bytes()).hexdigest() for name, path in files.items()},
        }
        with zipfile.ZipFile(target, "x", zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("manifest.json", json.dumps(manifest, indent=2))
            for name, path in files.items():
                archive.write(path, name)
    print(f"Резервная копия: {target}, файлов: {len(files)}")


def restore(settings: Settings, source: Path) -> None:
    """Восстановление только в пустое место: действующая база никогда не перезаписывается."""
    database = _sqlite_path(settings)
    if database.exists() or (settings.media_dir.is_dir() and any(settings.media_dir.iterdir())):
        raise SystemExit("База или каталог медиа уже существуют. Укажите новые OBJECTMAP_DATABASE_URL и OBJECTMAP_MEDIA_DIR")
    with tempfile.TemporaryDirectory() as folder, zipfile.ZipFile(source) as archive:
        manifest = json.loads(archive.read("manifest.json"))
        if manifest.get("format") != "objectmap-backup" or manifest.get("version") != 1:
            raise SystemExit("Это не резервная копия ObjectMap")
        staged = {}
        for name, digest in manifest["files"].items():
            inner = PurePosixPath(name)
            if name != "database.sqlite3" and (
                len(inner.parts) != 2 or inner.parts[0] != "media" or inner.name in ("..", ".") or "\\" in name
            ):
                raise SystemExit(f"Недопустимое имя в архиве: {name}")
            staged[name] = Path(folder) / inner.name
            with archive.open(name) as packed, staged[name].open("wb") as unpacked:
                shutil.copyfileobj(packed, unpacked)
            if hashlib.sha256(staged[name].read_bytes()).hexdigest() != digest:
                raise SystemExit(f"Контрольная сумма не совпала: {name}")
        database.parent.mkdir(parents=True, exist_ok=True)
        settings.media_dir.mkdir(parents=True, exist_ok=True)
        for name, path in staged.items():
            shutil.copyfile(path, database if name == "database.sqlite3" else settings.media_dir / path.name)
    _services(settings).db.close()
    print(f"Восстановлено: {database}, медиафайлов: {len(staged) - 1}")


def _health(port: int) -> dict[str, object] | None:
    """Ответ ObjectMap на этом порту; None, если там никого нет или отвечает другая программа."""
    try:
        with urlopen(f"http://127.0.0.1:{port}/api/v1/health", timeout=1) as reply:
            answer = json.load(reply)
    except (OSError, ValueError):
        return None
    return answer if isinstance(answer, dict) and "version" in answer else None


def _busy(port: int) -> bool:
    with closing(socket.socket()) as probe:
        probe.settimeout(1)
        return probe.connect_ex(("127.0.0.1", port)) == 0


def _open_when_ready(port: int) -> None:
    for _ in range(120):
        if _health(port):
            webbrowser.open(f"http://127.0.0.1:{port}")
            return
        time.sleep(0.5)


def serve_and_open(settings: Settings, port: int) -> None:
    """Запуск для показа: свободный порт выбирается сам, страница открывается в браузере.

    Второй запуск той же версии открывает уже работающую программу, а не вторую копию над той же базой.
    """
    from .main import app_version

    running = _health(port)
    if running and running["version"] == app_version():
        print(f"ObjectMap уже работает, открываю http://127.0.0.1:{port}")
        webbrowser.open(f"http://127.0.0.1:{port}")
        return
    port = next((p for p in range(port, port + 20) if not _busy(p)), 0)
    if not port:
        raise SystemExit("Не нашлось свободного порта. Закройте другие запущенные программы и повторите")
    print(f"ObjectMap работает по адресу http://127.0.0.1:{port}\nЧтобы остановить программу, закройте это окно.", flush=True)
    Thread(target=_open_when_ready, args=(port,), daemon=True).start()
    serve(settings, "127.0.0.1", port)


def serve(settings: Settings, host: str, port: int) -> None:
    import uvicorn

    from .main import create_app

    if host not in LOOPBACK and settings.auth != "token":
        raise SystemExit("Сетевой доступ без входа запрещён. Задайте OBJECTMAP_AUTH=token и OBJECTMAP_ALLOWED_HOSTS")
    uvicorn.run(create_app(settings), host=host, port=port, proxy_headers=False)


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="objectmap", description="ObjectMap AI 2.0")
    commands = parser.add_subparsers(dest="command", required=True)
    run = commands.add_parser("serve", help="запустить сервер и интерфейс")
    run.add_argument("--host", default="127.0.0.1")
    run.add_argument("--port", type=int, default=8000)
    run.add_argument("--open", action="store_true", help="открыть страницу в браузере; занятый порт заменяется следующим")
    commands.add_parser("migrate", help="применить миграции базы")
    commands.add_parser("seed", help="создать демонстрационные пространства в пустой базе")
    old = commands.add_parser("import-v04", help="перенести базу v0.4")
    old.add_argument("source", type=Path)
    old.add_argument("--backup-dir", type=Path, default=Path("legacy-backup"))
    for name, text in (("backup", "создать резервную копию"), ("restore", "восстановить копию в новое место")):
        commands.add_parser(name, help=text).add_argument("file", type=Path)
    user = commands.add_parser("user-add", help="создать пользователя и показать его токен")
    user.add_argument("name")
    user.add_argument("--admin", action="store_true")
    allow = commands.add_parser("grant", help="выдать роль в пространстве")
    allow.add_argument("name")
    allow.add_argument("space_id")
    allow.add_argument("role", choices=("viewer", "operator", "admin"))
    return parser


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if isinstance(stream, io.TextIOWrapper):
            stream.reconfigure(errors="replace")  # вывод в файл на нерусской Windows не должен останавливать программу
    args = _parser().parse_args(argv)
    settings = Settings.from_env()
    if args.command == "serve":
        if args.open:
            serve_and_open(settings, args.port)
        else:
            serve(settings, args.host, args.port)
        return 0
    if args.command == "restore":
        restore(settings, args.file)
        return 0
    services = _services(settings)
    try:
        if args.command == "migrate":
            print(f"Схема базы: {services.db.ping()}")
        elif args.command == "seed":
            print(f"Создано пространств: {len(seed(services))}")
        elif args.command == "import-v04":
            if not args.source.is_file():
                raise SystemExit(f"Файл не найден: {args.source}")
            report = import_legacy(services, args.source, args.backup_dir)
            print(json.dumps(report, ensure_ascii=False, indent=2))
            return 0 if all(m["status"] != "failed" for m in report["maps"]) else 1
        elif args.command == "backup":
            backup(settings, args.file)
        elif args.command == "user-add":
            with services.scenario(SYSTEM) as ctx:
                _, token = access.create_user(ctx, args.name, args.admin)
            print(f"Токен (показывается один раз): {token}")
        elif args.command == "grant":
            with services.scenario(SYSTEM) as ctx:
                user = ctx.session.scalar(select(User).where(User.name == args.name))
                if user is None:
                    raise SystemExit("Пользователь не найден")
                maps.grant(ctx, user.id, args.space_id, args.role)
            print("Роль выдана")
    except DomainError as exc:
        print(f"{exc.code}: {exc.message}", file=sys.stderr)
        return 1
    finally:
        services.db.close()
    return 0
