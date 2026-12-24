"""Учётные записи для сетевого режима. Токен показывается один раз, в базе хранится только хеш."""

from __future__ import annotations

import hashlib
import secrets
from datetime import timedelta

from sqlalchemy import select

from ..domain.errors import Conflict
from ..infrastructure.db import Membership, User
from .context import Actor, Ctx

# Время последнего обращения пишется не чаще: иначе каждое чтение превращалось бы в запись базы.
SEEN_EVERY = timedelta(minutes=5)


def _hash(token: str) -> str:
    # Токен содержит 256 бит случайности, поэтому медленный хеш паролей не требуется.
    return hashlib.sha256(token.encode()).hexdigest()


def create_user(ctx: Ctx, name: str, is_admin: bool = False, everywhere_role: str | None = None) -> tuple[User, str]:
    ctx.require_admin()
    if ctx.session.scalar(select(User.id).where(User.name == name)):
        raise Conflict("USER_EXISTS", "Пользователь с таким именем уже есть")
    token = secrets.token_urlsafe(32)
    user = User(name=name, token_hash=_hash(token), is_admin=is_admin, everywhere_role=everywhere_role, created_at=ctx.clock())
    ctx.session.add(user)
    ctx.session.flush()
    ctx.audit("user.create", name)
    return user, token


def authenticate(ctx: Ctx, token: str) -> Actor | None:
    user = ctx.session.scalar(select(User).where(User.token_hash == _hash(token), User.disabled.is_(False)))
    if user is None:
        return None
    roles = {m.space_id: m.role for m in ctx.session.scalars(select(Membership).where(Membership.user_id == user.id))}
    now = ctx.clock()
    if user.last_seen_at is None or now - user.last_seen_at > SEEN_EVERY:
        user.last_seen_at = now
    return Actor(user.name, user.is_admin, roles, user.everywhere_role)
