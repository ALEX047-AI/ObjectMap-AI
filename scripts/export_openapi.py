"""Записать контракт API в docs/api/openapi.json."""

import json
from pathlib import Path

from objectmap.config import Settings
from objectmap.main import create_app

target = Path(__file__).resolve().parent.parent / "docs" / "api" / "openapi.json"
schema = create_app(Settings(database_url="sqlite:///:memory:", seed_demo=False)).openapi()
target.write_text(json.dumps(schema, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
