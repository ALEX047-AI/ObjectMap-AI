"""Когда сходство фотографии с образцом считается узнаванием, а когда нужен человек."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Protocol

# Пороги выбраны на обложках DVD, проверены на книгах и CD, которых при выборе не было: docs/ALGORITHMS.md.
SURE_AGREEING = 20
SURE_COVERAGE = 0.1
POSSIBLE_AGREEING = 9
LEAD = 1.5


@dataclass(frozen=True)
class Reference:
    """Признаки одной фотографии. Массивы принадлежат адаптеру, домен их не читает."""

    points: Any
    descriptors: Any
    size: tuple[int, int]


@dataclass(frozen=True)
class Resemblance:
    index: int
    agreeing: int
    """Сколько разных деталей образца нашлось на снимке в согласованном положении."""
    coverage: float
    """Доля площади образца, по которой разбросаны совпавшие детали: общий логотип занимает мало места."""
    outline: tuple[tuple[int, int], ...]


@dataclass(frozen=True)
class Sighting:
    found: tuple[Resemblance, ...]
    features: int
    size: tuple[int, int]


class PhotoMatcher(Protocol):
    @property
    def version(self) -> str: ...

    def describe(self, image: bytes) -> Reference: ...

    def find(self, image: bytes, references: Sequence[Reference]) -> Sighting: ...


def judge(found: Sequence[Resemblance]) -> tuple[str, list[Resemblance]]:
    """recognised — один явный ответ; choose — выбирает человек; nothing — сходства недостаточно."""
    likely = [r for r in found if r.agreeing >= POSSIBLE_AGREEING]
    if not likely:
        return "nothing", []
    best = likely[0].agreeing
    second = likely[1].agreeing if len(likely) > 1 else 0
    # Общий логотип серии совпадает точно, но занимает угол: уверенность требует совпадения по площади.
    sure = best >= SURE_AGREEING and likely[0].coverage >= SURE_COVERAGE and best >= LEAD * second
    return ("recognised" if sure else "choose"), likely[:5]
