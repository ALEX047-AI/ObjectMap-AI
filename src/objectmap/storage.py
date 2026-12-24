"""Хранение пространственной карты и наблюдений в SQLite."""
import json
import sqlite3
from contextlib import contextmanager
from dataclasses import asdict
from pathlib import Path
from .core import Cell, Item, Point, SpatialMap


class MapStore:
    def __init__(self, path: str | Path):
        self.path = str(path)
        with self._connect() as db:
            db.execute('CREATE TABLE IF NOT EXISTS maps (id TEXT PRIMARY KEY, payload TEXT NOT NULL)')
            db.execute('CREATE TABLE IF NOT EXISTS observations (id INTEGER PRIMARY KEY AUTOINCREMENT, map_id TEXT NOT NULL, sku TEXT NOT NULL, cell_id TEXT NOT NULL, observed_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, source TEXT NOT NULL, FOREIGN KEY(map_id) REFERENCES maps(id))')

    @contextmanager
    def _connect(self):
        db = sqlite3.connect(self.path)
        try:
            db.execute('PRAGMA foreign_keys=ON')
            with db:
                yield db
        finally:
            db.close()

    def save_map(self, map_id: str, payload: dict):
        with self._connect() as db:
            db.execute('INSERT INTO maps (id, payload) VALUES (?, ?) ON CONFLICT(id) DO UPDATE SET payload=excluded.payload', (map_id, json.dumps(payload, ensure_ascii=False)))

    def load_map(self, map_id: str) -> dict | None:
        with self._connect() as db:
            row = db.execute('SELECT payload FROM maps WHERE id=?', (map_id,)).fetchone()
        return json.loads(row[0]) if row else None

    def list_maps(self) -> list[str]:
        with self._connect() as db:
            return [row[0] for row in db.execute('SELECT id FROM maps ORDER BY id')]

    def add_observation(self, map_id: str, sku: str, cell_id: str, source: str) -> dict:
        with self._connect() as db:
            cursor = db.execute('INSERT INTO observations(map_id,sku,cell_id,source) VALUES (?,?,?,?)', (map_id,sku,cell_id,source))
            row = db.execute('SELECT id,map_id,sku,cell_id,observed_at,source FROM observations WHERE id=?', (cursor.lastrowid,)).fetchone()
        return dict(zip(('id','map_id','sku','cell_id','observed_at','source'),row))

    def observations(self, map_id: str, sku: str) -> list[dict]:
        with self._connect() as db:
            rows = db.execute('SELECT id,map_id,sku,cell_id,observed_at,source FROM observations WHERE map_id=? AND sku=? ORDER BY id', (map_id,sku)).fetchall()
        return [dict(zip(('id','map_id','sku','cell_id','observed_at','source'),row)) for row in rows]


def spatial_from_payload(payload: dict) -> SpatialMap:
    return SpatialMap(
        nodes={key: Point(**value) for key,value in payload['nodes'].items()},
        edges=[tuple(edge) for edge in payload['edges']],
        cells=[Cell(**cell) for cell in payload['cells']],
        items=[Item(**item) for item in payload['items']],
    )


def payload_from_spatial(spatial: SpatialMap) -> dict:
    edges = sorted({tuple(sorted((a,b))) for a, neighbors in spatial.adj.items() for b in neighbors})
    return {'nodes': {name:asdict(point) for name,point in spatial.nodes.items()}, 'edges': [list(e) for e in edges], 'cells':[asdict(c) for c in spatial.cells.values()], 'items':[asdict(i) for i in spatial.items.values()]}
