"""Сборка приложения ObjectMap AI 2.0. Импорт модуля не создаёт файлов: база открывается при запуске."""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from importlib.metadata import PackageNotFoundError, version
from typing import Any
from urllib.parse import urlsplit
from uuid import uuid4

from fastapi import FastAPI, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy.exc import IntegrityError, OperationalError
from starlette.exceptions import HTTPException

from .application import phone
from .application.context import SYSTEM, Services
from .application.demo_data import seed
from .config import Settings
from .domain.errors import Conflict, DomainError, Forbidden, Invalid, NotFound, Unavailable
from .infrastructure.lan import PhoneAccess
from .interfaces.api import legacy, v1

log = logging.getLogger("objectmap")
STATUS: tuple[tuple[type[DomainError], int], ...] = (
    (v1.Unauthorized, 401),
    (Forbidden, 403),
    (NotFound, 404),
    (Conflict, 409),
    (Invalid, 422),
    (Unavailable, 503),
)
SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Content-Security-Policy": "default-src 'self'; img-src 'self' blob: data:; style-src 'self' 'unsafe-inline'; "
    "object-src 'none'; base-uri 'none'; frame-ancestors 'none'",
}
NO_STUDIO = (
    "<!doctype html><meta charset=utf-8><title>ObjectMap AI</title>"
    "<p>Интерфейс не собран. Выполните: cd frontend, npm ci, npm run build. API: <a href=/docs>/docs</a>"
)


def app_version() -> str:
    try:
        return version("objectmap-ai")
    except PackageNotFoundError:
        return "0+unknown"


def _error(request: Request, status: int, code: str, message: str, details: Any = None) -> JSONResponse:
    return JSONResponse(
        {"error": {"code": code, "message": message, "request_id": request.state.request_id, "details": details or {}}}, status
    )


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings.from_env()

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        services = Services(settings)
        services.db.migrate()
        if settings.seed_demo:
            seed(services)
        app.state.services = services
        if settings.port and settings.auth == "local":
            with services.scenario(SYSTEM) as ctx:
                phone.resume(services, ctx, app, settings.port)
        yield
        services.phone.close()
        services.db.close()

    app = FastAPI(title="ObjectMap AI API", version=app_version(), lifespan=lifespan)
    _install_errors(app)
    _install_guard(app, settings)
    app.include_router(v1.router)
    app.include_router(legacy.router)
    _install_studio(app, settings)
    return app


def _install_guard(app: FastAPI, settings: Settings) -> None:
    hosts = {*settings.allowed_hosts, "testserver"}

    @app.middleware("http")
    async def guard(request: Request, call_next: Callable[[Request], Awaitable[Response]]) -> Response:
        request.state.request_id = str(uuid4())
        origin = request.headers.get("origin")
        response: Response
        near: PhoneAccess = request.app.state.services.phone
        name = urlsplit(f"//{request.headers.get('host', '')}").hostname
        if name not in hosts and not (near.active and name == near.host):
            # Проверка Host защищает локальный сервер от подмены DNS.
            response = _error(request, 400, "HOST_UNKNOWN", "Сервер не открывается по этому адресу")
        elif settings.auth == "local" and not v1.is_local(request) and not near.active:
            response = _error(request, 403, "LOCAL_ONLY", "Локальный режим доступен только с этого компьютера")
        elif request.method not in ("GET", "HEAD", "OPTIONS") and origin and urlsplit(origin).netloc != request.headers.get("host"):
            # В локальном режиме входа нет, поэтому чужая страница в браузере не должна менять данные.
            response = _error(request, 403, "FOREIGN_ORIGIN", "Запрос с другого сайта отклонён")
        else:
            response = await call_next(request)
        response.headers["X-Request-ID"] = request.state.request_id
        for name, value in SECURITY_HEADERS.items():
            if not (name == "Content-Security-Policy" and request.url.path in ("/docs", "/redoc")):
                response.headers.setdefault(name, value)
        return response


def _install_errors(app: FastAPI) -> None:
    @app.exception_handler(DomainError)
    async def domain(request: Request, exc: DomainError) -> JSONResponse:
        status = next(code for kind, code in STATUS if isinstance(exc, kind))
        return _error(request, status, exc.code, exc.message, exc.details)

    @app.exception_handler(RequestValidationError)
    async def validation(request: Request, exc: RequestValidationError) -> JSONResponse:
        fields = [{"field": ".".join(map(str, e["loc"][1:])), "message": e["msg"]} for e in exc.errors()[:20]]
        return _error(request, 422, "INVALID_INPUT", "Проверьте введённые данные", {"fields": fields})

    @app.exception_handler(HTTPException)
    async def http(request: Request, exc: HTTPException) -> JSONResponse:
        return _error(request, exc.status_code, f"HTTP_{exc.status_code}", str(exc.detail))

    @app.exception_handler(IntegrityError)
    async def integrity(request: Request, exc: IntegrityError) -> JSONResponse:
        log.warning("Нарушение целостности, запрос %s: %s", request.state.request_id, exc.orig)
        return _error(request, 409, "INTEGRITY_CONFLICT", "Операция противоречит текущему состоянию данных")

    @app.exception_handler(OperationalError)
    async def database(request: Request, exc: OperationalError) -> JSONResponse:
        log.error("База данных недоступна, запрос %s: %s", request.state.request_id, exc.orig)
        return _error(request, 503, "DATABASE_UNAVAILABLE", "База данных недоступна")


def _install_studio(app: FastAPI, settings: Settings) -> None:
    index = settings.studio_dir / "index.html"
    app.mount("/assets", StaticFiles(directory=settings.studio_dir / "assets", check_dir=False), name="assets")

    @app.get("/", include_in_schema=False)
    def studio() -> Response:
        return FileResponse(index, headers={"Cache-Control": "no-cache"}) if index.is_file() else HTMLResponse(NO_STUDIO, 503)
