"""Прикладные профили: различаются только терминами и полями карточки, ядро общее."""

from __future__ import annotations

from typing import Any

PROFILES: dict[str, dict[str, Any]] = {
    "warehouse": {
        "title": "Склад",
        "terms": {"rack": "Стеллаж", "section": "Секция", "level": "Уровень", "cell": "Ячейка", "item": "Товар", "sku": "Артикул"},
        "attributes": [
            {"key": "color", "label": "Цвет"},
            {"key": "volume", "label": "Объём / фасовка"},
            {"key": "manufacturer", "label": "Производитель"},
        ],
    },
    "workshop": {
        "title": "Мастерская",
        "terms": {"rack": "Шкаф", "section": "Секция", "level": "Полка", "cell": "Место", "item": "Инструмент", "sku": "Инв. код"},
        "attributes": [
            {"key": "size", "label": "Размер"},
            {"key": "material", "label": "Материал"},
            {"key": "condition", "label": "Состояние"},
        ],
    },
}
