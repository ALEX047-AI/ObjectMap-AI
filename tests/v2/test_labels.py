"""D05 и D06: чтение меток и подтверждение прочитанного человеком. Все изображения строит сам тест."""

import io
import json
from importlib import import_module

import pytest
from conftest import code_of
from PIL import Image, ImageDraw, ImageFilter
from sqlalchemy import text

from objectmap.domain.errors import Invalid
from objectmap.domain.labels import checked_gtin, own_label, parse_own
from objectmap.infrastructure.labels import MissingDecoder

zxing = import_module("zxingcpp")
EAN = "4006381333931"
DAY = "2026-01-01"


def code(value, kind="QRCode", scale=5):
    pixels = memoryview(zxing.write_barcode_to_image(zxing.create_barcode(value, getattr(zxing.BarcodeFormat, kind)), scale=scale))
    height, width = pixels.shape
    return Image.frombytes("L", (width, height), bytes(pixels))


def sheet(*images, size=(900, 700), angle=0, mime="PNG", edit=None):
    page = Image.new("RGB", size, "#c8c2b8")
    x = 40
    for image in images:
        page.paste(image, (x, 60))
        x += image.width + 60
    if angle:
        page = page.rotate(angle, expand=True, fillcolor="#c8c2b8")
    if edit:
        page = edit(page)
    out = io.BytesIO()
    page.save(out, mime)
    return out.getvalue()


def scan(world, image, name="снимок.png"):
    return world.http.post(f"/api/v1/spaces/{world.sid}/scan", files={"file": (name, image)})


def upload(world, image):
    return world.http.post(f"/api/v1/spaces/{world.sid}/media", files={"file": ("a.png", image)}).json()["id"]


def set_codes(world, sku, *codes):
    p = world.product(sku)
    return world.http.patch(f"/api/v1/products/{p['id']}", json={"expected_revision": p["revision"], "barcodes": list(codes)})


# ---------- разбор текста ----------


def test_gtin_and_own_labels():
    assert checked_gtin("4006 3813 3393 1") == EAN
    assert checked_gtin("036000291452") == "0036000291452"
    for bad in ("4006381333932", "123", "abcdefgh", ""):
        with pytest.raises(Invalid):
            checked_gtin(bad)
    uid = "01234567-89ab-cdef-0123-456789abcdef"
    assert parse_own(own_label("cell", uid)) == ("cell", uid)
    for text_ in (f"OM1:X:{uid}", f"om1:C:{uid}", f"OM1:C:{uid} ", "https://example.org/", "OM1:C:1"):
        assert parse_own(text_) is None


# ---------- чтение ----------


def test_own_qr_from_the_label_endpoint(world):
    paint, cell = world.product("P-014"), world.cells["R1/S1/L1/C1"]
    drawn = world.http.get(f"/api/v1/spaces/{world.sid}/labels/product/{paint['id']}")
    assert drawn.headers["content-type"] == "image/png"
    result = scan(world, drawn.content).json()
    assert result["status"] == "matched" and result["decoder"].startswith("zxing-cpp ")
    assert result["labels"][0]["match"]["product"]["sku"] == "P-014" and len(result["labels"][0]["corners"]) == 4
    cell_label = world.http.get(f"/api/v1/spaces/{world.sid}/labels/cell/{cell}").content
    only = scan(world, cell_label).json()
    assert only["status"] == "only_cell" and only["labels"][0]["match"]["address"] == "R1/S1/L1/C1"
    assert world.http.get(f"/api/v1/spaces/{world.sid}/labels/cell/{paint['id']}").status_code == 404


@pytest.mark.parametrize("angle", [0, 90, 180, 270, 30])
@pytest.mark.parametrize("mime", ["PNG", "JPEG"])
def test_ean_in_any_rotation(world, angle, mime):
    assert set_codes(world, "P-014", EAN).status_code == 200
    result = scan(world, sheet(code(EAN, "EAN13", 4), size=(620, 500), angle=angle, mime=mime)).json()
    assert [(i["text"], i["format"], i["match"]["product"]["sku"]) for i in result["labels"]] == [(EAN, "EAN-13", "P-014")]


def test_corners_of_a_tilted_code_point_at_the_code(world):
    set_codes(world, "P-014", EAN)
    bar = code(EAN, "EAN13", 4)
    corners = scan(world, sheet(bar, size=(620, 500), angle=30)).json()["labels"][0]["corners"]
    page = Image.new("L", (620, 500))
    page.paste(255, (40, 60, 40 + bar.width, 60 + bar.height))
    page = page.rotate(30, expand=True)
    centre = (sum(c[0] for c in corners) // 4, sum(c[1] for c in corners) // 4)
    assert page.getpixel(centre) == 255


def test_unknown_code_is_not_guessed_and_link_is_only_text(world):
    link = "https://example.org/?delete=all"
    result = scan(world, sheet(code(link))).json()
    assert result["status"] == "unknown"
    assert result["labels"][0]["text"] == link and result["labels"][0]["match"] == {"kind": "unknown", "key": None}


def test_damaged_and_empty_images(world):
    def smear(page):
        draw = ImageDraw.Draw(page)
        for y in range(60, 320, 22):
            draw.rectangle((30, y, 420, y + 13), fill="#777777")
        return page.filter(ImageFilter.GaussianBlur(3))

    damaged = scan(world, sheet(code("P-014", scale=8), edit=smear)).json()
    assert damaged["labels"] == [] and damaged["status"] == "nothing"
    assert scan(world, sheet()).json()["status"] == "nothing"
    assert world.product("P-014")["placements"]  # неудачное чтение не значит, что предмет исчез


def test_several_labels_need_a_human(world):
    first, second = world.product("P-014"), world.product("P-015")
    page = sheet(code(own_label("product", first["id"]), scale=4), code(own_label("product", second["id"]), scale=4))
    result = scan(world, page).json()
    assert result["status"] == "choose" and {i["match"]["product"]["sku"] for i in result["labels"]} == {"P-014", "P-015"}


def test_same_text_for_two_products_is_a_conflict(world):
    """Метка экземпляра одного предмета совпала с артикулом другого: система не выбирает сама."""
    other = world.product("P-015")
    world.http.post(f"/api/v1/products/{other['id']}/instances", json={"external_id": "P-014"}).raise_for_status()
    match = scan(world, sheet(code("P-014"))).json()
    assert match["status"] == "choose" and match["labels"][0]["match"]["kind"] == "conflict"
    assert {c["product"]["sku"] for c in match["labels"][0]["match"]["candidates"]} == {"P-014", "P-015"}


def test_type_code_and_instance_label_are_different_things(world):
    paint = world.product("P-014")
    made = world.http.post(f"/api/v1/products/{paint['id']}/instances", json={"external_id": "ИНВ-7"}).json()
    set_codes(world, "P-014", EAN)
    by_type = scan(world, sheet(code(EAN, "EAN13", 4))).json()["labels"][0]["match"]
    by_tag = scan(world, sheet(code("ИНВ-7"))).json()["labels"][0]["match"]
    assert by_type["kind"] == "product" and "instance" not in by_type
    assert by_tag["kind"] == "instance" and by_tag["instance"]["id"] == made["id"]


@pytest.mark.parametrize("data", [b"", b"GIF89a....", b"%PDF-1.4 text", b"\x89PNG\r\n\x1a\nbroken"])
def test_wrong_files_are_explained(world, data):
    answer = scan(world, data, "снимок.jpg")
    assert answer.status_code == 422 and code_of(answer) in ("MEDIA_EMPTY", "MEDIA_UNSUPPORTED")


def test_barcode_belongs_to_one_product(world):
    assert set_codes(world, "P-014", EAN).json()["barcodes"] == [EAN]
    assert code_of(set_codes(world, "P-015", EAN)) == "BARCODE_EXISTS"
    assert code_of(set_codes(world, "P-015", "4006381333930")) == "BARCODE_INVALID"
    found = world.http.get("/api/v1/search", params={"space_id": world.sid, "q": EAN}).json()["items"]
    assert [p["sku"] for p in found] == ["P-014"]
    renamed = world.product("P-014")
    kept = world.http.patch(f"/api/v1/products/{renamed['id']}", json={"expected_revision": renamed["revision"], "name": "Краска"}).json()
    assert kept["barcodes"] == [EAN]
    assert set_codes(world, "P-014").json()["barcodes"] == []


# ---------- от метки к памяти ----------


def test_scanned_label_becomes_a_fact_only_after_confirmation(world):
    paint, target = world.product("P-014"), "R1/S1/L1/C1"
    label = own_label("product", paint["id"])
    page = sheet(code(label, scale=4), code(own_label("cell", world.cells[target]), scale=4))
    old_route = world.route(product_id=paint["id"]).json()["target_address"]["text"]
    seen = world.observe(media_id=upload(world, page), label_text=label, cell_id=world.cells[target])
    assert seen.status_code == 201, seen.text
    seen = seen.json()
    assert seen["source"] == "label" and seen["algorithm"].startswith("zxing-cpp") and seen["raw_score"] is None
    assert seen["decoded"]["place"] == "cell_label" and seen["decoded"]["cells"] == [target]
    assert seen["decoded"]["text"] == label and seen["map_version_id"] == world.map_id
    assert world.product("P-014")["placements"] == paint["placements"]
    assert world.route(product_id=paint["id"]).json()["target_address"]["text"] == old_route
    done = world.confirm(seen, "move", "label-confirm-1")
    assert done.status_code == 200
    assert world.confirm(seen, "move", "label-confirm-1").json() == {**done.json(), "replayed": True}
    assert [p["address"]["text"] for p in world.product("P-014")["placements"]] == [target]
    assert world.route(product_id=paint["id"]).json()["target_address"]["text"] == target
    events = world.http.get("/api/v1/changes", params={"space_id": world.sid, "product_id": paint["id"]}).json()["items"]
    assert sum(e["kind"] == "moved" for e in events) == 1 and world.integrity()["ok"]


def test_server_rereads_the_photo(world):
    paint, other = world.product("P-014"), world.product("P-015")
    media = upload(world, sheet(code("P-014")))
    assert code_of(world.observe(media_id=media, label_text="P-015")) == "LABEL_NOT_IN_IMAGE"
    assert code_of(world.observe(media_id=media, label_text="P-014", product_id=other["id"])) == "IDENTITY_CONFLICT"
    assert world.observe(label_text="P-014", product_id=paint["id"]).status_code == 422
    # Незнакомую метку человек связывает с предметом сам, и она остаётся свидетельством.
    strange = upload(world, sheet(code("чужая метка")))
    assert code_of(world.observe(media_id=strange, label_text="чужая метка")) == "OBSERVATION_SUBJECT_REQUIRED"
    kept = world.observe(media_id=strange, label_text="чужая метка", product_id=paint["id"]).json()
    assert kept["decoded"]["match"] == "unknown" and kept["decoded"]["place"] == "unknown"


def test_place_label_may_be_overruled_by_a_human(world):
    paint = world.product("P-014")
    page = sheet(code("P-014"), code(own_label("cell", world.cells["R1/S1/L1/C1"]), scale=4))
    seen = world.observe(media_id=upload(world, page), label_text="P-014", cell_id=world.cells["R3/S1/L1/C1"]).json()
    assert seen["address"]["text"] == "R3/S1/L1/C1" and seen["decoded"]["place"] == "manual_against_label"
    assert seen["product"]["id"] == paint["id"]


def test_instance_label_identifies_one_thing(world):
    paint = world.product("P-014")
    made = world.http.post(f"/api/v1/products/{paint['id']}/instances", json={"label": "Банка без метки"}).json()
    label = own_label("instance", made["id"])
    seen = world.observe(media_id=upload(world, sheet(code(label, scale=4))), label_text=label).json()
    assert seen["instance"]["id"] == made["id"] and seen["external_id"] is None


def test_labels_survive_export_and_import(world):
    set_codes(world, "P-014", EAN)
    page = sheet(code(EAN, "EAN13", 4), code(own_label("cell", world.cells["R1/S1/L1/C1"]), scale=4))
    assert world.observe(media_id=upload(world, page), label_text=EAN, cell_id=world.cells["R1/S1/L1/C1"]).status_code == 201
    document = world.http.get(f"/api/v1/spaces/{world.sid}/export").json()
    made = world.http.post("/api/v1/spaces/import", json={"document": document, "name": "Копия"}).json()["space"]["id"]
    found = world.http.get("/api/v1/search", params={"space_id": made, "q": "P-014"}).json()["items"][0]
    assert found["barcodes"] == [EAN]
    seen = world.http.get("/api/v1/observations", params={"space_id": made}).json()["items"]
    assert seen[0]["decoded"]["text"] == EAN and seen[0]["decoded"]["cells"] == ["R1/S1/L1/C1"]
    del document["barcodes"]  # файл версии 2.0.0.dev1
    for o in document["observations"]:
        o.pop("decoded")
    older = json.loads(json.dumps(document))
    assert world.http.post("/api/v1/spaces/import", json={"document": older, "name": "Из dev1"}).status_code == 201


# ---------- без декодера ----------


def test_without_decoder_everything_else_works(world):
    listed = {c["id"]: c["status"] for c in world.http.get("/api/v1/capabilities").json()["items"]}
    assert listed["label_scan"] == "available" and listed["detection"] == "not_implemented"
    media = upload(world, sheet(code("P-014")))
    world.http.app.state.services.labels = MissingDecoder()
    listed = {c["id"]: c["status"] for c in world.http.get("/api/v1/capabilities").json()["items"]}
    assert listed["label_scan"] == "not_implemented"
    refused = scan(world, sheet(code("P-014")))
    assert refused.status_code == 503 and code_of(refused) == "CAPABILITY_UNAVAILABLE"
    assert code_of(world.observe(media_id=media, label_text="P-014")) == "CAPABILITY_UNAVAILABLE"
    assert world.observe(media_id=media, product_id=world.product("P-014")["id"], source="photo").status_code == 201


def test_upgrade_from_dev1_schema_keeps_data(tmp_path):
    """База 2.0.0.dev1 обновляется на месте: прежние наблюдения остаются, новые поля пусты."""
    from alembic import command
    from alembic.config import Config

    import objectmap
    from objectmap.infrastructure.db import Database

    db = Database(f"sqlite:///{tmp_path / 'dev1.db'}")
    config = Config()
    config.set_main_option("script_location", str(next(iter(objectmap.__path__)) + "/migrations"))
    with db.engine.begin() as connection:
        config.attributes["connection"] = connection
        command.upgrade(config, "0001_usg")
        rows = {
            "space": {"id": "s", "name": "С", "description": "", "profile": "warehouse", "is_demo": 0, "event_seq": 0, "created_at": DAY},
            "product_type": {"id": "p", "space_id": "s", "sku": "A", "sku_norm": "a", "name": "А", "category": "", "description": ""}
            | {"attributes": "{}", "search_text": "a", "revision": 1, "created_at": DAY},
            "observation": {"id": "o", "space_id": "s", "product_id": "p", "kind": "seen", "source": "manual", "note": "x"}
            | {"actor": "a", "status": "pending", "observed_at": DAY, "recorded_at": DAY},
        }
        for table, row in rows.items():
            connection.execute(text(f"INSERT INTO {table} ({','.join(row)}) VALUES ({','.join(':' + k for k in row)})"), row)
    db.migrate()
    with db.engine.connect() as connection:
        assert connection.execute(text("SELECT note, decoded FROM observation")).one() == ("x", None)
    assert db.ping() == "0003_photos"
    db.close()
