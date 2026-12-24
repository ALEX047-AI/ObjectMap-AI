"""Хранилище изображений: проверка содержимого, безопасные имена, уборка при ошибке."""

from __future__ import annotations

import hashlib
import io
import warnings
from dataclasses import dataclass
from pathlib import Path
from uuid import uuid4

from PIL import Image

from ..domain.errors import Invalid

FORMATS = {"PNG": ("image/png", ".png"), "JPEG": ("image/jpeg", ".jpg")}


@dataclass(frozen=True)
class StoredImage:
    file_name: str
    sha256: str
    mime: str
    size: int
    width: int
    height: int


class MediaStore:
    def __init__(self, root: Path, max_bytes: int, max_pixels: int) -> None:
        self.root = root
        self.max_bytes = max_bytes
        self.max_pixels = max_pixels

    def check(self, data: bytes) -> tuple[str, str, int, int]:
        """MIME, расширение и размеры изображения; непригодный файл отклоняется."""
        if not data:
            raise Invalid("MEDIA_EMPTY", "Файл пуст")
        if len(data) > self.max_bytes:
            raise Invalid("MEDIA_TOO_LARGE", f"Файл больше {self.max_bytes // 1024 // 1024} МБ")
        return self._inspect(data)

    def save(self, data: bytes) -> StoredImage:
        mime, extension, width, height = self.check(data)
        name = f"{uuid4()}{extension}"
        self.root.mkdir(parents=True, exist_ok=True)
        staging = self.root / f"{name}.part"
        try:
            staging.write_bytes(data)
            staging.replace(self.root / name)
        finally:
            staging.unlink(missing_ok=True)
        return StoredImage(name, hashlib.sha256(data).hexdigest(), mime, len(data), width, height)

    def _inspect(self, data: bytes) -> tuple[str, str, int, int]:
        """Тип определяется по содержимому; имя файла и заявленный MIME не учитываются."""
        try:
            with warnings.catch_warnings():
                warnings.simplefilter("ignore", Image.DecompressionBombWarning)
                with Image.open(io.BytesIO(data), formats=tuple(FORMATS)) as image:
                    width, height = image.size
                    if width * height > self.max_pixels:
                        raise Invalid("MEDIA_TOO_LARGE", f"Изображение больше {self.max_pixels // 1_000_000} мегапикселей")
                    mime, extension = FORMATS[str(image.format)]
                    image.load()
        except Invalid:
            raise
        except Exception as exc:  # Pillow сообщает о повреждённых файлах исключениями разных типов
            raise Invalid("MEDIA_UNSUPPORTED", "Поддерживаются только неповреждённые PNG и JPEG") from exc
        return mime, extension, width, height

    def path(self, file_name: str) -> Path:
        path = (self.root / file_name).resolve()
        if path.parent != self.root.resolve():
            raise Invalid("MEDIA_PATH", "Недопустимое имя файла")
        return path

    def discard(self, file_name: str) -> None:
        self.path(file_name).unlink(missing_ok=True)
