"""REST-контракт /api/v1. Обработчики только переводят HTTP в сценарии приложения."""

from __future__ import annotations

import shutil
import tempfile
from collections.abc import Iterator
from datetime import datetime
from pathlib import Path as FilePath
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Path, Query, Request, Response, UploadFile
from fastapi.responses import FileResponse
from pydantic import AwareDatetime
from sqlalchemy import select
from starlette.background import BackgroundTask

from ...application import ask, catalog, guide, labels, maps, memory, phone, recognition, tour, transfer
from ...application.access import authenticate
from ...application.capabilities import capability_list
from ...application.context import Actor, Ctx, Services
from ...application.profiles import PROFILES
from ...domain.addressing import rack_template, resolve_address
from ...domain.errors import DomainError, NotFound
from ...domain.quickplan import Room
from ...infrastructure.backup import write_backup
from ...infrastructure.db import AuditRecord, MediaAsset, new_id
from ...infrastructure.tables import MAX_FILE, table_text
from . import schemas as s

LOCAL_ACTOR = Actor("local", is_admin=True)
PAIRING = Actor("phone", is_admin=True)


class Unauthorized(DomainError):
    pass


def is_local(request: Request) -> bool:
    """Запрос пришёл с этого же компьютера и на его внутренний адрес, а не на адрес для телефона."""
    near = request.app.state.services.phone
    if near.active and tuple(request.scope.get("server") or ()) == (near.host, near.port):
        return False
    return request.client is not None and request.client.host in ("127.0.0.1", "::1", "testclient")


def get_ctx(request: Request) -> Iterator[Ctx]:
    services: Services = request.app.state.services
    actor: Actor | None = LOCAL_ACTOR
    if services.settings.auth == "token" or not is_local(request):
        scheme, _, token = request.headers.get("authorization", "").partition(" ")
        with services.scenario(LOCAL_ACTOR) as ctx:
            actor = authenticate(ctx, token) if scheme.lower() == "bearer" and token else None
    if actor is None:
        raise Unauthorized("UNAUTHORIZED", "Войдите по токену доступа")
    with services.scenario(actor) as ctx:
        yield ctx


# scope="function": транзакция фиксируется до отправки ответа, иначе клиент мог бы получить «сохранено» раньше записи.
C = Annotated[Ctx, Depends(get_ctx, scope="function")]
Limit = Annotated[int, Query(ge=1, le=200)]
Offset = Annotated[int, Query(ge=0)]

router = APIRouter(prefix="/api/v1")


@router.get("/health", tags=["Система"])
def health(request: Request) -> dict[str, Any]:
    auth = request.app.state.services.settings.auth
    return {"status": "ok", "version": request.app.version, "auth": "code" if auth == "local" and not is_local(request) else auth}


@router.get("/ready", tags=["Система"])
def ready(request: Request) -> dict[str, Any]:
    return {"status": "ok", "schema": request.app.state.services.db.ping()}


@router.get("/me", tags=["Система"])
def me(ctx: C) -> dict[str, Any]:
    return {"name": ctx.actor.name, "is_admin": ctx.actor.is_admin}


@router.get("/capabilities", tags=["Система"])
def capabilities(request: Request) -> dict[str, Any]:
    return {"items": capability_list(request.app.state.services.labels.version, request.app.state.services.matcher.version)}


@router.get("/profiles", tags=["Система"])
def profiles() -> dict[str, Any]:
    return PROFILES


# ---------- телефон ----------


@router.get("/phone", tags=["Телефон"])
def phone_state(ctx: C) -> dict[str, Any]:
    return phone.state(ctx)


@router.post("/phone/enable", tags=["Телефон"])
def phone_enable(ctx: C, request: Request, body: s.PhoneEnable) -> dict[str, Any]:
    port = ctx.services.settings.port or (request.scope.get("server") or ("", 0))[1] or 0
    return phone.enable(ctx, request.app, port if port >= 1024 else 8000, body.address)  # порты до 1024 обычной программе закрыты


@router.post("/phone/disable", tags=["Телефон"])
def phone_disable(ctx: C) -> dict[str, Any]:
    return phone.disable(ctx)


@router.post("/phone/invitations", status_code=201, tags=["Телефон"])
def phone_invite(ctx: C, body: s.PhoneInvite) -> dict[str, Any]:
    return phone.invite(ctx, body.role)


@router.get("/phone/qr/{code}", tags=["Телефон"], response_class=Response)
def phone_qr(ctx: C, code: Annotated[str, Path(pattern="^[A-Z2-9]{8}$")]) -> Response:
    """QR с адресом и кодом подключения. Рисуется на этом компьютере."""
    return Response(phone.picture(ctx, code), media_type="image/png")


@router.post("/phone/claim", status_code=201, tags=["Телефон"])
def phone_claim(request: Request, body: s.PhoneClaim) -> dict[str, Any]:
    """Обменять одноразовый код на постоянный токен устройства. Единственный запрос телефона без токена."""
    with request.app.state.services.scenario(PAIRING) as ctx:
        return phone.claim(ctx, body.code, body.device)


@router.delete("/phone/devices/{device_id}", status_code=204, tags=["Телефон"])
def phone_forget(ctx: C, device_id: str) -> None:
    phone.forget(ctx, device_id)


# ---------- пространства ----------


@router.get("/spaces", tags=["Пространства"])
def list_spaces(ctx: C) -> dict[str, Any]:
    return {"items": maps.list_spaces(ctx)}


@router.post("/spaces", status_code=201, tags=["Пространства"])
def create_space(ctx: C, body: s.SpaceCreate) -> dict[str, Any]:
    return maps.space_view(ctx, maps.create_space(ctx, body.name, body.profile, body.description))


@router.get("/spaces/{space_id}", tags=["Пространства"])
def get_space(ctx: C, space_id: str) -> dict[str, Any]:
    return maps.space_view(ctx, ctx.space(space_id))


@router.patch("/spaces/{space_id}", tags=["Пространства"])
def patch_space(ctx: C, space_id: str, body: s.SpacePatch) -> dict[str, Any]:
    return maps.space_view(ctx, maps.update_space(ctx, space_id, body.name, body.description, body.profile))


@router.post("/spaces/{space_id}/floors", status_code=201, tags=["Пространства"])
def create_floor(ctx: C, space_id: str, body: s.FloorCreate) -> dict[str, Any]:
    maps.add_floor(ctx, space_id, body.code, body.name)
    return maps.space_view(ctx, ctx.space(space_id))


@router.get("/spaces/{space_id}/integrity", tags=["Пространства"])
def integrity(ctx: C, space_id: str) -> dict[str, Any]:
    return memory.integrity(ctx, space_id)


@router.get("/spaces/{space_id}/usg", tags=["Пространства"])
def usg(ctx: C, space_id: str) -> dict[str, Any]:
    return memory.usg_projection(ctx, space_id)


@router.get("/spaces/{space_id}/analytics", tags=["Пространства"])
def analytics(ctx: C, space_id: str) -> dict[str, Any]:
    return guide.analytics(ctx, space_id)


@router.get("/spaces/{space_id}/audit", tags=["Пространства"])
def audit(ctx: C, space_id: str, limit: Limit = 50) -> dict[str, Any]:
    ctx.space(space_id, "admin")
    rows = ctx.session.scalars(select(AuditRecord).where(AuditRecord.space_id == space_id).order_by(AuditRecord.at.desc()).limit(limit))
    return {"items": [{"actor": r.actor, "action": r.action, "target": r.target, "at": r.at} for r in rows]}


# ---------- карты ----------


@router.get("/spaces/{space_id}/maps", tags=["Карты"])
def list_maps(ctx: C, space_id: str) -> dict[str, Any]:
    return {"items": maps.list_versions(ctx, space_id)}


@router.post("/spaces/{space_id}/maps", status_code=201, tags=["Карты"])
def create_draft(ctx: C, space_id: str, body: s.DraftCreate) -> dict[str, Any]:
    return maps.map_document(ctx, maps.create_draft(ctx, space_id, body.floor_id, body.source_version_id, body.empty))


@router.get("/maps/{map_id}", tags=["Карты"])
def get_map(ctx: C, map_id: str) -> dict[str, Any]:
    return maps.map_document(ctx, maps.get_version(ctx, map_id))


@router.patch("/maps/{map_id}", tags=["Карты"])
def patch_map(ctx: C, map_id: str, body: s.MapPatch) -> dict[str, Any]:
    return maps.map_document(ctx, maps.save_draft(ctx, map_id, body.expected_revision, [op.model_dump() for op in body.ops]))


@router.delete("/maps/{map_id}", status_code=204, tags=["Карты"])
def delete_draft(ctx: C, map_id: str) -> None:
    maps.discard_draft(ctx, map_id)


@router.post("/maps/{map_id}/validate", tags=["Карты"])
def validate_map(ctx: C, map_id: str, body: s.MapCheck) -> dict[str, Any]:
    issues = maps.diagnose(ctx, maps.get_version(ctx, map_id), [op.model_dump() for op in body.ops])
    return {"publishable": all(i.severity == "warning" for i in issues), "issues": [i.as_dict() for i in issues]}


@router.post("/maps/{map_id}/publish", tags=["Карты"])
def publish_map(ctx: C, map_id: str, body: s.MapPublish) -> dict[str, Any]:
    return maps.version_view(maps.publish(ctx, map_id, body.expected_revision, body.note))


@router.post("/maps/{map_id}/plan", tags=["Карты"])
def attach_plan(ctx: C, map_id: str, body: s.PlanAttach) -> dict[str, Any]:
    return maps.map_document(ctx, maps.attach_plan(ctx, map_id, body.expected_revision, body.media_id))


@router.post("/maps/{map_id}/calibrate", tags=["Карты"])
def calibrate(ctx: C, map_id: str, body: s.Calibrate) -> dict[str, Any]:
    return maps.map_document(ctx, maps.calibrate(ctx, map_id, body.expected_revision, body.p1, body.p2, body.length_m))


@router.post("/maps/{map_id}/scale", tags=["Карты"])
def scale(ctx: C, map_id: str, body: s.ScaleCheck) -> dict[str, Any]:
    return maps.map_document(ctx, maps.set_scale_verified(ctx, map_id, body.expected_revision, body.verified))


@router.put("/maps/{map_id}/passability", tags=["Карты"])
def passability(ctx: C, map_id: str, body: s.Passability) -> dict[str, Any]:
    """Задать габариты профилей движения для черновика. Пустой набор снимает проверку ширины."""
    profiles = {name: p.model_dump() for name, p in body.profiles.items()}
    return maps.map_document(ctx, maps.set_passability(ctx, map_id, body.expected_revision, profiles))


@router.post("/maps/{map_id}/propose-paths", tags=["Карты"])
def propose_paths(ctx: C, map_id: str, body: s.PathProposal) -> dict[str, Any]:
    """Прототип: предложить проходы по геометрии черновика. Ничего не сохраняет и не публикует."""
    return maps.propose_paths(ctx, map_id, [op.model_dump() for op in body.ops], body.access_profile)


@router.post("/maps/{map_id}/resolve-address", tags=["Карты"])
def resolve(ctx: C, map_id: str, body: s.AddressQuery) -> dict[str, Any]:
    graph = maps.load_graph(ctx, maps.get_version(ctx, map_id))
    return resolve_address(graph, body.x, body.y, body.z, body.uncertainty_m).as_dict()


@router.get("/maps/{map_id}/racks/{rack_id}", tags=["Карты"])
def rack(ctx: C, map_id: str, rack_id: str, as_of: AwareDatetime | None = None) -> dict[str, Any]:
    """Схема стеллажа. contents_source=journal: содержимое восстановлено по журналу на contents_as_of."""
    return guide.rack_detail(ctx, map_id, rack_id, as_of)


@router.get("/maps/{map_id}/entities/{entity_id}/relations", tags=["Карты"])
def entity_relations(ctx: C, map_id: str, entity_id: str) -> dict[str, Any]:
    return {"items": guide.neighbours(ctx, map_id, entity_id)}


@router.post("/tools/quick-plan", tags=["Карты"])
def preview_quick_plan(ctx: C, body: s.RoomSketch) -> dict[str, Any]:
    """Показать типовой план по размерам комнаты. Ничего не сохраняет."""
    return maps.preview_quick_plan(Room(**body.model_dump()))


@router.post("/maps/{map_id}/quick-plan", tags=["Карты"])
def quick_plan(ctx: C, map_id: str, body: s.QuickPlan) -> dict[str, Any]:
    """Заполнить пустой черновик типовым планом. Габариты и расстановка условные до проверки на месте."""
    room = Room(**body.model_dump(exclude={"expected_revision"}))
    return maps.map_document(ctx, maps.apply_quick_plan(ctx, map_id, body.expected_revision, room))


@router.post("/tools/rack-template", tags=["Карты"])
def make_rack(ctx: C, body: s.RackTemplate) -> dict[str, Any]:
    """Рассчитать разбивку стеллажа. Ничего не сохраняет: сущности добавляются в черновик обычным PATCH."""
    return {"entities": [maps.entity_view(e) for e in rack_template(new_id, **body.model_dump())]}


# ---------- каталог ----------


@router.get("/search", tags=["Каталог"])
def search(
    ctx: C,
    space_id: str,
    q: Annotated[str, Query(max_length=200)] = "",
    category: str | None = None,
    rack: str | None = None,
    level: str | None = None,
    placed: bool | None = None,
    limit: Limit = 50,
    offset: Offset = 0,
) -> dict[str, Any]:
    return catalog.search(ctx, space_id, q=q, category=category, rack=rack, level=level, placed=placed, limit=limit, offset=offset)


@router.get("/spaces/{space_id}/ask", tags=["Каталог"])
def ask_question(ctx: C, space_id: str, q: Annotated[str, Query(min_length=1, max_length=300)]) -> dict[str, Any]:
    """Ответить на вопрос обычными словами. Разбор по правилам, без языковой модели; данные не меняются."""
    return ask.answer(ctx, space_id, q)


@router.get("/spaces/{space_id}/facets", tags=["Каталог"])
def facets(ctx: C, space_id: str) -> dict[str, Any]:
    return catalog.facets(ctx, space_id)


def _product(ctx: Ctx, product_id: str) -> dict[str, Any]:
    product = catalog.get_product(ctx, product_id)
    return catalog.product_views(ctx, product.space_id, [product])[0]


@router.post("/spaces/{space_id}/products", status_code=201, tags=["Каталог"])
def create_product(ctx: C, space_id: str, body: s.ProductCreate) -> dict[str, Any]:
    return _product(ctx, catalog.create_product(ctx, space_id, body.model_dump()).id)


@router.get("/products/{product_id}", tags=["Каталог"])
def get_product(ctx: C, product_id: str) -> dict[str, Any]:
    return _product(ctx, product_id)


@router.patch("/products/{product_id}", tags=["Каталог"])
def patch_product(ctx: C, product_id: str, body: s.ProductPatch) -> dict[str, Any]:
    data = body.model_dump(exclude_unset=True, exclude={"expected_revision"})
    data = {k: v for k, v in data.items() if v is not None or k == "image_id"}
    catalog.update_product(ctx, product_id, body.expected_revision, data)
    return _product(ctx, product_id)


@router.delete("/products/{product_id}", status_code=204, tags=["Каталог"])
def delete_product(ctx: C, product_id: str) -> None:
    catalog.delete_product(ctx, product_id)


@router.post("/products/{product_id}/instances", status_code=201, tags=["Каталог"])
def create_instance(ctx: C, product_id: str, body: s.InstanceCreate) -> dict[str, Any]:
    return catalog.instance_view(catalog.create_instance(ctx, product_id, body.external_id, body.label))


@router.post("/placements", status_code=201, tags=["Размещения"])
def create_placement(ctx: C, body: s.PlacementCreate) -> dict[str, Any]:
    memory.add_placement(
        ctx, body.product_id, body.expected_revision, body.cell_id, body.quantity, body.instance_id, body.position, body.reason
    )
    return _product(ctx, body.product_id)


@router.patch("/placements/{placement_id}", tags=["Размещения"])
def patch_placement(ctx: C, placement_id: str, body: s.PlacementPatch) -> dict[str, Any]:
    event = memory.change_placement(ctx, placement_id, **body.model_dump())
    return _product(ctx, str(event.product_id))


@router.post("/placements/{placement_id}/remove", tags=["Размещения"])
def remove_placement(ctx: C, placement_id: str, body: s.PlacementRemove) -> dict[str, Any]:
    return _product(ctx, str(memory.remove_placement(ctx, placement_id, body.expected_revision, body.reason).product_id))


# ---------- навигация ----------


@router.post("/routes/plan", tags=["SpatialGuide"])
def plan_route(ctx: C, body: s.RoutePlan) -> dict[str, Any]:
    data = body.model_dump()
    return guide.plan_route(ctx, placement_id=data.pop("target_placement_id"), **data)


@router.get("/spaces/{space_id}/blocks", tags=["SpatialGuide"])
def list_blocks(ctx: C, space_id: str) -> dict[str, Any]:
    ctx.space(space_id)
    return {
        "items": [
            {"relation_id": b.relation_id, "reason": b.reason, "actor": b.actor, "blocked_at": b.blocked_at}
            for b in memory.blocked_passages(ctx, space_id).values()
        ]
    }


@router.post("/spaces/{space_id}/blocks", status_code=201, tags=["SpatialGuide"])
def create_block(ctx: C, space_id: str, body: s.BlockCreate) -> dict[str, Any]:
    block = memory.block_passage(ctx, space_id, body.relation_id, body.reason)
    return {"relation_id": block.relation_id, "reason": block.reason, "actor": block.actor, "blocked_at": block.blocked_at}


@router.delete("/spaces/{space_id}/blocks/{relation_id}", status_code=204, tags=["SpatialGuide"])
def delete_block(ctx: C, space_id: str, relation_id: str) -> None:
    memory.unblock_passage(ctx, space_id, relation_id)


# ---------- память ----------


@router.post("/routes/tour", tags=["Навигация"])
def picking(ctx: C, body: s.PickingPlan) -> dict[str, Any]:
    """Обойти все предметы списка за один проход. exact=false: порядок найден приближённо."""
    return tour.plan_picking(ctx, **body.model_dump())


@router.post("/observations", status_code=201, tags=["ObjectMemory"])
def create_observation(ctx: C, body: s.ObservationCreate) -> dict[str, Any]:
    data = body.model_dump(exclude={"space_id"})
    return memory.observation_views(ctx, body.space_id, [memory.record_observation(ctx, body.space_id, data)])[0]


@router.get("/observations", tags=["ObjectMemory"])
def list_observations(
    ctx: C,
    space_id: str,
    status: str | None = None,
    product_id: str | None = None,
    since: AwareDatetime | None = None,
    until: AwareDatetime | None = None,
    limit: Limit = 50,
    offset: Offset = 0,
) -> dict[str, Any]:
    return memory.list_observations(
        ctx, space_id, status=status, product_id=product_id, since=since, until=until, limit=limit, offset=offset
    )


@router.post("/observations/{observation_id}/confirm", tags=["ObjectMemory"])
def confirm(ctx: C, observation_id: str, body: s.ObservationConfirm) -> dict[str, Any]:
    return memory.confirm_observation(ctx, observation_id, body.model_dump())


@router.post("/observations/{observation_id}/reject", tags=["ObjectMemory"])
def reject(ctx: C, observation_id: str, body: s.ObservationReject) -> dict[str, Any]:
    observation = memory.reject_observation(ctx, observation_id, body.reason)
    return memory.observation_views(ctx, observation.space_id, [observation])[0]


@router.get("/changes", tags=["ObjectMemory"])
def changes(
    ctx: C,
    space_id: str,
    product_id: str | None = None,
    before_seq: int | None = None,
    since: AwareDatetime | None = None,
    until: AwareDatetime | None = None,
    limit: Limit = 50,
) -> dict[str, Any]:
    return memory.list_changes(ctx, space_id, product_id=product_id, before_seq=before_seq, since=since, until=until, limit=limit)


@router.get("/snapshots", tags=["ObjectMemory"])
def snapshots(ctx: C, space_id: str, as_of: AwareDatetime | None = None) -> dict[str, Any]:
    moment: datetime = as_of or ctx.clock()
    return memory.snapshot(ctx, space_id, moment)


@router.get("/snapshots/compare", tags=["ObjectMemory"])
def compare(ctx: C, space_id: str, start: AwareDatetime, end: AwareDatetime) -> dict[str, Any]:
    return memory.compare(ctx, space_id, start, end)


# ---------- медиа ----------


@router.post("/spaces/{space_id}/media", status_code=201, tags=["Медиа"])
def upload(ctx: C, space_id: str, file: UploadFile) -> dict[str, Any]:
    data = file.file.read(ctx.services.media.max_bytes + 1)
    media = catalog.save_media(ctx, space_id, data, file.filename or "")
    return {"id": media.id, "mime": media.mime, "size": media.size, "width": media.width, "height": media.height, "sha256": media.sha256}


@router.post("/spaces/{space_id}/scan", tags=["Метки"])
def scan(ctx: C, space_id: str, file: UploadFile) -> dict[str, Any]:
    """Прочитать QR и штрихкоды на снимке или кадре камеры.

    Изображение не сохраняется, наблюдение не создаётся. Текст метки недоверенный: он только
    сравнивается с известными объектами пространства.
    """
    return labels.scan(ctx, space_id, file.file.read(ctx.services.media.max_bytes + 1))


@router.post("/spaces/{space_id}/recognise", tags=["Метки"])
def recognise(ctx: C, space_id: str, file: UploadFile) -> dict[str, Any]:
    """Прочитать метки и найти предметы, похожие на снимок, среди фотографий каталога.

    Изображение не сохраняется, наблюдение не создаётся. agreeing — число совпавших деталей, а не вероятность.
    """
    return recognition.recognise(ctx, space_id, file.file.read(ctx.services.media.max_bytes + 1))


@router.get("/spaces/{space_id}/labels/{subject}/{subject_id}", tags=["Метки"], response_class=Response)
def label_image(ctx: C, space_id: str, subject: Literal["cell", "product", "instance"], subject_id: str) -> Response:
    """QR-метка объекта в PNG для печати."""
    return Response(labels.label_image(ctx, space_id, subject, subject_id), media_type="image/png")


@router.get("/media/{media_id}", tags=["Медиа"])
def get_media(ctx: C, media_id: str) -> FileResponse:
    media = ctx.session.get(MediaAsset, media_id)
    if media is None or ctx.actor.role_in(media.space_id) is None:
        raise NotFound("MEDIA_NOT_FOUND", "Изображение не найдено")
    path = ctx.services.media.path(media.file_name)
    if not path.is_file():
        raise NotFound("MEDIA_FILE_MISSING", "Файл изображения отсутствует в хранилище")
    return FileResponse(path, media_type=media.mime, headers={"Cache-Control": "private, max-age=3600"})


# ---------- перенос ----------


@router.get("/spaces/{space_id}/export", tags=["Перенос данных"])
def export_json(ctx: C, space_id: str) -> dict[str, Any]:
    return transfer.export_space(ctx, space_id)


@router.post("/spaces/import", status_code=201, tags=["Перенос данных"])
def import_json(ctx: C, body: s.SpaceImport) -> dict[str, Any]:
    space, warnings = transfer.import_space(ctx, body.document, body.name)
    return {"space": maps.space_view(ctx, space), "warnings": warnings}


@router.get("/spaces/{space_id}/export.csv", tags=["Перенос данных"])
def export_csv(ctx: C, space_id: str) -> Response:
    return Response(
        transfer.export_csv(ctx, space_id),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="objectmap-catalog.csv"'},
    )


@router.post("/spaces/{space_id}/table", tags=["Перенос данных"])
def read_table(ctx: C, space_id: str, file: UploadFile) -> dict[str, str]:
    """Прочитать XLSX или CSV в текст для импорта. Ничего не записывает."""
    ctx.space(space_id, "operator")
    return {"text": table_text(file.file.read(MAX_FILE + 1))}


@router.get("/backup", tags=["Перенос данных"], response_class=FileResponse)
def download_backup(ctx: C) -> FileResponse:
    """Копия всей базы и изображений одним архивом. Возвращает её команда objectmap restore."""
    ctx.require_admin()
    folder = tempfile.mkdtemp(prefix="objectmap-backup-")
    target = FilePath(folder) / f"objectmap-{ctx.clock():%Y-%m-%d}.zip"
    write_backup(ctx.services.settings, target)
    ctx.audit("backup.download")
    return FileResponse(target, media_type="application/zip", filename=target.name, background=BackgroundTask(shutil.rmtree, folder, True))


@router.post("/spaces/{space_id}/import.csv", tags=["Перенос данных"])
def import_csv(ctx: C, space_id: str, body: s.CsvImport) -> dict[str, Any]:
    return transfer.import_csv(ctx, space_id, body.text, body.dry_run)
