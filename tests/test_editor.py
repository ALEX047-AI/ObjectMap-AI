from fastapi.testclient import TestClient
from objectmap.api import create_app


def test_clone_and_edit(tmp_path):
    client = TestClient(create_app(tmp_path / 'editor.sqlite3'))
    response = client.post('/api/maps/demo/clone?new_id=workshop')
    assert response.status_code == 201
    assert client.post('/api/maps/demo/clone?new_id=workshop').status_code == 409
    payload = client.get('/api/maps/workshop').json()
    payload['nodes']['new_node'] = {'x': 10, 'y': 5}
    payload['edges'].append(['entrance', 'new_node'])
    payload['cells'].append({'id': 'NEW_CELL', 'rack': 'R3', 'section': 'S1', 'level': 'L1', 'position': 'C1', 'access_node': 'new_node'})
    payload['items'].append({'sku': 'NEW-1', 'name': 'Новый товар', 'cell_id': 'NEW_CELL'})
    assert client.put('/api/maps/workshop', json=payload).status_code == 200
    result = client.get('/api/maps/workshop/locate/NEW-1?start=entrance')
    assert result.status_code == 200
    assert result.json()['path'][-1] == 'new_node'
    assert client.get('/api/maps/demo/search?q=NEW-1').json()['items'] == []


def test_invalid_map_not_saved(tmp_path):
    client = TestClient(create_app(tmp_path / 'editor.sqlite3'))
    payload = client.get('/api/maps/demo').json()
    payload['edges'].append(['entrance', 'unknown'])
    assert client.put('/api/maps/demo', json=payload).status_code == 422
    assert ['entrance', 'unknown'] not in client.get('/api/maps/demo').json()['edges']
