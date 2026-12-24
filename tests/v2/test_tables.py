"""Таблицы Excel и ежедневные копии."""

import io
import zipfile
from datetime import date, timedelta

from conftest import code_of

from objectmap.config import Settings
from objectmap.infrastructure.backup import KEEP_DAILY, daily_backup
from objectmap.infrastructure.tables import table_text

NS = 'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"'


def workbook(sheet, shared="", sheet_name="worksheets/sheet7.xml"):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as book:
        relation = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
        book.writestr(
            "xl/workbook.xml", f'<workbook {NS} xmlns:r="{relation}"><sheets><sheet name="Л" sheetId="7" r:id="rId3"/></sheets></workbook>'
        )
        book.writestr(
            "xl/_rels/workbook.xml.rels",
            f'<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            f'<Relationship Id="rId3" Target="{sheet_name}"/></Relationships>',
        )
        book.writestr(f"xl/{sheet_name}", f"<worksheet {NS}><sheetData>{sheet}</sheetData></worksheet>")
        if shared:
            book.writestr("xl/sharedStrings.xml", f"<sst {NS}>{shared}</sst>")
    return buffer.getvalue()


SHARED = (
    "".join(f"<si><t>{t}</t></si>" for t in ("Артикул", "Наименование", "Кол-во", "Ячейка", "R1/S1/L1/C1"))
    + "<si><r><t>Рулетка </t></r><r><t>5 м</t></r></si>"
)
SHEET = (
    '<row r="1"><c r="A1" t="s"><v>0</v></c><c r="B1" t="s"><v>1</v></c><c r="C1" t="s"><v>2</v></c><c r="D1" t="s"><v>3</v></c></row>'
    '<row r="3"><c r="A3"><v>1024.0</v></c><c r="B3" t="s"><v>5</v></c><c r="C3"><v>7</v></c><c r="D3" t="s"><v>4</v></c></row>'
)


def send(world, data, name="t.xlsx"):
    return world.http.post(f"/api/v1/spaces/{world.sid}/table", files={"file": (name, data)})


def test_excel_book_becomes_catalog(world):
    text = send(world, workbook(SHEET, SHARED)).json()["text"]
    assert text.splitlines() == ["Артикул;Наименование;Кол-во;Ячейка", "", "1024;Рулетка 5 м;7;R1/S1/L1/C1"]
    report = world.http.post(f"/api/v1/spaces/{world.sid}/import.csv", json={"text": text, "dry_run": False}).json()
    assert report["applied"] and report["placements_changed"] == 1
    item = world.product("1024")
    assert item["name"] == "Рулетка 5 м" and item["total_quantity"] == 7


def test_russian_excel_csv_and_inline_strings(world):
    text = "Артикул;Название\nЯ-1;Щётка\n"
    assert send(world, text.encode("cp1251"), "t.csv").json()["text"] == text
    assert send(world, text.encode("utf-8-sig"), "t.csv").json()["text"] == text
    inline = '<row><c t="inlineStr"><is><t>Код</t></is></c><c t="inlineStr"><is><t>Товар</t></is></c></row>'
    assert table_text(workbook(inline)) == "Код;Товар\n"


def test_unreadable_tables_are_explained(world):
    assert code_of(send(world, b"PK\x03\x04junk")) == "TABLE_UNREADABLE"
    assert code_of(send(world, b"\xd0\xcf\x11\xe0old")) == "TABLE_OLD_EXCEL"
    assert code_of(send(world, b"a" * 5_000_001)) == "TABLE_TOO_LARGE"
    assert code_of(send(world, workbook('<row r="99999999"><c><v>1</v></c></row>'))) == "TABLE_TOO_LARGE"
    bomb = workbook("").replace(b"<worksheet", b"<worksheet")
    with zipfile.ZipFile(io.BytesIO(bomb)) as book:
        parts = {n: book.read(n) for n in book.namelist()}
    parts["xl/worksheets/sheet7.xml"] = b'<!DOCTYPE x [<!ENTITY a "aaaa">]>' + parts["xl/worksheets/sheet7.xml"]
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as book:
        for name, data in parts.items():
            book.writestr(name, data)
    assert code_of(send(world, buffer.getvalue())) == "TABLE_UNREADABLE"
    twice = "Название;Товар;Артикул\nа;б;в\n"
    assert code_of(world.http.post(f"/api/v1/spaces/{world.sid}/import.csv", json={"text": twice})) == "CSV_COLUMNS"


def test_daily_copies_keep_a_week(tmp_path):
    import sqlite3

    settings = Settings(database_url=f"sqlite:///{(tmp_path / 'db.sqlite3').as_posix()}", media_dir=tmp_path / "media")
    day = date(2026, 12, 1)
    assert daily_backup(settings, day) is None, "базы ещё нет"
    sqlite3.connect(tmp_path / "db.sqlite3").close()
    (tmp_path / "backups").mkdir()
    (tmp_path / "backups" / "моя копия.zip").write_bytes(b"keep")
    for n in range(10):
        assert daily_backup(settings, day + timedelta(days=n))
        assert daily_backup(settings, day + timedelta(days=n)) is None, "вторая копия за день не нужна"
    names = sorted(p.name for p in (tmp_path / "backups").iterdir())
    assert len(names) == KEEP_DAILY + 1 and names[0] == "objectmap-2026-12-04.zip" and "моя копия.zip" in names


def test_backup_from_the_page(client, database_url):
    reply = client.get("/api/v1/backup")
    if not database_url.startswith("sqlite"):
        assert code_of(reply) == "BACKUP_SQLITE_ONLY"
        return
    with zipfile.ZipFile(io.BytesIO(reply.content)) as copy:
        assert {"manifest.json", "database.sqlite3"} <= set(copy.namelist())
    assert "objectmap-" in reply.headers["content-disposition"]
