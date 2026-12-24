"""Пространства, этажи и версии карты: черновик → проверка → публикация."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import asdict, replace
from typing import Any
from uuid import UUID

from sqlalchemy import func, select, update

from ..domain import calibration
from ..domain import geometry as geo
from ..domain.errors import Conflict, Invalid, NotFound
from ..domain.floors import transitions
from ..domain.passability import checked_profiles, clearance_issues
from ..domain.pathgen import generate
from ..domain.quickplan import Room, capacity, quick_plan
from ..domain.usg import Address, Entity, Frame, Kind, Rel, Relation, SpatialGraph
from ..domain.validation import Issue, publication_issues, structural_issues
from ..infrastructure.db import (
    Floor,
    MapVersion,
    MediaAsset,
    Membership,
    Observation,
    Placement,
    Space,
    UsgEntity,
    UsgEntityState,
    UsgRelationState,
    new_id,
)
from .context import Ctx
from .journal import append_event
from .profiles import PROFILES

MAX_ENTITIES = 20_000


# ---------- пространства ----------


def create_space(ctx: Ctx, name: str, profile: str = "warehouse", description: str = "", **extra: Any) -> Space:
    ctx.require_admin()
    if profile not in PROFILES:
        raise Invalid("UNKNOWN_PROFILE", "Неизвестный профиль", {"allowed": sorted(PROFILES)})
    space = Space(name=name.strip(), profile=profile, description=description, created_at=ctx.clock(), **extra)
    if not space.name:
        raise Invalid("NAME_REQUIRED", "Укажите название")
    ctx.session.add(space)
    ctx.session.flush()
    add_floor(ctx, space.id, "1", "Этаж 1")
    ctx.audit("space.create", space.name, space.id)
    return space


def list_spaces(ctx: Ctx) -> list[dict[str, Any]]:
    query = select(Space).order_by(Space.is_demo.desc(), Space.created_at, Space.id)
    if not ctx.actor.is_admin and not ctx.actor.everywhere_role:
        query = query.where(Space.id.in_(ctx.actor.roles))
    return [space_view(ctx, space) for space in ctx.session.scalars(query)]


def space_view(ctx: Ctx, space: Space) -> dict[str, Any]:
    versions = list(ctx.session.scalars(select(MapVersion).where(MapVersion.space_id == space.id, MapVersion.state != "archived")))
    floors = []
    for floor in ctx.session.scalars(select(Floor).where(Floor.space_id == space.id).order_by(Floor.code)):
        by_state = {v.state: version_view(v) for v in versions if v.floor_id == floor.id}
        floors.append(
            {"id": floor.id, "code": floor.code, "name": floor.name, "active": by_state.get("published"), "draft": by_state.get("draft")}
        )
    return {
        "id": space.id,
        "name": space.name,
        "description": space.description,
        "profile": space.profile,
        "is_demo": space.is_demo,
        "event_seq": space.event_seq,
        "pending_observations": ctx.session.scalar(
            select(func.count()).where(Observation.space_id == space.id, Observation.status == "pending")
        ),
        "role": ctx.actor.role_in(space.id),
        "floors": floors,
    }


def update_space(ctx: Ctx, space_id: str, name: str | None, description: str | None, profile: str | None) -> Space:
    space = ctx.space(space_id, "admin")
    if profile is not None and profile not in PROFILES:
        raise Invalid("UNKNOWN_PROFILE", "Неизвестный профиль")
    if name is not None and not name.strip():
        raise Invalid("NAME_REQUIRED", "Укажите название")
    space.name = name.strip() if name is not None else space.name
    space.description = description if description is not None else space.description
    space.profile = profile or space.profile
    ctx.audit("space.update", space.name, space_id)
    return space


def grant(ctx: Ctx, user_id: str, space_id: str, role: str) -> None:
    ctx.require_admin()
    ctx.space(space_id)
    ctx.session.merge(Membership(user_id=user_id, space_id=space_id, role=role))
    ctx.audit("access.grant", f"{user_id}:{role}", space_id)


def add_floor(ctx: Ctx, space_id: str, code: str, name: str) -> Floor:
    ctx.space(space_id, "admin")
    code = code.strip()
    if not code:
        raise Invalid("CODE_REQUIRED", "Укажите код этажа")
    if ctx.session.scalar(select(Floor.id).where(Floor.space_id == space_id, Floor.code == code)):
        raise Conflict("FLOOR_EXISTS", "Этаж с таким кодом уже есть")
    floor = Floor(space_id=space_id, code=code, name=name)
    ctx.session.add(floor)
    ctx.session.flush()
    return floor


# ---------- чтение версий ----------


def version_view(v: MapVersion) -> dict[str, Any]:
    return {
        "id": v.id,
        "space_id": v.space_id,
        "floor_id": v.floor_id,
        "number": v.number,
        "state": v.state,
        "revision": v.revision,
        "parent_version_id": v.parent_version_id,
        "frame": v.frame,
        "note": v.note,
        "created_by": v.created_by,
        "created_at": v.created_at,
        "published_at": v.published_at,
        "archived_at": v.archived_at,
    }


def get_version(ctx: Ctx, version_id: str, role: str = "viewer") -> MapVersion:
    version = ctx.session.get(MapVersion, version_id)
    if version is None or ctx.actor.role_in(version.space_id) is None:
        raise NotFound("MAP_NOT_FOUND", "Версия карты не найдена")
    ctx.space(version.space_id, role)
    return version


def load_graph(ctx: Ctx, version: MapVersion) -> SpatialGraph:
    def build() -> SpatialGraph:
        rows = ctx.session.execute(
            select(UsgEntityState, UsgEntity.kind)
            .join(UsgEntity, UsgEntity.id == UsgEntityState.entity_id)
            .where(UsgEntityState.map_version_id == version.id)
        )
        entities = [Entity(s.entity_id, Kind(kind), s.code, s.name, s.parent_id, s.geometry, s.props) for s, kind in rows]
        relations = [
            Relation(r.relation_id, Rel(r.type), r.source_id, r.target_id, r.props)
            for r in ctx.session.scalars(select(UsgRelationState).where(UsgRelationState.map_version_id == version.id))
        ]
        return SpatialGraph(Frame.from_dict(version.frame), entities, relations)

    return build() if version.state == "draft" else ctx.services.cached(("graph", version.id), build)


def active_version(ctx: Ctx, floor_id: str) -> MapVersion | None:
    return ctx.session.scalar(select(MapVersion).where(MapVersion.floor_id == floor_id, MapVersion.state == "published"))


def active_graphs(ctx: Ctx, space_id: str) -> list[tuple[MapVersion, SpatialGraph]]:
    versions = ctx.session.scalars(
        select(MapVersion).where(MapVersion.space_id == space_id, MapVersion.state == "published").order_by(MapVersion.floor_id)
    )
    return [(v, load_graph(ctx, v)) for v in versions]


def active_addresses(ctx: Ctx, space_id: str) -> dict[str, Address]:
    result: dict[str, Address] = {}
    for _, graph in active_graphs(ctx, space_id):
        result.update(graph.addresses)
    return result


def locate_cell(ctx: Ctx, space_id: str, cell_id: str) -> tuple[MapVersion, SpatialGraph, Address]:
    """Ячейка действующей карты. Ячейки черновиков и архива для размещений недоступны."""
    for version, graph in active_graphs(ctx, space_id):
        if cell_id in graph.addresses:
            return version, graph, graph.addresses[cell_id]
    raise NotFound("CELL_NOT_FOUND", "Ячейки нет на действующей карте")


def entity_view(e: Entity) -> dict[str, Any]:
    return {
        "id": e.id,
        "kind": str(e.kind),
        "code": e.code,
        "name": e.name,
        "parent_id": e.parent_id,
        "geometry": e.geometry,
        "props": e.props,
    }


def relation_view(r: Relation) -> dict[str, Any]:
    return {**asdict(r), "type": str(r.type)}


def map_document(ctx: Ctx, version: MapVersion) -> dict[str, Any]:
    graph = load_graph(ctx, version)
    return {
        "version": version_view(version),
        "entities": [entity_view(e) for e in graph.entities.values()],
        "relations": [relation_view(r) for r in graph.relations.values()],
        "addresses": {cell_id: a.as_dict() for cell_id, a in graph.addresses.items()},
    }


def list_versions(ctx: Ctx, space_id: str) -> list[dict[str, Any]]:
    ctx.space(space_id)
    query = select(MapVersion).where(MapVersion.space_id == space_id).order_by(MapVersion.floor_id, MapVersion.number.desc())
    return [version_view(v) for v in ctx.session.scalars(query)]


# ---------- черновик ----------


def create_draft(ctx: Ctx, space_id: str, floor_id: str, source_version_id: str | None = None, empty: bool = False) -> MapVersion:
    ctx.space(space_id, "admin")
    floor = ctx.session.get(Floor, floor_id)
    if floor is None or floor.space_id != space_id:
        raise NotFound("FLOOR_NOT_FOUND", "Этаж не найден")
    existing = ctx.session.scalar(select(MapVersion).where(MapVersion.floor_id == floor_id, MapVersion.state == "draft"))
    if existing:
        raise Conflict("DRAFT_EXISTS", "У этажа уже есть черновик", {"map_version_id": existing.id})
    active = active_version(ctx, floor_id)
    source = active
    if source_version_id:
        source = get_version(ctx, source_version_id)
        if source.floor_id != floor_id:
            raise Invalid("WRONG_FLOOR", "Версия относится к другому этажу")
    graph = SpatialGraph(Frame(), [], []) if empty or source is None else load_graph(ctx, source)
    number = (ctx.session.scalar(select(func.max(MapVersion.number)).where(MapVersion.floor_id == floor_id)) or 0) + 1
    draft = MapVersion(
        space_id=space_id,
        floor_id=floor_id,
        number=number,
        state="draft",
        parent_version_id=active.id if active else None,
        frame=graph.frame.as_dict(),
        created_by=ctx.actor.name,
        created_at=ctx.clock(),
    )
    ctx.session.add(draft)
    ctx.session.flush()
    _write_diff(ctx, draft, SpatialGraph(graph.frame, [], []), graph)
    ctx.audit("map.draft", f"v{number}", space_id)
    return draft


def _claim_revision(ctx: Ctx, version: MapVersion, expected_revision: int) -> None:
    """Атомарная проверка ревизии: из двух одновременных сохранений пройдёт одно."""
    if version.state != "draft":
        raise Conflict("MAP_NOT_EDITABLE", "Опубликованные версии неизменяемы. Создайте черновик")
    claimed = ctx.session.execute(
        update(MapVersion)
        .where(MapVersion.id == version.id, MapVersion.revision == expected_revision, MapVersion.state == "draft")
        .values(revision=MapVersion.revision + 1)
        .execution_options(synchronize_session=False)
    )
    if claimed.rowcount != 1:  # type: ignore[attr-defined]
        current = ctx.session.scalar(select(MapVersion.revision).where(MapVersion.id == version.id))
        raise Conflict("REVISION_CONFLICT", "Черновик изменён в другом окне", {"expected": expected_revision, "current": current})
    ctx.session.refresh(version)


def _checked_id(value: Any) -> str:
    try:
        return str(UUID(str(value)))
    except ValueError as exc:
        raise Invalid("INVALID_ID", "Идентификатор сущности должен быть UUID") from exc


def edited_graph(graph: SpatialGraph, ops: Iterable[dict[str, Any]]) -> SpatialGraph:
    """Применить операции к графу в памяти. Удаление сущности уносит вложенные сущности и их связи."""
    entities, relations = dict(graph.entities), dict(graph.relations)
    for op in ops:
        kind = op["op"]
        if kind == "upsert_entity":
            data = op["entity"]
            entity = Entity(
                _checked_id(data["id"]),
                Kind(data["kind"]),
                data["code"].strip(),
                data.get("name", "").strip(),
                _checked_id(data["parent_id"]) if data.get("parent_id") else None,
                data.get("geometry"),
                data.get("props") or {},
            )
            previous = entities.get(entity.id)
            if previous is not None and previous.kind != entity.kind:
                raise Invalid("KIND_IMMUTABLE", "Тип существующей сущности изменить нельзя")
            entities[entity.id] = entity
        elif kind == "delete_entity":
            doomed = {_checked_id(op["id"])}
            size = 0
            while size != len(doomed):
                size = len(doomed)
                doomed |= {e.id for e in entities.values() if e.parent_id in doomed}
            for entity_id in doomed:
                entities.pop(entity_id, None)
            relations = {k: r for k, r in relations.items() if r.source_id not in doomed and r.target_id not in doomed}
        elif kind == "upsert_relation":
            data = op["relation"]
            relation = Relation(
                _checked_id(data["id"]),
                Rel(data["type"]),
                _checked_id(data["source_id"]),
                _checked_id(data["target_id"]),
                data.get("props") or {},
            )
            relations[relation.id] = relation
        else:
            relations.pop(_checked_id(op["id"]), None)
    if len(entities) > MAX_ENTITIES or len(relations) > MAX_ENTITIES:
        raise Invalid("MAP_TOO_LARGE", f"На карте может быть не более {MAX_ENTITIES} сущностей")
    return SpatialGraph(graph.frame, entities.values(), relations.values())


def _require_structure(graph: SpatialGraph) -> None:
    issues = structural_issues(graph)
    if issues:
        raise Invalid("INVALID_MAP", issues[0].message, {"issues": [i.as_dict() for i in issues[:50]]})


def save_draft(ctx: Ctx, version_id: str, expected_revision: int, ops: list[dict[str, Any]]) -> MapVersion:
    version = get_version(ctx, version_id, "admin")
    _claim_revision(ctx, version, expected_revision)
    before = load_graph(ctx, version)
    after = edited_graph(before, ops)
    _require_structure(after)
    _write_diff(ctx, version, before, after)
    ctx.audit("map.save", f"v{version.number} r{version.revision}", version.space_id)
    return version


def _write_diff(ctx: Ctx, version: MapVersion, before: SpatialGraph, after: SpatialGraph) -> None:
    session = ctx.session
    gone_relations = before.relations.keys() - after.relations.keys()
    for relation_id in gone_relations:
        session.delete(session.get_one(UsgRelationState, (version.id, relation_id)))
    for entity_id in before.entities.keys() - after.entities.keys():
        session.delete(session.get_one(UsgEntityState, (version.id, entity_id)))
    fresh = [e for e in after.entities.values() if before.entities.get(e.id) != e]
    ids = [e.id for e in fresh]
    known: dict[str, UsgEntity] = {}
    for start in range(0, len(ids), 500):
        known.update({r.id: r for r in session.scalars(select(UsgEntity).where(UsgEntity.id.in_(ids[start : start + 500])))})
    for entity in fresh:
        registered = known.get(entity.id)
        if registered is None:
            session.add(
                UsgEntity(id=entity.id, space_id=version.space_id, floor_id=version.floor_id, kind=str(entity.kind), created_at=ctx.clock())
            )
        elif registered.floor_id != version.floor_id or registered.kind != entity.kind:
            raise Conflict("ID_CONFLICT", "Идентификатор уже занят другой сущностью", {"id": entity.id})
    session.flush()
    for entity in fresh:
        session.merge(
            UsgEntityState(
                map_version_id=version.id,
                entity_id=entity.id,
                parent_id=entity.parent_id,
                code=entity.code,
                name=entity.name,
                geometry=entity.geometry,
                props=entity.props,
            )
        )
    for relation in after.relations.values():
        if before.relations.get(relation.id) != relation:
            session.merge(
                UsgRelationState(
                    map_version_id=version.id,
                    relation_id=relation.id,
                    type=str(relation.type),
                    source_id=relation.source_id,
                    target_id=relation.target_id,
                    props=relation.props,
                )
            )
    session.flush()


def discard_draft(ctx: Ctx, version_id: str) -> None:
    version = get_version(ctx, version_id, "admin")
    if version.state != "draft":
        raise Conflict("MAP_NOT_EDITABLE", "Удалить можно только черновик")
    ctx.audit("map.discard", f"v{version.number}", version.space_id)
    for table in (UsgRelationState, UsgEntityState):
        ctx.session.execute(table.__table__.delete().where(table.map_version_id == version_id))  # type: ignore[attr-defined]
    ctx.session.delete(version)


def diagnose(ctx: Ctx, version: MapVersion, ops: list[dict[str, Any]] | None = None) -> list[Issue]:
    """Полная диагностика версии; ops позволяют проверить несохранённые правки, ничего не записывая."""
    graph = load_graph(ctx, version)
    if ops:
        graph = edited_graph(graph, ops)
    issues = structural_issues(graph)
    if not issues:
        issues = publication_issues(graph) + clearance_issues(graph)
        issues += _lonely_transitions(ctx, version, graph)
    return issues + _occupied_cells_missing(ctx, version, graph)


def _lonely_transitions(ctx: Ctx, version: MapVersion, graph: SpatialGraph) -> list[Issue]:
    """Переход работает, когда он есть на двух этажах. Пока второго нет, это предупреждение, а не ошибка."""
    others = {key for v, g in active_graphs(ctx, version.space_id) if v.floor_id != version.floor_id for key in transitions(g)}
    return [
        Issue(
            "TRANSITION_NOT_LINKED",
            "warning",
            f"Перехода «{node.props['transition']['code']}» нет на действующих картах других этажей: пройти по нему пока нельзя",
            (node.id,),
        )
        for key, node in transitions(graph).items()
        if key not in others
    ]


def propose_paths(ctx: Ctx, version_id: str, ops: list[dict[str, Any]], profile: str) -> dict[str, Any]:
    """Предложить проходы для черновика. Ничего не сохраняет: операции применяет редактор после просмотра."""
    version = get_version(ctx, version_id, "admin")
    if version.state != "draft":
        raise Conflict("MAP_NOT_EDITABLE", "Проходы предлагаются только для черновика")
    graph = edited_graph(load_graph(ctx, version), ops)
    if structural_issues(graph):
        raise Invalid("MAP_NOT_VALID", "Сначала исправьте ошибки карты")
    proposal = generate(graph, profile, new_id)
    edges = [r for r in proposal.relations if r.type == Rel.CONNECTED_TO]
    after = edited_graph(graph, [{"op": "upsert_entity", "entity": entity_view(e)} for e in proposal.nodes])
    return {
        "ops": [{"op": "upsert_entity", "entity": entity_view(e)} for e in proposal.nodes]
        + [{"op": "upsert_relation", "relation": relation_view(r)} for r in proposal.relations],
        "warnings": [i.as_dict() for i in proposal.warnings],
        "stats": {
            "nodes": sum(e.kind == Kind.ROUTE_NODE for e in proposal.nodes),
            "access_points": sum(e.kind == Kind.ACCESS_POINT for e in proposal.nodes),
            "passages": len(edges),
            "length_m": round(sum(geo.polyline_length(after.edge_polyline(r)) for r in edges), 2),
            "reached": proposal.reached,
            "targets": proposal.targets,
        },
    }


def preview_quick_plan(room: Room) -> dict[str, Any]:
    rows, columns = capacity(room)
    graph = quick_plan(room, new_id) if room.racks <= rows * columns else None
    return {
        "capacity": rows * columns,
        "entities": [entity_view(e) for e in graph.entities.values()] if graph else [],
        "relations": [relation_view(r) for r in graph.relations.values()] if graph else [],
    }


def apply_quick_plan(ctx: Ctx, version_id: str, expected_revision: int, room: Room) -> MapVersion:
    version = get_version(ctx, version_id, "admin")
    _claim_revision(ctx, version, expected_revision)
    before = load_graph(ctx, version)
    if before.entities:
        raise Conflict("DRAFT_NOT_EMPTY", "Типовой план создаётся только в пустом черновике")
    after = quick_plan(room, new_id)
    _require_structure(after)
    version.frame = {**after.frame.as_dict(), "plan": before.frame.plan}
    _write_diff(ctx, version, before, after)
    ctx.audit("map.quick_plan", f"v{version.number}: {room.width:g}×{room.depth:g} м, {room.racks}", version.space_id)
    return version


def _occupied_cells_missing(ctx: Ctx, version: MapVersion, graph: SpatialGraph) -> list[Issue]:
    rows = ctx.session.execute(
        select(Placement.cell_id, func.count())
        .join(UsgEntity, UsgEntity.id == Placement.cell_id)
        .where(UsgEntity.floor_id == version.floor_id, Placement.valid_to.is_(None))
        .group_by(Placement.cell_id)
    )
    missing = [(cell_id, count) for cell_id, count in rows if cell_id not in graph.addresses]
    if not missing:
        return []
    names = active_addresses(ctx, version.space_id)
    listed = ", ".join(sorted(str(names.get(cell_id, cell_id)) for cell_id, _ in missing)[:5])
    return [
        Issue(
            "CELL_HAS_PLACEMENTS",
            "error",
            f"Удалены ячейки, где подтверждены предметы ({len(missing)}): {listed}. Сначала переместите предметы",
            tuple(cell_id for cell_id, _ in missing),
        )
    ]


def publish(ctx: Ctx, version_id: str, expected_revision: int, note: str = "") -> MapVersion:
    version = get_version(ctx, version_id, "admin")
    _claim_revision(ctx, version, expected_revision)
    active = active_version(ctx, version.floor_id)
    if (active.id if active else None) != version.parent_version_id:
        raise Conflict("MAP_BASE_CHANGED", "Действующая карта сменилась после создания черновика")
    issues = diagnose(ctx, version)
    blocking = [i for i in issues if i.severity != "warning"]
    if blocking:
        raise Invalid("MAP_NOT_VALID", f"Публикация невозможна, ошибок: {len(blocking)}", {"issues": [i.as_dict() for i in issues]})
    now = ctx.clock()
    if active:
        active.state, active.archived_at = "archived", now
        ctx.session.flush()
    version.state, version.published_at, version.note = "published", now, note
    ctx.session.flush()
    append_event(ctx, version.space_id, "map_published", reason=note or f"Версия карты {version.number}")
    ctx.audit("map.publish", f"v{version.number}", version.space_id)
    return version


# ---------- план и калибровка ----------


def attach_plan(ctx: Ctx, version_id: str, expected_revision: int, media_id: str) -> MapVersion:
    version = get_version(ctx, version_id, "admin")
    _claim_revision(ctx, version, expected_revision)
    media = ctx.session.get(MediaAsset, media_id)
    if media is None or media.space_id != version.space_id:
        raise NotFound("MEDIA_NOT_FOUND", "Изображение не найдено")
    graph = load_graph(ctx, version)
    frame = calibration.attach_plan(graph.frame, {"id": media.id, "width": media.width, "height": media.height}, not graph.entities)
    version.frame = frame.as_dict()
    return version


def calibrate(
    ctx: Ctx, version_id: str, expected_revision: int, p1: tuple[float, float], p2: tuple[float, float], length_m: float
) -> MapVersion:
    version = get_version(ctx, version_id, "admin")
    _claim_revision(ctx, version, expected_revision)
    before = load_graph(ctx, version)
    after = calibration.calibrate(before, p1, p2, length_m)
    _write_diff(ctx, version, before, after)
    version.frame = after.frame.as_dict()
    ctx.audit("map.calibrate", f"{length_m:g} м", version.space_id)
    return version


def set_scale_verified(ctx: Ctx, version_id: str, expected_revision: int, verified: bool) -> MapVersion:
    """Оператор подтверждает масштаб контрольным измерением на местности."""
    version = get_version(ctx, version_id, "admin")
    _claim_revision(ctx, version, expected_revision)
    frame = Frame.from_dict(version.frame)
    if verified and not frame.metric:
        raise Invalid("SCALE_UNKNOWN", "Сначала откалибруйте план")
    version.frame = replace(frame, scale_verified=verified).as_dict()
    return version


def set_passability(ctx: Ctx, version_id: str, expected_revision: int, profiles: dict[str, dict[str, Any]]) -> MapVersion:
    """Габариты профилей движения — свойство площадки, поэтому хранятся в версии карты и публикуются вместе с ней."""
    version = get_version(ctx, version_id, "admin")
    checked = checked_profiles(profiles)
    _claim_revision(ctx, version, expected_revision)
    version.frame = {**version.frame, "passability": checked}
    ctx.audit("map.passability", ", ".join(checked) or "сняты", version.space_id)
    return version


def install_graph(ctx: Ctx, space_id: str, floor_id: str, graph: SpatialGraph, note: str) -> MapVersion:
    """Записать готовый граф черновиком и опубликовать (импорт, миграция, демонстрационный набор)."""
    draft = create_draft(ctx, space_id, floor_id, empty=True)
    draft.frame = graph.frame.as_dict()
    _require_structure(graph)
    _write_diff(ctx, draft, SpatialGraph(graph.frame, [], []), graph)
    return publish(ctx, draft.id, draft.revision, note)
