"""Тот же декодер zxing-cpp, собранный для браузера (zxing-wasm, MIT). Повторяет вызовы Python-библиотеки, которые нужны адаптеру меток."""

from __future__ import annotations

from collections.abc import Callable, Sequence
from enum import Enum
from typing import Any, NamedTuple

from PIL import Image


class Format(Enum):
    QRCode = "QR Code"
    EAN13 = "EAN-13"
    EAN8 = "EAN-8"
    UPCA = "UPC-A"
    Code128 = "Code 128"

    def __str__(self) -> str:
        return self.value


class Mode(Enum):
    Plain = 0


class Point(NamedTuple):
    x: int
    y: int


class Position(NamedTuple):
    top_left: Point
    top_right: Point
    bottom_right: Point
    bottom_left: Point


class Barcode(NamedTuple):
    text: str
    format: Format
    valid: bool
    position: Position


# Пиксели, ширина, высота, форматы, возвращать ли нечитаемые -> список [текст, формат, верно ли, восемь чисел углов].
Read = Callable[[bytes, int, int, str, bool], Sequence[Sequence[Any]]]
# Текст, уровень коррекции, размер клетки -> (сторона, пиксели).
Write = Callable[[str, str, int], tuple[int, bytes]]


class WebZxing:
    BarcodeFormat = Format
    TextMode = Mode

    def __init__(self, read: Read, write: Write) -> None:
        self._read = read
        self._write = write

    def read_barcodes(
        self, image: Image.Image, formats: Sequence[Format], return_errors: bool = False, text_mode: Mode = Mode.Plain
    ) -> list[Barcode]:
        found = self._read(image.tobytes(), image.width, image.height, ",".join(f.name for f in formats), return_errors)
        result = []
        for text, name, valid, corners in found:
            points = [Point(int(corners[i]), int(corners[i + 1])) for i in range(0, 8, 2)]
            result.append(Barcode(text, Format[name], valid, Position(*points)))
        return result

    def create_barcode(self, text: str, form: Format, ec_level: str) -> tuple[str, str]:
        return text, ec_level

    def write_barcode_to_image(self, code: tuple[str, str], scale: int) -> memoryview:
        side, pixels = self._write(*code, scale)
        return memoryview(pixels).cast("B", (side, side))
