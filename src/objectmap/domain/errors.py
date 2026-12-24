"""Доменные ошибки с устойчивыми кодами. HTTP-статус выбирает слой interfaces."""

from __future__ import annotations

from typing import Any


class DomainError(Exception):
    """Ожидаемая ошибка сценария: код стабилен, сообщение предназначено человеку."""

    def __init__(self, code: str, message: str, details: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.details = details or {}


class NotFound(DomainError):
    """Сущность отсутствует или недоступна в области видимости."""


class Conflict(DomainError):
    """Состояние изменилось либо не допускает операцию."""


class Invalid(DomainError):
    """Входные данные нарушают правила предметной области."""


class Forbidden(DomainError):
    """Недостаточно прав."""


class Unavailable(DomainError):
    """Подсистема или внешняя зависимость недоступна."""
