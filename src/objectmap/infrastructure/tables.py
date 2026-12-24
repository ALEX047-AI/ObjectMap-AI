"""Таблица из файла: CSV в UTF-8 или в кодировке русского Excel, первый лист книги XLSX.

Книга XLSX это архив с XML. Читаются только значения ячеек: формулы не вычисляются, ссылки и макросы не трогаются.
"""

from __future__ import annotations

import csv
import io
import re
import zipfile
from xml.etree.ElementTree import Element, ParseError, fromstring

from ..domain.errors import Invalid

MAX_FILE = 5_000_000
MAX_XML = 50_000_000
MAX_ROWS, MAX_COLUMNS = 50_000, 60
_MAIN = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
_REL = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"


def table_text(data: bytes) -> str:
    """Содержимое файла в виде CSV."""
    if len(data) > MAX_FILE:
        raise Invalid("TABLE_TOO_LARGE", "Таблица больше 5 МБ. Разделите её на части")
    if data.startswith(b"PK"):
        return _workbook(data)
    if data.startswith(b"\xd0\xcf\x11\xe0"):
        raise Invalid("TABLE_OLD_EXCEL", "Это старый формат XLS. Откройте файл в Excel и сохраните как XLSX")
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        # Русский Excel сохраняет CSV в кодировке Windows-1251.
        return data.decode("cp1251", "replace")


def _workbook(data: bytes) -> str:
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as book:
            shared = [_text(item) for item in _xml(book, "xl/sharedStrings.xml")] if "xl/sharedStrings.xml" in book.namelist() else []
            rows = _rows(_xml(book, _first_sheet(book)), shared)
    except (zipfile.BadZipFile, ParseError, KeyError, IndexError, ValueError, StopIteration, NotImplementedError, RuntimeError) as exc:
        raise Invalid("TABLE_UNREADABLE", "Не удалось прочитать таблицу. Сохраните её в Excel как XLSX или CSV") from exc
    buffer = io.StringIO()
    csv.writer(buffer, delimiter=";", lineterminator="\n").writerows(rows)
    return buffer.getvalue()


def _xml(book: zipfile.ZipFile, name: str) -> Element:
    if book.getinfo(name).file_size > MAX_XML:
        raise ValueError(name)
    raw = book.read(name)
    if b"<!DOCTYPE" in raw or b"<!ENTITY" in raw:
        raise ValueError("В книге Excel таких объявлений не бывает")
    return fromstring(raw)


def _first_sheet(book: zipfile.ZipFile) -> str:
    sheet = next(_xml(book, "xl/workbook.xml").iter(f"{_MAIN}sheet"))
    wanted = sheet.attrib[f"{_REL}id"]
    link = next(r for r in _xml(book, "xl/_rels/workbook.xml.rels") if r.attrib["Id"] == wanted)
    target = link.attrib["Target"]
    return target.lstrip("/") if target.startswith("/") else f"xl/{target}"


def _text(item: Element) -> str:
    # Фонетические подсказки rPh не входят в видимый текст ячейки.
    return "".join(t.text or "" for part in item if part.tag != f"{_MAIN}rPh" for t in part.iter(f"{_MAIN}t"))


def _rows(sheet: Element, shared: list[str]) -> list[list[str]]:
    rows: list[list[str]] = []
    for row in sheet.iter(f"{_MAIN}row"):
        values: dict[int, str] = {}
        for at, cell in enumerate(row.iter(f"{_MAIN}c")):
            column = _column(cell.attrib["r"]) if "r" in cell.attrib else at
            if column >= MAX_COLUMNS:
                continue
            values[column] = _value(cell, shared)
        number = int(row.attrib.get("r", len(rows) + 1))
        if number > MAX_ROWS:
            raise Invalid("TABLE_TOO_LARGE", f"В таблице больше {MAX_ROWS} строк. Разделите её на части")
        # Пропущенные строки сохраняются: номер в сообщении об ошибке должен совпадать с номером в Excel.
        rows += [[] for _ in range(number - 1 - len(rows))]
        rows.append([values.get(i, "") for i in range(max(values, default=-1) + 1)])
    return rows


def _column(reference: str) -> int:
    letters = re.match(r"[A-Z]+", reference)
    number = 0
    for letter in letters[0] if letters else "A":
        number = number * 26 + ord(letter) - 64
    return number - 1


def _value(cell: Element, shared: list[str]) -> str:
    kind = cell.attrib.get("t", "n")
    if kind == "inlineStr":
        inline = cell.find(f"{_MAIN}is")
        return _text(inline) if inline is not None else ""
    raw = cell.findtext(f"{_MAIN}v") or ""
    if kind == "s":
        return shared[int(raw)]
    if kind == "n" and raw:
        number = float(raw)
        # Артикул 1024 Excel хранит как число 1024.0 или 1.024E3.
        return str(int(number)) if number.is_integer() and abs(number) < 1e15 else raw
    return raw
