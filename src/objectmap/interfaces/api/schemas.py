"""Входные контракты /api/v1. Неизвестные поля отклоняются, числа обязаны быть конечными."""

from __future__ import annotations

import json
from typing import Annotated, Any, Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, StringConstraints, field_validator, model_validator

Id = Annotated[str, StringConstraints(min_length=36, max_length=36, pattern=r"^[0-9a-fA-F-]{36}$")]
Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
Code = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=60)]
Reason = Annotated[str, StringConstraints(strip_whitespace=True, max_length=300)]
Position = Literal["left", "center", "right"]


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class PhoneEnable(Input):
    address: str | None = Field(None, max_length=40)


class PhoneInvite(Input):
    role: Literal["viewer", "operator", "admin"] = "operator"


class PhoneClaim(Input):
    code: str = Field(min_length=4, max_length=40)
    device: str = Field("", max_length=200)


class SpaceCreate(Input):
    name: Name
    profile: str = "warehouse"
    description: str = Field("", max_length=2000)


class SpacePatch(Input):
    name: Name | None = None
    profile: str | None = None
    description: str | None = Field(None, max_length=2000)


class FloorCreate(Input):
    code: Code
    name: str = Field("", max_length=200)


class DraftCreate(Input):
    floor_id: Id
    source_version_id: Id | None = None
    empty: bool = False


def _limit_json(value: dict[str, Any] | None) -> dict[str, Any] | None:
    if value is not None and len(json.dumps(value)) > 40_000:
        raise ValueError("Слишком большой объект")
    return value


class EntityInput(Input):
    id: Id
    kind: Literal["zone", "rack", "section", "level", "cell", "wall", "obstacle", "route_node", "access_point"]
    code: Code
    name: str = Field("", max_length=200)
    parent_id: Id | None = None
    geometry: dict[str, Any] | None = None
    props: dict[str, Any] = {}
    _size = field_validator("geometry", "props")(_limit_json)


class RelationInput(Input):
    id: Id
    type: Literal["CONNECTED_TO", "ACCESS_VIA"]
    source_id: Id
    target_id: Id
    props: dict[str, Any] = {}
    _size = field_validator("props")(_limit_json)


class UpsertEntity(Input):
    op: Literal["upsert_entity"]
    entity: EntityInput


class UpsertRelation(Input):
    op: Literal["upsert_relation"]
    relation: RelationInput


class Delete(Input):
    op: Literal["delete_entity", "delete_relation"]
    id: Id


Op = Annotated[UpsertEntity | UpsertRelation | Delete, Field(discriminator="op")]


class MapPatch(Input):
    expected_revision: int
    ops: list[Op] = Field(max_length=20_000)


class MapCheck(Input):
    ops: list[Op] = Field([], max_length=20_000)


class PathProposal(MapCheck):
    access_profile: Annotated[str, StringConstraints(pattern=r"^[a-z_]{1,40}$")] = "walking"


class MapPublish(Input):
    expected_revision: int
    note: str = Field("", max_length=500)


class PlanAttach(Input):
    expected_revision: int
    media_id: Id


class Calibrate(Input):
    expected_revision: int
    p1: tuple[float, float]
    p2: tuple[float, float]
    length_m: float


class ScaleCheck(Input):
    expected_revision: int
    verified: bool


class ClearanceProfile(Input):
    title: str = Field("", max_length=60)
    radius_m: float = Field(gt=0, le=5, description="Полуширина человека или тележки, измеренная на площадке")
    margin_m: float = Field(0, ge=0, le=5, description="Запас сверх полуширины")
    basis: Literal["measured", "assumed"] = "assumed"


class Passability(Input):
    expected_revision: int
    profiles: dict[Annotated[str, StringConstraints(pattern=r"^[a-z_]{1,40}$")], ClearanceProfile] = Field(max_length=10)


class RackTemplate(Input):
    code: Code
    name: str = Field("", max_length=200)
    parent_id: Id | None = None
    x: float
    y: float
    width: float = Field(gt=0, le=1000)
    depth: float = Field(gt=0, le=1000)
    height: float | None = Field(None, gt=0, le=1000)
    rotation: float = 0
    sections: int = Field(1, ge=1, le=20)
    levels: int = Field(1, ge=1, le=20)
    cells: int = Field(1, ge=1, le=30)


class AddressQuery(Input):
    x: float
    y: float
    z: float | None = None
    uncertainty_m: float = Field(0, ge=0, le=100)


Barcodes = Annotated[list[Annotated[str, StringConstraints(max_length=40)]], Field(max_length=20)]


Photos = Annotated[list[Id], Field(max_length=8, description="Дополнительные виды предмета для узнавания по фото")]


class ProductCreate(Input):
    sku: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=300)]
    category: str = Field("", max_length=120)
    description: str = Field("", max_length=5000)
    attributes: dict[Annotated[str, StringConstraints(max_length=60)], Annotated[str, StringConstraints(max_length=500)]] = Field(
        {}, max_length=50
    )
    image_id: Id | None = None
    photo_ids: Photos = []
    barcodes: Barcodes = []


class ProductPatch(Input):
    expected_revision: int
    sku: str | None = Field(None, min_length=1, max_length=80)
    name: str | None = Field(None, min_length=1, max_length=300)
    category: str | None = Field(None, max_length=120)
    description: str | None = Field(None, max_length=5000)
    attributes: dict[Annotated[str, StringConstraints(max_length=60)], Annotated[str, StringConstraints(max_length=500)]] | None = Field(
        None, max_length=50
    )
    image_id: Id | None = None
    photo_ids: Photos | None = None
    barcodes: Barcodes | None = None


class InstanceCreate(Input):
    external_id: str | None = Field(None, max_length=120)
    label: str = Field("", max_length=200)


class PlacementCreate(Input):
    product_id: Id
    expected_revision: int
    cell_id: Id
    quantity: int = 1
    instance_id: Id | None = None
    position: Position | None = None
    reason: Reason = ""


class PlacementPatch(Input):
    expected_revision: int
    cell_id: Id | None = None
    quantity: int | None = None
    position: Position | None = None
    reason: Reason = ""


class PlacementRemove(Input):
    expected_revision: int
    reason: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=300)]


class RoutePlan(Input):
    map_version_id: Id
    start_node_id: Id | None = None
    start_point: tuple[float, float] | None = None
    target_placement_id: Id | None = None
    product_id: Id | None = None
    cell_id: Id | None = None
    access_profile: Annotated[str, StringConstraints(pattern=r"^[a-z_]{1,40}$")] = "walking"


class PickingPlan(Input):
    map_version_id: Id
    product_ids: Annotated[list[Id], Field(min_length=1, max_length=30)]
    start_node_id: Id | None = None
    start_point: tuple[float, float] | None = None
    finish_node_id: Id | None = None
    access_profile: Annotated[str, StringConstraints(pattern=r"^[a-z_]{1,40}$")] = "walking"


class RoomSketch(Input):
    """Комната и стеллажи в метрах."""

    width: float = Field(gt=0, le=200)
    depth: float = Field(gt=0, le=200)
    racks: int = Field(ge=1, le=60)
    levels: int = Field(4, ge=1, le=12)
    cells: int = Field(4, ge=1, le=20)
    rack_width: float = Field(2.0, ge=0.3, le=20)
    rack_depth: float = Field(0.6, ge=0.2, le=5)
    rack_height: float = Field(2.0, ge=0.3, le=20)


class QuickPlan(RoomSketch):
    expected_revision: int


class ObservedPoint(Input):
    floor_id: Id
    x: float
    y: float
    z: float | None = None
    uncertainty_m: float = Field(0, ge=0, le=100)


class ObservationCreate(Input):
    space_id: Id
    product_id: Id | None = None
    external_id: str | None = Field(None, max_length=120)
    kind: Literal["seen", "not_seen"] = "seen"
    cell_id: Id | None = None
    point: ObservedPoint | None = None
    observed_at: AwareDatetime | None = None
    source: Literal["manual", "photo", "barcode"] = "manual"
    note: str = Field("", max_length=2000)
    media_id: Id | None = None
    label_text: str | None = Field(
        None, min_length=1, max_length=500, description="Текст метки, прочитанной на media_id. Сервер читает снимок заново"
    )

    by_look: bool = Field(False, description="Предмет узнан по внешнему виду на media_id. Сервер сравнивает снимок с фото карточки заново")

    @model_validator(mode="after")
    def _photo_has_media(self) -> ObservationCreate:
        if self.label_text and self.media_id is None:
            raise ValueError("Для метки нужна фотография, на которой она видна")
        if self.by_look and (self.media_id is None or self.product_id is None):
            raise ValueError("Для узнавания по фото нужны фотография и выбранный предмет")
        if self.source == "photo" and self.media_id is None:
            raise ValueError("Для источника «photo» нужно изображение")
        if self.cell_id and self.point:
            raise ValueError("Укажите либо ячейку, либо координаты")
        return self


class ObservationConfirm(Input):
    action: Literal["verify", "move", "add", "remove"]
    expected_revision: int
    idempotency_key: Annotated[str, StringConstraints(min_length=8, max_length=100)]
    cell_id: Id | None = None
    from_placement_id: Id | None = None
    instance_id: Id | None = None
    quantity: int | None = None
    position: Position | None = None
    reason: Reason = ""


class ObservationReject(Input):
    reason: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=300)]


class BlockCreate(Input):
    relation_id: Id
    reason: Reason = ""


class CsvImport(Input):
    text: str = Field(max_length=5_000_000)
    dry_run: bool = True


class SpaceImport(Input):
    document: dict[str, Any]
    name: Name | None = None
