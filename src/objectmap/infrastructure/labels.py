"""Адаптер декодера меток zxing-cpp (Apache-2.0). Работает на процессоре, в том же процессе и без сети."""

from __future__ import annotations

import io
import logging
from importlib import import_module, metadata
from math import atan2, cos, degrees, radians, sin
from typing import Any

from PIL import Image, ImageOps

from ..domain.errors import Unavailable
from ..domain.labels import DecodedLabel, Decoding, LabelDecoder

# UPC-E не читается намеренно: в наклонном EAN-13 декодер находил ложный UPC-E.
FORMATS = ("QRCode", "EAN13", "EAN8", "UPCA", "Code128")
MAX_TEXT = 500
# Четверть кода можно восстановить: метка на складе пачкается и царапается.
EC_LEVEL = "Q"
EXTRA_ANGLES = (30, -30)
SURE_SKEW = 8.0


def _restore(point: tuple[int, int], turned: tuple[int, int], original: tuple[int, int], angle: float) -> tuple[int, int]:
    """Точка повёрнутого изображения в координатах исходного."""
    a = radians(angle)
    x, y = point[0] - turned[0] / 2, point[1] - turned[1] / 2
    return round(x * cos(a) - y * sin(a) + original[0] / 2), round(x * sin(a) + y * cos(a) + original[1] / 2)


class ZxingDecoder:
    def __init__(self, library: Any = None, version: str = "") -> None:
        self._z: Any = library or import_module("zxingcpp")
        self.version = version or f"zxing-cpp {metadata.version('zxing-cpp')}"
        self._formats = [getattr(self._z.BarcodeFormat, name) for name in FORMATS]

    def decode(self, image: bytes) -> Decoding:
        """Прочитать все метки. Содержимое файла уже проверено хранилищем изображений."""
        with Image.open(io.BytesIO(image)) as source:
            upright: Image.Image = ImageOps.exif_transpose(source)
            if "A" in upright.getbands() or "transparency" in upright.info:
                # Прозрачный фон иначе стал бы чёрным и слился бы с меткой.
                rgba = upright.convert("RGBA")
                upright = Image.alpha_composite(Image.new("RGBA", rgba.size, "white"), rgba)
            grey = upright.convert("L")
        labels, unreadable = self._read(grey, 0)
        if not labels:
            # Штрихкод читается при наклоне примерно до 15°: остальное закрывают два повёрнутых прохода.
            for angle in EXTRA_ANGLES:
                labels, missed = self._read(grey, angle)
                unreadable = max(unreadable, missed)
                if labels:
                    break
        return Decoding(tuple(labels), unreadable, grey.width, grey.height, self.version)

    def _read(self, image: Image.Image, angle: float) -> tuple[list[DecodedLabel], int]:
        """Один проход по изображению, повёрнутому на angle градусов; углы меток возвращаются в исходных координатах."""
        turned = image.rotate(angle, Image.Resampling.BICUBIC, expand=True, fillcolor=128) if angle else image
        found = self._z.read_barcodes(turned, formats=self._formats, return_errors=True, text_mode=self._z.TextMode.Plain)
        labels: dict[tuple[str, tuple[tuple[int, int], ...]], DecodedLabel] = {}
        unreadable = 0
        for b in found:
            p = b.position
            corners = [(q.x, q.y) for q in (p.top_left, p.top_right, p.bottom_right, p.bottom_left)]
            skew = degrees(atan2(corners[1][1] - corners[0][1], corners[1][0] - corners[0][0]))
            off_axis = (skew + 45) % 90 - 45
            linear = str(b.format) != "QR Code"
            if not b.valid or not b.text or (linear and abs(off_axis) > SURE_SKEW and not self._agrees(image, angle + off_axis, b.text)):
                unreadable += 1
                continue
            back = tuple(_restore(c, turned.size, image.size, angle) for c in corners)
            labels[b.text, back] = DecodedLabel(b.text[:MAX_TEXT], str(b.format), back)
        return list(labels.values()), unreadable

    def _agrees(self, image: Image.Image, angle: float, text: str) -> bool:
        """Перепроверить наклонный штрихкод на выровненном изображении.

        На наклоне строка развёртки может пройти через соседние штрихи, а контрольная цифра
        пропускает каждую десятую такую ошибку.
        """
        level = image.rotate(angle, Image.Resampling.BICUBIC, expand=True, fillcolor=128)
        return any(
            b.valid and b.text == text for b in self._z.read_barcodes(level, formats=self._formats, text_mode=self._z.TextMode.Plain)
        )

    def draw(self, text: str) -> bytes:
        code = self._z.create_barcode(text, self._z.BarcodeFormat.QRCode, ec_level=EC_LEVEL)
        pixels: Any = memoryview(self._z.write_barcode_to_image(code, scale=10))
        height, width = pixels.shape
        buffer = io.BytesIO()
        Image.frombytes("L", (width, height), bytes(pixels)).save(buffer, "PNG")
        return buffer.getvalue()


class MissingDecoder:
    version = ""

    def decode(self, image: bytes) -> Decoding:
        raise Unavailable("CAPABILITY_UNAVAILABLE", "Чтение меток не установлено. Введите код метки вручную")

    def draw(self, text: str) -> bytes:
        raise Unavailable("CAPABILITY_UNAVAILABLE", "Печать меток недоступна: не установлена библиотека zxing-cpp")


def load_decoder() -> LabelDecoder:
    """Настоящий декодер, если библиотека установлена и загружается на этой машине; иначе честный отказ."""
    try:
        return ZxingDecoder()
    except (ImportError, OSError, AttributeError, metadata.PackageNotFoundError) as exc:
        logging.getLogger(__name__).warning("Чтение меток недоступно: %s: %s", type(exc).__name__, exc)
        return MissingDecoder()
