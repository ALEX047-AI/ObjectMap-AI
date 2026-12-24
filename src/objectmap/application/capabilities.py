"""Честный перечень подсистем и порты для ещё не подключённых технологий.

Порт описывает контракт будущего адаптера. Пока адаптера нет, вызов завершается ошибкой
CAPABILITY_UNAVAILABLE: система не возвращает выдуманных детекций и реконструкций.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Protocol

from ..domain.errors import Unavailable


@dataclass(frozen=True)
class Detection:
    label: str
    box: tuple[float, float, float, float]
    raw_score: float
    model: str
    model_sha256: str


class DetectionAdapter(Protocol):
    def detect(self, image_path: str) -> list[Detection]: ...


class ReconstructionAdapter(Protocol):
    def reconstruct(self, media_paths: list[str]) -> dict[str, Any]: ...


CAPABILITIES: list[dict[str, str]] = [
    {"id": "usg", "title": "Единая карта помещения", "status": "available", "note": "Единая версионированная модель этажа"},
    {"id": "map_studio", "title": "Редактор плана", "status": "available", "note": "Редактор, проверка, публикация версий"},
    {
        "id": "object_memory",
        "title": "Память о местах предметов",
        "status": "available",
        "note": "Ручные наблюдения, подтверждение, история",
    },
    {
        "id": "spatial_guide",
        "title": "Путь до полки",
        "status": "available",
        "note": "Маршрут с учётом ширины прохода, между этажами по лестнице и лифту",
    },
    {
        "id": "chrono_space",
        "title": "История и состояние на дату",
        "status": "available",
        "note": "Подтверждённое состояние на дату и сравнение",
    },
    {"id": "automap_plan", "title": "План по чертежу", "status": "available", "note": "Подложка PNG/JPEG и калибровка по двум точкам"},
    {
        "id": "automap_paths",
        "title": "Черновик проходов",
        "status": "partial",
        "note": "Прототип по нарисованной геометрии и габаритам, проверен на синтетических планах. Решение за человеком",
    },
    {
        "id": "object_identity",
        "title": "Отдельные вещи с метками",
        "status": "partial",
        "note": "Метка различает одинаковые вещи. По виду две одинаковые вещи не различаются",
    },
    {
        "id": "picking",
        "title": "Сбор по списку",
        "status": "available",
        "note": "Кратчайший обход нескольких мест: точный расчёт до 11 предметов, дальше приближённый",
    },
    {
        "id": "questions",
        "title": "Вопросы обычными словами",
        "status": "partial",
        "note": "Разбор русских фраз по правилам. Языковой модели нет, незнакомый вопрос станет обычным поиском",
    },
    {
        "id": "phone",
        "title": "Работа с телефона",
        "status": "available",
        "note": "По коду с экрана, в своей сети Wi-Fi. Соединение без шифрования, в общественной сети не включайте",
    },
    {"id": "quick_plan", "title": "Быстрый план", "status": "available", "note": "Черновик по размерам комнаты и числу стеллажей"},
    {"id": "spatial_reasoning", "title": "Соседние места", "status": "partial", "note": "Соседство ячеек и стеллажей по геометрии"},
    {
        "id": "world_sync",
        "title": "Сверка с действительностью",
        "status": "partial",
        "note": "Вручную, через проверку сообщений. Датчиков нет",
    },
    {
        "id": "detection",
        "title": "Поиск всех предметов в кадре",
        "status": "not_implemented",
        "note": "Детектор для любых предметов. Нужны модель, лицензия весов и размеченный набор",
    },
    {
        "id": "automap_scan",
        "title": "План по видео",
        "status": "not_implemented",
        "note": "Нужны записи помещения, калибровка камеры и эталонные размеры",
    },
    {
        "id": "spatial_fusion",
        "title": "Объединение датчиков",
        "status": "not_implemented",
        "note": "Нет второго независимого источника данных",
    },
    {"id": "spatial_agent", "title": "Разговорный помощник", "status": "not_implemented", "note": "Языковая модель не подключена"},
]


def capability_list(label_decoder: str, matcher: str) -> list[dict[str, str]]:
    """Перечень с состоянием чтения меток и узнавания, которое зависит от библиотек на этой машине."""
    labels = {
        "id": "label_scan",
        "title": "Чтение QR и штрихкодов",
        "status": "available" if label_decoder else "not_implemented",
        "note": f"{label_decoder}, на процессоре, без внешних служб. Место подтверждает человек"
        if label_decoder
        else "Библиотека zxing-cpp не установлена. Метку можно ввести вручную",
    }
    look = {
        "id": "vision",
        "title": "Узнавание предмета по фото",
        "status": "partial" if matcher else "not_implemented",
        "note": f"{matcher}: сравнение с фото из карточек. Узнаёт вещи с рисунком и надписями, не узнаёт гладкие одноцветные"
        if matcher
        else "Библиотека OpenCV не установлена",
    }
    at = next(i for i, c in enumerate(CAPABILITIES) if c["id"] == "detection")
    return [*CAPABILITIES[:at], labels, look, *CAPABILITIES[at:]]


class UnavailableDetection:
    def detect(self, image_path: str) -> list[Detection]:
        raise Unavailable("CAPABILITY_UNAVAILABLE", "Модель распознавания не установлена. Зарегистрируйте наблюдение вручную")


class UnavailableReconstruction:
    def reconstruct(self, media_paths: list[str]) -> dict[str, Any]:
        raise Unavailable("CAPABILITY_UNAVAILABLE", "Реконструкция по видео не реализована. Используйте план и калибровку")
