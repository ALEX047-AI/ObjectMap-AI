"""Узнавание по фото: настоящий SIFT на снимках, которые строит сам тест из рисованных карточек."""

import io

import pytest
from conftest import code_of
from PIL import Image, ImageEnhance, ImageFilter
from test_labels import code

from objectmap.application.demo_pictures import picture
from objectmap.domain.labels import own_label
from objectmap.domain.recognition import Resemblance, judge
from objectmap.infrastructure.vision import MissingMatcher

DAY = "2026-01-01"


def shot(*images, angle=17, mime="JPEG"):
    """Снимок полки: предмет под углом, перспектива, мягкий фокус и другой свет."""
    page = Image.effect_noise((900, 700), 18).convert("RGB")
    for i, image in enumerate(images):
        turned = image.convert("RGBA").resize((330, 330)).rotate(angle, expand=True, resample=Image.Resampling.BICUBIC)
        page.paste(turned, (40 + i * 430, 90), turned)
    page = page.transform(page.size, Image.Transform.QUAD, (30, 20, 0, 700, 900, 660, 860, 0), Image.Resampling.BICUBIC)
    page = ImageEnhance.Brightness(page.filter(ImageFilter.GaussianBlur(0.8))).enhance(0.8)
    out = io.BytesIO()
    page.save(out, mime)
    return out.getvalue()


def drawn(sku, name, colour=""):
    return Image.open(io.BytesIO(picture(sku, name, colour)))


def recognise(world, image):
    reply = world.http.post(f"/api/v1/spaces/{world.sid}/recognise", files={"file": ("a.jpg", image)})
    assert reply.status_code == 200, reply.text
    return reply.json()


def upload(world, image):
    return world.http.post(f"/api/v1/spaces/{world.sid}/media", files={"file": ("a.jpg", image)}).json()["id"]


def test_decision_rule():
    def hit(index, agreeing, coverage=0.5):
        return Resemblance(index, agreeing, coverage, ())

    assert judge([]) == ("nothing", [])
    assert judge([hit(0, 8)])[0] == "nothing"
    assert judge([hit(0, 40), hit(1, 10)])[0] == "recognised"
    assert judge([hit(0, 40), hit(1, 30)])[0] == "choose"
    assert judge([hit(0, 40, 0.03)])[0] == "choose"  # совпал только логотип


@pytest.mark.parametrize("angle", [0, 25, 160])
def test_item_is_found_by_its_look(world, angle):
    found = recognise(world, shot(drawn("S-304", "Каска строительная", "оранжевый"), angle=angle))
    assert found["look"]["candidates"][0]["product"]["sku"] == "S-304"
    assert found["look"]["status"] == "recognised"
    assert len(found["look"]["candidates"][0]["outline"]) == 4
    assert found["labels"]["status"] == "nothing"


def test_unknown_item_is_not_guessed(world):
    blank = Image.new("RGB", (480, 480), "#3a7d44")
    look = recognise(world, shot(blank))["look"]
    assert (look["status"], look["candidates"]) == ("nothing", [])


def test_extra_view_of_the_same_item(world):
    side = Image.effect_mandelbrot((480, 480), (-2, -1.2, 0.8, 1.2), 60).convert("RGB")
    assert recognise(world, shot(side))["look"]["candidates"] == []
    product = world.product("S-301")
    out = io.BytesIO()
    side.save(out, "PNG")
    body = {"expected_revision": product["revision"], "photo_ids": [upload(world, out.getvalue())]}
    changed = world.http.patch(f"/api/v1/products/{product['id']}", json=body)
    assert changed.status_code == 200 and changed.json()["photo_ids"] == body["photo_ids"]
    found = recognise(world, shot(side))["look"]
    assert [c["product"]["sku"] for c in found["candidates"]] == ["S-301"]


def test_recognised_photo_becomes_a_fact_only_after_confirmation(world):
    """Предмет по виду и ячейка по QR на одном снимке."""
    cell = world.cells["R2/S1/L1/C4"]
    label = code(own_label("cell", cell), scale=6)
    page = Image.open(io.BytesIO(shot(drawn("P-014", "Краска красная", "красный")))).convert("RGB")
    page.paste(label, (620, 330))
    out = io.BytesIO()
    page.save(out, "JPEG", quality=92)
    found = recognise(world, out.getvalue())
    assert found["look"]["candidates"][0]["product"]["sku"] == "P-014"
    assert found["labels"]["labels"][0]["match"]["cell_id"] == cell

    product = world.product("P-014")
    media = upload(world, out.getvalue())
    seen = world.observe(product_id=product["id"], cell_id=cell, media_id=media, by_look=True)
    assert seen.status_code == 201, seen.text
    observation = seen.json()
    assert observation["source"] == "photo" and observation["decoded"]["method"] == "look"
    assert observation["decoded"]["agreeing"] >= 9 and "SIFT" in observation["algorithm"]
    assert world.product("P-014")["placements"] == product["placements"]
    assert (
        world.confirm(
            observation, "move", from_placement_id=product["placements"][0]["id"], expected_revision=product["revision"]
        ).status_code
        == 200
    )
    assert world.product("P-014")["placements"][0]["address"]["text"] == "R2/S1/L1/C4"


def test_server_checks_the_claim(world):
    media = upload(world, shot(drawn("P-014", "Краска красная", "красный")))
    lie = world.observe(product_id=world.product("S-302")["id"], media_id=media, by_look=True)
    assert lie.status_code == 404 and code_of(lie) == "ITEM_NOT_IN_IMAGE"


def test_without_the_library_everything_else_works(world):
    services = world.http.app.state.services
    services.matcher = MissingMatcher()
    found = recognise(world, shot(drawn("P-014", "Краска красная")))
    assert found["look"]["status"] == "unavailable" and found["labels"]["status"] == "nothing"
    states = {c["id"]: c["status"] for c in world.http.get("/api/v1/capabilities").json()["items"]}
    assert states["vision"] == "not_implemented" and states["label_scan"] == "available"


def test_empty_catalogue_and_broken_file(empty_client):
    sid = empty_client.post("/api/v1/spaces", json={"name": "Пусто"}).json()["id"]
    url = f"/api/v1/spaces/{sid}/recognise"
    good = empty_client.post(url, files={"file": ("a.jpg", shot(drawn("P-014", "Краска")))}).json()
    assert good["look"]["status"] == "no_photos"
    assert empty_client.post(url, files={"file": ("a.jpg", b"text")}).json()["error"]["code"] == "MEDIA_UNSUPPORTED"
