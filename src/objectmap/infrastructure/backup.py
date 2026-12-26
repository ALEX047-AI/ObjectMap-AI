"""Согласованная копия базы SQLite и изображений с контрольными суммами. Сервер можно не останавливать."""

from __future__ import annotations

import hashlib
import json
import re
import shutil
import sqlite3
import tempfile
import zipfile
from contextlib import closing
from datetime import date
from pathlib import Path, PurePosixPath

from sqlalchemy.engine import make_url

from ..config import Settings
from ..domain.errors import Conflict, Invalid, Unavailable
from .db import utcnow

KEEP_DAILY = 7


def sqlite_path(settings: Settings) -> Path:
    url = make_url(settings.database_url)
    if url.get_backend_name() != "sqlite" or not url.database:
        raise Unavailable("BACKUP_SQLITE_ONLY", "Копия делается для файловой базы SQLite. Для PostgreSQL используйте pg_dump и pg_restore")
    return Path(url.database)


def write_backup(settings: Settings, target: Path) -> int:
    """Записать копию в новый файл и вернуть число файлов в ней."""
    if target.exists():
        raise Conflict("FILE_EXISTS", f"Файл уже существует: {target}")
    source_path = sqlite_path(settings)
    part = target.with_name(target.name + ".part")
    with tempfile.TemporaryDirectory() as folder:
        copy = Path(folder) / "database.sqlite3"
        with closing(sqlite3.connect(source_path)) as source, closing(sqlite3.connect(copy)) as destination:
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
        with zipfile.ZipFile(part, "w", zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("manifest.json", json.dumps(manifest, indent=2))
            for name, path in files.items():
                archive.write(path, name)
    part.replace(target)  # недописанная копия никогда не выглядит готовой
    return len(files)


def unpack_backup(settings: Settings, source: Path) -> int:
    """Разложить копию в пустое место, проверив каждый файл. Возвращает число изображений."""
    database = sqlite_path(settings)
    with tempfile.TemporaryDirectory() as folder, zipfile.ZipFile(source) as archive:
        manifest = json.loads(archive.read("manifest.json"))
        if manifest.get("format") != "objectmap-backup" or manifest.get("version") != 1:
            raise Invalid("BACKUP_FORMAT", "Это не резервная копия ObjectMap")
        staged = {}
        for name, digest in manifest["files"].items():
            inner = PurePosixPath(name)
            if name != "database.sqlite3" and (
                len(inner.parts) != 2 or inner.parts[0] != "media" or inner.name in ("..", ".") or "\\" in name
            ):
                raise Invalid("BACKUP_NAME", f"Недопустимое имя в архиве: {name}")
            staged[name] = Path(folder) / inner.name
            with archive.open(name) as packed, staged[name].open("wb") as unpacked:
                shutil.copyfileobj(packed, unpacked)
            if hashlib.sha256(staged[name].read_bytes()).hexdigest() != digest:
                raise Invalid("BACKUP_SUM", f"Контрольная сумма не совпала: {name}")
        database.parent.mkdir(parents=True, exist_ok=True)
        settings.media_dir.mkdir(parents=True, exist_ok=True)
        for name, path in staged.items():
            shutil.copyfile(path, database if name == "database.sqlite3" else settings.media_dir / path.name)
    return len(staged) - 1


def daily_backup(settings: Settings, today: date) -> Path | None:
    """Раз в день сохранить копию в папку backups рядом с базой и оставить семь последних."""
    if make_url(settings.database_url).get_backend_name() != "sqlite":
        return None
    database = sqlite_path(settings)
    if not database.is_file():
        return None
    folder = database.parent / "backups"
    target = folder / f"objectmap-{today:%Y-%m-%d}.zip"
    if target.exists():
        return None
    folder.mkdir(exist_ok=True)
    write_backup(settings, target)
    ours = sorted(p for p in folder.iterdir() if re.fullmatch(r"objectmap-\d{4}-\d\d-\d\d\.zip", p.name))
    for old in ours[:-KEEP_DAILY]:
        old.unlink()
    return target
