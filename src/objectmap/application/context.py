"""Контекст сценария: транзакция, действующее лицо, время и общие службы."""

from __future__ import annotations

import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session

from ..config import Settings
from ..domain.errors import Forbidden, NotFound
from ..domain.recognition import PhotoMatcher, Reference
from ..infrastructure.db import AuditRecord, Database, Space, utcnow
from ..infrastructure.labels import load_decoder
from ..infrastructure.lan import PhoneAccess
from ..infrastructure.media import MediaStore
from ..infrastructure.vision import load_matcher

MAX_REFERENCES = 2000
ROLES = {"viewer": 1, "operator": 2, "admin": 3}


@dataclass(frozen=True)
class Actor:
    name: str
    is_admin: bool = False
    roles: dict[str, str] = field(default_factory=dict)
    everywhere_role: str | None = None

    def role_in(self, space_id: str) -> str | None:
        return "admin" if self.is_admin else self.roles.get(space_id, self.everywhere_role)


SYSTEM = Actor("system", is_admin=True)


class Services:
    """Долгоживущие зависимости приложения."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.db = Database(settings.database_url)
        self.media = MediaStore(settings.media_dir, settings.max_upload_bytes, settings.max_image_pixels)
        self.labels = load_decoder()
        self.matcher: PhotoMatcher = load_matcher()
        self.phone = PhoneAccess()
        self._references: dict[str, Reference] = {}
        # Опубликованные версии карты неизменяемы, поэтому их графы и сети безопасно кешировать.
        self._cache: dict[Any, Any] = {}
        self._cache_lock = threading.Lock()

    def cached(self, key: Any, build: Callable[[], Any]) -> Any:
        with self._cache_lock:
            if key in self._cache:
                return self._cache[key]
        value = build()
        with self._cache_lock:
            if len(self._cache) >= 128:
                self._cache.pop(next(iter(self._cache)))
            self._cache[key] = value
        return value

    def reference(self, media_id: str, path: Path) -> Reference:
        """Признаки сохранённой фотографии. Файл под этим идентификатором не меняется."""
        known = self._references.get(media_id)
        if known is None:
            known = self.matcher.describe(path.read_bytes())
            with self._cache_lock:
                if len(self._references) >= MAX_REFERENCES:
                    self._references.pop(next(iter(self._references)))
                self._references[media_id] = known
        return known

    @contextmanager
    def scenario(self, actor: Actor, clock: Callable[[], datetime] = utcnow) -> Iterator[Ctx]:
        with self.db.session() as session:
            yield Ctx(session, actor, self, clock)


@dataclass
class Ctx:
    session: Session
    actor: Actor
    services: Services
    clock: Callable[[], datetime] = utcnow

    def space(self, space_id: str, role: str = "viewer") -> Space:
        """Пространство с проверкой прав. Чужое пространство неотличимо от несуществующего."""
        granted = self.actor.role_in(space_id)
        space = self.session.get(Space, space_id) if granted else None
        if space is None:
            raise NotFound("SPACE_NOT_FOUND", "Пространство не найдено")
        if ROLES[granted or "viewer"] < ROLES[role]:
            raise Forbidden("FORBIDDEN", "Недостаточно прав для этой операции", {"required_role": role})
        return space

    def require_admin(self) -> None:
        if not self.actor.is_admin:
            raise Forbidden("FORBIDDEN", "Операция доступна только администратору системы")

    def audit(self, action: str, target: str = "", space_id: str | None = None) -> None:
        self.session.add(AuditRecord(space_id=space_id, actor=self.actor.name, action=action, target=target[:300], at=self.clock()))
