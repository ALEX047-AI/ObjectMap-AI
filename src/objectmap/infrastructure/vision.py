"""Узнавание предмета по фотографии без метки: локальные признаки SIFT и проверка геометрии.

Модель не обучается и веса не загружаются: снимок сравнивается с фотографиями из карточек предметов.
Совпавшие признаки должны лежать на одной плоскости (гомография, RANSAC), поэтому узнаются упаковки,
обложки, этикетки и другие вещи с рисунком. Гладкий одноцветный предмет признаков не даёт, и ответом
будет честное «не узнаю». Библиотека OpenCV (Apache-2.0) работает на процессоре и без сети.
"""

from __future__ import annotations

import io
from collections.abc import Sequence
from importlib import import_module
from typing import Any

from PIL import Image, ImageOps

from ..domain.errors import Unavailable
from ..domain.recognition import Reference, Resemblance, Sighting

REFERENCE_SIDE, REFERENCE_FEATURES = 640, 500
PHOTO_SIDE, PHOTO_FEATURES = 1000, 1500
RATIO = 0.8
SHORTLIST = 12
TOLERANCE_PX = 6.0
MIN_FEATURES = 15
SCALE = 512


class SiftMatcher:
    def __init__(self) -> None:
        self._cv: Any = import_module("cv2")
        self._np: Any = import_module("numpy")
        self.version = f"SIFT + RANSAC, OpenCV {self._cv.__version__}"

    def describe(self, image: bytes) -> Reference:
        return self._features(image, REFERENCE_SIDE, REFERENCE_FEATURES)

    def find(self, image: bytes, references: Sequence[Reference]) -> Sighting:
        """Похожие образцы от лучшего к худшему. Решение, достаточно ли сходства, принимает домен."""
        np = self._np
        photo = self._features(image, PHOTO_SIDE, PHOTO_FEATURES)
        known = [i for i, r in enumerate(references) if len(r.points) >= MIN_FEATURES]
        if len(photo.points) < MIN_FEATURES or not known:
            return Sighting((), len(photo.points), photo.size)
        wanted = photo.descriptors.astype(np.float32) / SCALE
        votes = np.zeros(len(references))
        nearest = np.full(len(photo.points), -1.0)
        voted = np.full(len(photo.points), -1)
        similar = {}
        for i in known:
            similar[i] = self._similarity(wanted, references[i])
            best = similar[i].max(axis=1)
            closer = best > nearest
            nearest[closer], voted[closer] = best[closer], i
        for i in voted[voted >= 0]:
            votes[i] += 1
        shortlist = sorted(known, key=lambda i: (-votes[i], i))[:SHORTLIST]
        found = [r for i in shortlist if (r := self._verify(i, photo, references[i], similar[i]))]
        return Sighting(tuple(sorted(found, key=lambda r: (-r.agreeing, r.index))), len(photo.points), photo.size)

    def _features(self, image: bytes, side: int, limit: int) -> Reference:
        np = self._np
        with Image.open(io.BytesIO(image)) as source:
            upright = ImageOps.exif_transpose(source)
            if "A" in upright.getbands() or "transparency" in upright.info:
                rgba = upright.convert("RGBA")
                upright = Image.alpha_composite(Image.new("RGBA", rgba.size, "white"), rgba)
            grey = upright.convert("L")
        size = grey.size
        scale = min(1.0, side / max(size))
        if scale < 1:
            grey = grey.resize((max(1, round(size[0] * scale)), max(1, round(size[1] * scale))), Image.Resampling.LANCZOS)
        points, descriptors = self._cv.SIFT_create(nfeatures=limit).detectAndCompute(np.asarray(grey), None)
        if descriptors is None:
            return Reference(np.zeros((0, 2), np.float32), np.zeros((0, 128), np.uint8), size)
        # RootSIFT: корень из нормированной гистограммы сравнивает признаки точнее самой гистограммы.
        rooted = np.sqrt(descriptors / np.maximum(descriptors.sum(axis=1, keepdims=True), 1e-9))
        # Байт на число вместо четырёх: тысяча фотографий занимает около 65 МБ памяти.
        return Reference(np.float32([p.pt for p in points]) / scale, np.minimum(np.rint(rooted * SCALE), 255).astype(np.uint8), size)

    def _similarity(self, photo: Any, reference: Reference) -> Any:
        return photo @ (reference.descriptors.astype(self._np.float32) / SCALE).T

    def _verify(self, index: int, photo: Reference, reference: Reference, similar: Any) -> Resemblance | None:
        """Признаки совпали с запасом и складываются в одну плоскую картинку разумной формы."""
        cv, np = self._cv, self._np
        order = np.argpartition(-similar, 1, axis=1)[:, :2]
        rows = np.arange(len(similar))
        pair = np.sort(similar[rows[:, None], order], axis=1)
        distance = np.sqrt(np.maximum(2 - 2 * pair, 0))
        picked = np.nonzero(distance[:, 1] < RATIO * distance[:, 0])[0]
        best = similar.argmax(axis=1)
        if len(picked) < 6:
            return None
        there, here = reference.points[best[picked]], photo.points[picked]
        limit = TOLERANCE_PX * max(photo.size) / PHOTO_SIDE
        cv.setRNGSeed(0)
        matrix, mask = cv.findHomography(there, here, cv.RANSAC, max(limit, 1.0), maxIters=1000, confidence=0.995)
        if matrix is None:
            return None
        width, height = reference.size
        frame = np.float32([[[0, 0]], [[width, 0]], [[width, height]], [[0, height]]])
        corners = cv.perspectiveTransform(frame, matrix)
        area = abs(cv.contourArea(corners)) / (photo.size[0] * photo.size[1])
        if not cv.isContourConvex(corners) or not 0.005 < area < 25:
            return None
        inside = mask.ravel() == 1
        # Несколько признаков в одной точке образца считаются одним свидетельством.
        agreeing = len({(round(float(x) / 4), round(float(y) / 4)) for x, y in there[inside]})
        hull = cv.contourArea(cv.convexHull(there[inside]))
        outline = tuple((round(float(x)), round(float(y))) for x, y in corners[:, 0])
        return Resemblance(index, agreeing, round(hull / (width * height), 3), outline)


class MissingMatcher:
    version = ""

    def describe(self, image: bytes) -> Reference:
        raise Unavailable("CAPABILITY_UNAVAILABLE", "Узнавание по фото не установлено. Найдите предмет по названию")

    def find(self, image: bytes, references: Sequence[Reference]) -> Sighting:
        raise Unavailable("CAPABILITY_UNAVAILABLE", "Узнавание по фото не установлено. Найдите предмет по названию")


def load_matcher() -> SiftMatcher | MissingMatcher:
    """Настоящий сопоставитель, если OpenCV установлен и загружается; иначе честный отказ."""
    try:
        return SiftMatcher()
    except (ImportError, OSError, AttributeError):
        return MissingMatcher()
