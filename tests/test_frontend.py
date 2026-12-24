"""Проверка выдачи интерфейса карты из FastAPI."""
import tempfile
import unittest
from pathlib import Path
from fastapi.testclient import TestClient
from objectmap.api import create_app


class FrontendTests(unittest.TestCase):
    def test_frontend_and_assets(self):
        with tempfile.TemporaryDirectory() as directory:
            with TestClient(create_app(Path(directory) / 'test.sqlite3')) as client:
                page = client.get('/')
                self.assertEqual(page.status_code, 200)
                self.assertIn('SpatialGuide', page.text)
                for asset in ('app.js', 'style.css'):
                    response = client.get('/static/' + asset)
                    self.assertEqual(response.status_code, 200)
                self.assertEqual(client.get('/api/health').json()['version'], '0.4.0')
