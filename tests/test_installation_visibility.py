"""The desktop bootstrap must expose the active version directory (6.0 §7.1.3)."""
import json
from pathlib import Path

from fastapi.testclient import TestClient

from src.web.api import create_app
from src.web.service import Settings


ROOT = Path(__file__).resolve().parents[1]


def test_bootstrap_reports_the_current_version_directory(tmp_path):
    app = tmp_path / 'OperonSI Studio'
    version = app / 'versions' / '6.0.0-abc123'
    version.mkdir(parents=True)
    (app / 'operonsi-install.json').write_text(json.dumps({
        'schema_version': 1, 'isolated': True, 'profile_id': 'a' * 32,
        'product': 'OperonSI', 'home': str(tmp_path / 'home')}), encoding='utf-8')
    (app / 'data').mkdir()
    (app / 'data' / 'installation.json').write_text(json.dumps({
        'owner': 'OperonSI Studio', 'version': '6.0.0',
        'current': 'versions/6.0.0-abc123'}), encoding='utf-8')

    settings = Settings(version / 'workspace', version / 'workspace' / '.studio', version / 'frontend',
                        testing=True, desktop=True, code_root=version)
    with TestClient(create_app(settings), base_url='http://127.0.0.1') as http:
        body = http.get('/api/bootstrap').json()
    assert body['current'] == 'versions/6.0.0-abc123'
    assert body['installation_root'] == str(app)
    assert body['stable_root'] == str(app / 'data')
