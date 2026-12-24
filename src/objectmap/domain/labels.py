"""Метки: собственный формат ObjectMap и контрольные цифры торговых штрихкодов.

Текст метки — недоверенные данные. Он только сравнивается с известными значениями: адреса
не открываются, команды не выполняются.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Protocol

from .errors import Invalid

PREFIX = "OM1"
SUBJECTS = {"C": "cell", "P": "product", "I": "instance"}
_OWN = re.compile(r"OM1:([CPI]):([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})")
RETAIL = frozenset({"EAN-13", "EAN-8", "UPC-A"})


@dataclass(frozen=True)
class DecodedLabel:
    text: str
    format: str
    corners: tuple[tuple[int, int], ...]
    """Четыре угла в пикселях изображения, повёрнутого по EXIF."""

    def as_dict(self) -> dict[str, Any]:
        return {"text": self.text, "format": self.format, "corners": [list(p) for p in self.corners]}


@dataclass(frozen=True)
class Decoding:
    labels: tuple[DecodedLabel, ...]
    unreadable: int
    """Сколько меток найдено, но не прочитано: повреждены или не сошлась контрольная сумма."""
    width: int
    height: int
    decoder: str


class LabelDecoder(Protocol):
    """Порт декодера. Реализация не обращается к сети и не хранит изображение."""

    @property
    def version(self) -> str: ...

    def decode(self, image: bytes) -> Decoding: ...

    def draw(self, text: str) -> bytes: ...


def own_label(subject: str, subject_id: str) -> str:
    """Текст собственной метки: вид объекта и его постоянный идентификатор."""
    letter = next(k for k, v in SUBJECTS.items() if v == subject)
    return f"{PREFIX}:{letter}:{subject_id}"


def parse_own(text: str) -> tuple[str, str] | None:
    found = _OWN.fullmatch(text)
    return (SUBJECTS[found[1]], found[2]) if found else None


def checked_gtin(value: str) -> str:
    """Проверить торговый код и привести к 13 цифрам (EAN-8 остаётся восьмизначным)."""
    code = "".join(value.split())
    if not re.fullmatch(r"\d{8}|\d{12}|\d{13}", code):
        raise Invalid("BARCODE_INVALID", f"Штрихкод «{value[:40]}»: нужно 8, 12 или 13 цифр")
    if not gtin_valid(code):
        raise Invalid("BARCODE_INVALID", f"Штрихкод {code}: не сходится контрольная цифра")
    return code.rjust(13, "0") if len(code) == 12 else code


def gtin_valid(code: str) -> bool:
    digits = [int(c) for c in reversed(code)]
    return (digits[0] + 3 * sum(digits[1::2]) + sum(digits[2::2])) % 10 == 0
