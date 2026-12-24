"""Интеграционные проверки API и сохранения данных."""
import tempfile
import unittest
from pathlib import Path
from fastapi.testclient import TestClient
from objectmap.api import create_app


class ApiTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.client = TestClient(create_app(Path(self.tmp.name) / 'test.sqlite3'))

    def tearDown(self):
        self.client.close()
        self.tmp.cleanup()

    def test_health_and_demo(self):
        self.assertEqual(self.client.get('/api/health').json()['status'],'ok')
        self.assertIn('demo',self.client.get('/api/maps').json()['maps'])

    def test_search_and_locate(self):
        self.assertEqual(self.client.get('/api/maps/demo/search',params={'q':'краска'}).json()['items'][0]['sku'],'P-014')
        route=self.client.get('/api/maps/demo/locate/P-014',params={'start':'entrance'})
        self.assertEqual(route.status_code,200)
        self.assertEqual(route.json()['distance_m'],8)

    def test_invalid_map_is_rejected(self):
        body=self.client.get('/api/maps/demo').json()
        body['cells'][0]['access_node']='missing'
        self.assertEqual(self.client.put('/api/maps/bad',json=body).status_code,422)
        self.assertEqual(self.client.get('/api/maps/bad').status_code,404)

    def test_save_and_reload(self):
        body=self.client.get('/api/maps/demo').json()
        self.assertEqual(self.client.put('/api/maps/new',json=body).status_code,200)
        self.assertEqual(self.client.get('/api/maps/new').json(),body)

    def test_observations(self):
        data={'sku':'P-014','cell_id':'C4','source':'manual'}
        self.assertEqual(self.client.post('/api/maps/demo/observations',json=data).status_code,201)
        self.assertEqual(len(self.client.get('/api/maps/demo/observations/P-014').json()['observations']),1)
        self.assertEqual(self.client.post('/api/maps/demo/observations',json={**data,'cell_id':'unknown'}).status_code,422)

    def test_unknown_item(self):
        self.assertEqual(self.client.get('/api/maps/demo/locate/unknown').status_code,404)
