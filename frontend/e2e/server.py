"""Сервер для браузерных испытаний: пустая временная база с демонстрационными данными.

Режим token дополнительно создаёт администратора и наблюдателя, токены пишутся во временный файл.
"""

import contextlib
import io
import json
import os
import sqlite3
import sys
import tempfile
from pathlib import Path

port, mode = sys.argv[1], sys.argv[2]
root = tempfile.mkdtemp(prefix="objectmap-e2e-")
os.environ["OBJECTMAP_DATABASE_URL"] = f"sqlite:///{root}/e2e.db"
os.environ["OBJECTMAP_MEDIA_DIR"] = f"{root}/media"
os.environ["OBJECTMAP_AUTH"] = mode

from objectmap.cli import main  # noqa: E402


def user(name: str, *options: str) -> str:
    output = io.StringIO()
    with contextlib.redirect_stdout(output):
        main(["user-add", name, *options])
    return output.getvalue().split()[-1]


main(["migrate"])
main(["seed"])
if mode == "token":
    tokens = {"admin": user("Администратор", "--admin"), "viewer": user("Наблюдатель")}
    with contextlib.closing(sqlite3.connect(f"{root}/e2e.db")) as connection:
        (space_id,) = connection.execute("SELECT id FROM space WHERE profile = 'warehouse'").fetchone()
    main(["grant", "Наблюдатель", space_id, "viewer"])
    Path(tempfile.gettempdir(), "objectmap-e2e-tokens.json").write_text(json.dumps(tokens), encoding="utf-8")
main(["serve", "--port", port])
