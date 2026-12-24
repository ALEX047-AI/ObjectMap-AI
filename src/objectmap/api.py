"""HTTP API пространственного ядра ObjectMap AI."""
import os
from pathlib import Path
from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from .core import Cell, Item, Point
from .demo import create_demo
from .storage import MapStore, payload_from_spatial, spatial_from_payload


class PointInput(BaseModel):
    x: float
    y: float


class CellInput(BaseModel):
    id: str
    rack: str
    section: str
    level: str
    position: str
    access_node: str


class ItemInput(BaseModel):
    sku: str
    name: str
    cell_id: str


class MapInput(BaseModel):
    nodes: dict[str, PointInput]
    edges: list[tuple[str,str]]
    cells: list[CellInput]
    items: list[ItemInput]


class ObservationInput(BaseModel):
    sku: str
    cell_id: str
    source: str = Field(min_length=1, max_length=100)


def create_app(db_path: str | Path | None = None) -> FastAPI:
    app = FastAPI(title='ObjectMap AI API', version='0.4.0')
    web_dir = Path(__file__).resolve().parent / 'web'
    app.mount('/static', StaticFiles(directory=web_dir), name='static')

    @app.get('/', include_in_schema=False)
    def frontend():
        return FileResponse(web_dir / 'index.html')
    store = MapStore(db_path or os.environ.get('OBJECTMAP_DB', 'objectmap.sqlite3'))
    if store.load_map('demo') is None:
        store.save_map('demo', payload_from_spatial(create_demo()))

    def get_map(map_id: str):
        payload = store.load_map(map_id)
        if payload is None:
            raise HTTPException(404, 'Карта не найдена')
        return payload

    @app.get('/api/health')
    def health():
        return {'status':'ok','version':'0.4.0'}

    @app.get('/api/maps')
    def maps():
        return {'maps':store.list_maps()}

    @app.get('/api/maps/{map_id}')
    def map_detail(map_id: str):
        return get_map(map_id)

    @app.put('/api/maps/{map_id}')
    def save_map(map_id: str, body: MapInput):
        payload = body.model_dump()
        try:
            spatial_from_payload(payload)
        except (ValueError, TypeError, KeyError) as exc:
            raise HTTPException(422, str(exc)) from exc
        store.save_map(map_id, payload)
        return {'id':map_id, 'saved':True}

    @app.post('/api/maps/{map_id}/clone', status_code=201)
    def clone_map(map_id: str, new_id: str = Query(min_length=1, max_length=80, pattern=r'^[a-zA-Z0-9_-]+$')):
        payload = get_map(map_id)
        if store.load_map(new_id) is not None:
            raise HTTPException(409, 'Карта с таким именем уже существует')
        store.save_map(new_id, payload)
        return {'id': new_id, 'created': True}

    @app.get('/api/maps/{map_id}/search')
    def search(map_id: str, q: str = Query(min_length=1)):
        spatial = spatial_from_payload(get_map(map_id))
        return {'items':[{'sku':i.sku,'name':i.name,'cell_id':i.cell_id} for i in spatial.search(q)]}

    @app.get('/api/maps/{map_id}/locate/{sku}')
    def locate(map_id: str, sku: str, start: str = 'entrance'):
        spatial = spatial_from_payload(get_map(map_id))
        try:
            return spatial.locate(start, sku)
        except ValueError as exc:
            raise HTTPException(404 if str(exc)=='Товар не найден' else 422, str(exc)) from exc

    @app.post('/api/maps/{map_id}/observations', status_code=201)
    def add_observation(map_id: str, body: ObservationInput):
        spatial = spatial_from_payload(get_map(map_id))
        if body.sku not in spatial.items or body.cell_id not in spatial.cells:
            raise HTTPException(422, 'Неизвестный товар или ячейка')
        return store.add_observation(map_id,body.sku,body.cell_id,body.source)

    @app.get('/api/maps/{map_id}/observations/{sku}')
    def observations(map_id: str, sku: str):
        spatial = spatial_from_payload(get_map(map_id))
        if sku not in spatial.items:
            raise HTTPException(404, 'Товар не найден')
        return {'observations':store.observations(map_id,sku)}

    return app


app = create_app()
