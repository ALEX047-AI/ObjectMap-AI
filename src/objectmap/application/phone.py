"""Подключение телефонов. Включает доступ и выдаёт коды только этот компьютер."""

from __future__ import annotations

from typing import Any

from sqlalchemy import select

from ..domain.errors import Conflict, NotFound, Unavailable
from ..infrastructure.db import AppSetting, User
from ..infrastructure.lan import CODE_LIFE_S, private_addresses
from . import access
from .context import ROLES, Ctx, Services

ENABLED = "phone.address"


def _available(ctx: Ctx) -> None:
    ctx.require_admin()
    if ctx.services.settings.auth != "local":
        raise Conflict("PHONE_NOT_NEEDED", "Сервер уже открыт в сети. Выдайте телефону токен командой objectmap user-add")


def state(ctx: Ctx) -> dict[str, Any]:
    _available(ctx)
    phone = ctx.services.phone
    addresses = private_addresses()
    devices = ctx.session.scalars(
        select(User).where(User.everywhere_role.is_not(None), User.disabled.is_(False)).order_by(User.created_at.desc())
    )
    return {
        "active": phone.active,
        "url": phone.url,
        "addresses": addresses,
        # Компьютер перешёл в другую сеть: прежний адрес телефону уже не ответит.
        "moved": phone.active and phone.host not in addresses,
        "devices": [
            {"id": d.id, "name": d.name, "role": d.everywhere_role, "created_at": d.created_at, "last_seen_at": d.last_seen_at}
            for d in devices
        ],
    }


def enable(ctx: Ctx, app: Any, port: int, address: str | None) -> dict[str, Any]:
    _available(ctx)
    ctx.services.phone.open(app, port, address)
    ctx.session.merge(AppSetting(key=ENABLED, value=address or ""))
    ctx.audit("phone.enable", ctx.services.phone.url)
    return state(ctx)


def disable(ctx: Ctx) -> dict[str, Any]:
    _available(ctx)
    ctx.services.phone.close()
    saved = ctx.session.get(AppSetting, ENABLED)
    if saved:
        ctx.session.delete(saved)
    ctx.audit("phone.disable")
    return state(ctx)


def resume(services: Services, ctx: Ctx, app: Any, port: int) -> bool:
    """После перезапуска программы открыть адрес снова, если человек его включал."""
    saved = ctx.session.get(AppSetting, ENABLED)
    if saved is None or services.settings.auth != "local":
        return False
    wanted = saved.value if saved.value in private_addresses() else None
    try:
        services.phone.open(app, port, wanted)
    except Unavailable:
        return False  # сети сейчас нет: на компьютере программа работает как обычно
    return True


def invite(ctx: Ctx, role: str) -> dict[str, Any]:
    """Одноразовый код. В адресе он стоит после #, поэтому не попадает в журналы сервера."""
    _available(ctx)
    if role not in ROLES:
        raise NotFound("ROLE_UNKNOWN", "Нет такой роли")
    phone = ctx.services.phone
    if not phone.active:
        raise Conflict("PHONE_CLOSED", "Сначала включите доступ с телефона")
    code = phone.invite(role)
    return {"code": code, "url": f"{phone.url}/#pair={code}", "expires_in_s": CODE_LIFE_S}


def picture(ctx: Ctx, code: str) -> bytes:
    _available(ctx)
    if not ctx.services.phone.active:
        raise Conflict("PHONE_CLOSED", "Сначала включите доступ с телефона")
    return ctx.services.labels.draw(f"{ctx.services.phone.url}/#pair={code}")


def claim(ctx: Ctx, code: str, device: str) -> dict[str, Any]:
    role = ctx.services.phone.redeem(code)
    device = " ".join(device.split())[:60] or "Телефон"
    taken = set(ctx.session.scalars(select(User.name).where(User.name.like(f"{device}%"))))
    name = next(n for n in (device, *(f"{device} {i}" for i in range(2, 10_000))) if n not in taken)
    user, token = access.create_user(ctx, name, everywhere_role=role)
    ctx.audit("phone.pair", f"{user.name}:{role}")
    return {"token": token, "name": user.name, "role": role}


def forget(ctx: Ctx, device_id: str) -> None:
    _available(ctx)
    user = ctx.session.get(User, device_id)
    if user is None or user.everywhere_role is None or user.disabled:
        raise NotFound("DEVICE_NOT_FOUND", "Такого телефона нет")
    user.disabled = True
    ctx.audit("phone.forget", user.name)
