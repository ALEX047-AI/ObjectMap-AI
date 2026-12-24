"""Рисованные картинки демонстрационных предметов.

Это не фотографии и ими не притворяются: силуэт предмета, его артикул и узор. Узор у каждого артикула свой,
поэтому узнавание по фото можно попробовать сразу, наведя камеру на экран или распечатку.
"""

from __future__ import annotations

import io
import random
from collections.abc import Callable
from functools import lru_cache
from math import cos, radians, sin

from PIL import Image, ImageDraw, ImageFont

Draw = ImageDraw.ImageDraw
SIDE = 480
INK, STEEL, LIGHT = "#1d1f24", "#8d96a3", "#ffffff"
COLOURS = {
    "красный": "#d13a2f",
    "белый": "#f4f4f1",
    "синий": "#2f62c9",
    "чёрный": "#2a2c31",
    "оранжевый": "#ef7d22",
    "прозрачный": "#cfe6ee",
}
GROUNDS = ("#ffe9a8", "#d7e8ff", "#d9f0dd", "#ffdccf", "#e6defa", "#d5eeee", "#f3e3cc", "#e2e6ec")


def _can(d: Draw, c: str) -> None:
    d.arc((165, 60, 315, 190), 180, 360, fill=INK, width=7)
    d.rounded_rectangle((145, 120, 335, 330), 14, fill=c, outline=INK, width=7)
    d.ellipse((145, 100, 335, 145), fill=STEEL, outline=INK, width=7)
    d.rectangle((170, 195, 310, 270), fill=LIGHT, outline=INK, width=5)


def _bottle(d: Draw, c: str) -> None:
    d.rectangle((215, 70, 265, 125), fill=STEEL, outline=INK, width=7)
    d.rounded_rectangle((165, 120, 315, 330), 34, fill=c, outline=INK, width=7)
    d.rectangle((165, 200, 315, 270), fill=LIGHT, outline=INK, width=5)


def _brush(d: Draw, c: str) -> None:
    d.rounded_rectangle((215, 60, 265, 190), 22, fill=c, outline=INK, width=7)
    d.rectangle((180, 185, 300, 235), fill=STEEL, outline=INK, width=7)
    d.polygon([(185, 235), (295, 235), (285, 330), (195, 330)], fill="#e8d5a3", outline=INK, width=7)


def _roller(d: Draw, c: str) -> None:
    d.rounded_rectangle((130, 75, 330, 150), 18, fill=c, outline=INK, width=7)
    d.line([(330, 112), (365, 112), (365, 195), (240, 195), (240, 230)], fill=INK, width=9)
    d.rounded_rectangle((218, 228, 262, 335), 16, fill=STEEL, outline=INK, width=7)


def _ring(d: Draw, c: str) -> None:
    d.ellipse((130, 85, 350, 305), fill=c, outline=INK, width=7)
    d.ellipse((190, 145, 290, 245), fill=LIGHT, outline=INK, width=7)


def _coil(d: Draw, c: str) -> None:
    for step in range(4):
        d.ellipse((125 + step * 20, 80 + step * 20, 355 - step * 20, 310 - step * 20), outline=INK if step % 2 else c, width=17)
    d.line([(330, 270), (380, 325)], fill=INK, width=14)


def _screw(d: Draw, c: str) -> None:
    d.polygon([(175, 80), (305, 80), (262, 125), (218, 125)], fill=c, outline=INK, width=7)
    d.polygon([(218, 125), (262, 125), (256, 290), (240, 335), (224, 290)], fill=STEEL, outline=INK, width=7)
    for y in range(150, 290, 28):
        d.line([(205, y + 14), (275, y)], fill=INK, width=8)


def _nut(d: Draw, c: str) -> None:
    points = [(240 + 115 * cos(radians(a)), 200 + 115 * sin(radians(a))) for a in range(0, 360, 60)]
    d.polygon(points, fill=c, outline=INK, width=7)
    d.ellipse((190, 150, 290, 250), fill=LIGHT, outline=INK, width=7)


def _plate(d: Draw, c: str) -> None:
    d.rounded_rectangle((130, 90, 350, 310), 26, fill=c, outline=INK, width=7)
    d.ellipse((175, 135, 305, 265), fill=LIGHT, outline=INK, width=7)
    d.ellipse((205, 188, 225, 208), fill=INK)
    d.ellipse((255, 188, 275, 208), fill=INK)


def _bulb(d: Draw, c: str) -> None:
    d.ellipse((155, 65, 325, 235), fill="#fff3b8", outline=INK, width=7)
    d.rectangle((200, 225, 280, 300), fill=STEEL, outline=INK, width=7)
    d.line([(200, 250), (280, 250)], fill=INK, width=6)
    d.line([(200, 275), (280, 275)], fill=INK, width=6)
    d.line([(210, 170), (240, 135), (270, 170)], fill=INK, width=6)


def _glove(d: Draw, c: str) -> None:
    for x, top in ((165, 105), (200, 75), (235, 72), (270, 95)):
        d.rounded_rectangle((x, top, x + 36, 230), 17, fill=c, outline=INK, width=6)
    d.rounded_rectangle((162, 185, 308, 325), 22, fill=c, outline=INK, width=7)
    d.rounded_rectangle((296, 165, 338, 265), 19, fill=c, outline=INK, width=6)


def _goggles(d: Draw, c: str) -> None:
    d.line([(90, 175), (390, 175)], fill=INK, width=14)
    d.rounded_rectangle((115, 135, 232, 255), 38, fill="#cfe6ee", outline=INK, width=9)
    d.rounded_rectangle((248, 135, 365, 255), 38, fill="#cfe6ee", outline=INK, width=9)


def _mask(d: Draw, c: str) -> None:
    d.arc((85, 100, 395, 260), 150, 390, fill=INK, width=7)
    d.polygon([(140, 150), (240, 105), (340, 150), (320, 270), (240, 315), (160, 270)], fill=LIGHT, outline=INK, width=7)
    d.ellipse((255, 190, 310, 245), fill=c, outline=INK, width=6)


def _helmet(d: Draw, c: str) -> None:
    d.pieslice((120, 85, 360, 345), 180, 360, fill=c, outline=INK, width=7)
    d.rounded_rectangle((95, 210, 385, 245), 15, fill=c, outline=INK, width=7)
    d.rectangle((222, 80, 258, 212), fill=LIGHT, outline=INK, width=6)


def _tube(d: Draw, c: str) -> None:
    d.polygon([(225, 65), (255, 65), (268, 130), (212, 130)], fill=STEEL, outline=INK, width=7)
    d.rounded_rectangle((180, 128, 300, 335), 12, fill=c, outline=INK, width=7)
    d.rectangle((180, 185, 300, 265), fill=LIGHT, outline=INK, width=5)


def _drill(d: Draw, c: str) -> None:
    d.rectangle((80, 130, 150, 146), fill=STEEL, outline=INK, width=5)
    d.polygon([(145, 110), (185, 95), (185, 180), (145, 165)], fill=STEEL, outline=INK, width=7)
    d.rounded_rectangle((180, 85, 365, 190), 24, fill=c, outline=INK, width=7)
    d.polygon([(275, 188), (345, 188), (365, 285), (295, 285)], fill=INK)
    d.rounded_rectangle((265, 280, 390, 335), 12, fill=c, outline=INK, width=7)


def _wrench(d: Draw, c: str) -> None:
    d.line([(165, 300), (315, 120)], fill=INK, width=46)
    d.line([(165, 300), (315, 120)], fill=STEEL, width=32)
    for x, y, a in ((330, 102, 250), (150, 318, 70)):
        d.pieslice((x - 55, y - 55, x + 55, y + 55), a + 100, a + 380, fill=STEEL, outline=INK, width=7)


def _caliper(d: Draw, c: str) -> None:
    d.rectangle((90, 120, 395, 165), fill=STEEL, outline=INK, width=7)
    d.polygon([(90, 160), (135, 160), (135, 250), (110, 285)], fill=STEEL, outline=INK, width=7)
    d.polygon([(190, 105), (285, 105), (285, 200), (235, 200), (212, 285), (190, 250)], fill=c, outline=INK, width=7)
    for x in range(150, 385, 18):
        d.line([(x, 122), (x, 138)], fill=INK, width=4)


def _station(d: Draw, c: str) -> None:
    d.rounded_rectangle((100, 150, 275, 320), 16, fill=c, outline=INK, width=7)
    d.rectangle((125, 175, 250, 225), fill=LIGHT, outline=INK, width=5)
    d.ellipse((165, 245, 210, 290), fill=STEEL, outline=INK, width=6)
    d.line([(275, 290), (330, 310), (355, 220)], fill=INK, width=8)
    d.line([(350, 235), (385, 95)], fill=STEEL, width=16)


def _bearing(d: Draw, c: str) -> None:
    d.ellipse((125, 80, 355, 310), fill=STEEL, outline=INK, width=7)
    d.ellipse((190, 145, 290, 245), fill=LIGHT, outline=INK, width=7)
    for a in range(0, 360, 45):
        x, y = 240 + 82 * cos(radians(a)), 195 + 82 * sin(radians(a))
        d.ellipse((x - 17, y - 17, x + 17, y + 17), fill=c, outline=INK, width=5)


def _belt(d: Draw, c: str) -> None:
    d.rounded_rectangle((95, 125, 385, 270), 72, outline=INK, width=32)
    d.rounded_rectangle((105, 135, 375, 260), 62, outline=c, width=8)


def _filter(d: Draw, c: str) -> None:
    d.rounded_rectangle((155, 85, 325, 325), 18, fill=c, outline=INK, width=7)
    for x in range(178, 315, 22):
        d.line([(x, 125), (x, 285)], fill=INK, width=6)


# Первое подошедшее слово названия выбирает силуэт.
SHAPES: tuple[tuple[str, Callable[[Draw, str], None], str], ...] = (
    ("краска", _can, "#c9ccd2"), ("грунтовка", _can, "#7fb069"), ("лак", _can, "#c58b45"), ("растворитель", _bottle, "#8ecae6"),
    ("кисть", _brush, "#d9893b"), ("валик", _roller, "#f2c14e"), ("лента", _ring, "#e8d08a"), ("изолента", _ring, "#2f62c9"),
    ("саморез", _screw, "#5a6270"), ("дюбель", _screw, "#e07a3f"), ("анкер", _screw, "#9aa3ae"), ("болт", _screw, "#b4bcc6"),
    ("гайка", _nut, "#b4bcc6"), ("шайба", _ring, "#b4bcc6"), ("кабель", _coil, "#3a7d44"), ("розетка", _plate, "#f4f4f1"),
    ("выключатель", _plate, "#e9edf2"), ("автомат", _station, "#e9edf2"), ("лампа", _bulb, "#fff3b8"), ("перчатки", _glove, "#6aa84f"),
    ("очки", _goggles, "#cfe6ee"), ("респиратор", _mask, "#e07a3f"), ("каска", _helmet, "#ef7d22"), ("клей", _tube, "#d9893b"),
    ("герметик", _tube, "#cfe6ee"), ("пена", _tube, "#f2c14e"), ("смазка", _tube, "#6aa84f"), ("дрель", _drill, "#1f8a8a"),
    ("ключ", _wrench, "#8d96a3"), ("штангенциркуль", _caliper, "#d9893b"), ("свёрл", _screw, "#f2c14e"), ("напильник", _brush, "#d9893b"),
    ("паяльная", _station, "#2f62c9"), ("подшипник", _bearing, "#f2c14e"), ("ремень", _belt, "#e07a3f"), ("фильтр", _filter, "#f2c14e"),
)  # fmt: skip


@lru_cache(maxsize=128)
def picture(sku: str, name: str, colour: str = "") -> bytes:
    """PNG 480×480 с силуэтом, артикулом и узором этого артикула."""
    seed = random.Random(sku)
    image = Image.new("RGB", (SIDE, SIDE), seed.choice(GROUNDS))
    draw = ImageDraw.Draw(image)
    words = name.casefold()
    shape, usual = next(((s, c) for word, s, c in SHAPES if word in words), (_can, "#c9ccd2"))
    shape(draw, COLOURS.get(colour, usual))
    draw.rectangle((0, 372, SIDE, SIDE), fill=INK)
    draw.text((22, 384), sku, font=ImageFont.load_default(72), fill=LIGHT)
    for row in range(4):
        for column in range(9):
            if seed.random() < 0.5:
                x, y = 262 + column * 22, 386 + row * 22
                kind, ink = seed.randrange(3), seed.choice(("#ffd21f", LIGHT, STEEL))
                box = (x, y, x + 16, y + 16)
                if kind == 0:
                    draw.rectangle(box, fill=ink)
                elif kind == 1:
                    draw.ellipse(box, fill=ink)
                else:
                    draw.polygon([(x, y + 16), (x + 8, y), (x + 16, y + 16)], fill=ink)
    buffer = io.BytesIO()
    image.save(buffer, "PNG")
    return buffer.getvalue()
