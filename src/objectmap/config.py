"""Настройки из переменных окружения. Секреты в код и репозиторий не попадают."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path


@dataclass(frozen=True)
class Settings:
    database_url: str = "sqlite:///objectmap2.sqlite3"
    media_dir: Path = Path("objectmap2-media")
    # local — без входа, только с этого компьютера; token — вход по токену и серверные роли;
    # browser — сайт без сервера: программа целиком работает внутри одной вкладки браузера.
    auth: str = "local"
    allowed_hosts: tuple[str, ...] = ("127.0.0.1", "localhost")
    max_upload_bytes: int = 15 * 1024 * 1024
    max_image_pixels: int = 40_000_000
    seed_demo: bool = True
    # Порт запущенного сервера: телефон подключается к нему же. None, если сервер запущен не командой objectmap.
    port: int | None = None
    studio_dir: Path = field(default_factory=lambda: Path(__file__).resolve().parent / "studio")

    def __post_init__(self) -> None:
        if self.auth not in ("local", "token", "browser"):
            raise ValueError("OBJECTMAP_AUTH: допустимы значения local и token")

    @classmethod
    def from_env(cls) -> Settings:
        env = os.environ
        hosts = tuple(h.strip() for h in env.get("OBJECTMAP_ALLOWED_HOSTS", "").split(",") if h.strip())
        return cls(
            database_url=env.get("OBJECTMAP_DATABASE_URL", cls.database_url),
            media_dir=Path(env.get("OBJECTMAP_MEDIA_DIR", str(cls.media_dir))),
            auth=env.get("OBJECTMAP_AUTH", "local"),
            allowed_hosts=("127.0.0.1", "localhost", *hosts),
            seed_demo=env.get("OBJECTMAP_SEED_DEMO", "1") != "0",
        )
