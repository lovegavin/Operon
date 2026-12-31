"""Historical SSH jobs use the same result UI endpoints as local/coordinated jobs."""
import io
import json
from pathlib import Path

from fastapi.testclient import TestClient
import numpy as np

from operonsi.remote.server import RemoteService
from src.web.api import create_app
from src.web.service import Settings

ROOT = Path(__file__).resolve().parents[1]


def _history(service):
    """Seed synthetic saved files without running a retired graph."""
    from matplotlib.figure import Figure

    job = {"id": "prior-results", "status": "complete", "order": ["figure"],
           "created_at": "2026-01-01T00:00:00+00:00", "name": "Synthetic results", "graph": {}}
    folder = service.jobs_dir / job["id"]
    output = folder / "output"
    matrix = output / "matrix"
    matrix.mkdir(parents=True)
    values = np.arange(256).reshape(128, 2)
    np.save(matrix / "data.npy", values, allow_pickle=False)
    plot = Figure(figsize=(3, 2))
    plot.subplots().imshow(values[:8], aspect="auto")
    figures = []
    for fmt in ("png", "pdf", "svg"):
        path = output / ("history." + fmt)
        plot.savefig(path, format=fmt)
        figures.append({"id": fmt, "format": fmt, "path": str(path)})
    record = {"filename": "history.png", "path": figures[0]["path"], "figures": figures}
    report = {"artifacts": [{"artifact_id": "saved-matrix", "name": "pcs", "disk_uri": "matrix"}]}
    summary = {"memory_report": "report.json", "task_dir": str(output),
               "steps": [{"name": "heatmap", "export_path": "step.json", "figures": figures}]}
    for path, obj in ((output / "step.json", record), (output / "report.json", report),
                      (output / "run_summary.json", summary), (folder / "job.json", job)):
        path.write_text(json.dumps(obj), encoding="utf-8")
    return job, values


def test_remote_history_previews_reports_figures_downloads_and_reconnect(tmp_path, monkeypatch, record_property):
    monkeypatch.setenv('OPERONSI_ADMISSION_DIR', str(tmp_path/'remote-admission'))
    remote = RemoteService(tmp_path/'server', input_roots=[tmp_path/'server'])
    app = create_app(Settings(tmp_path/'desktop', tmp_path/'desktop'/'s', ROOT/'frontend/dist',
                              testing=True, code_root=ROOT, admission_dir=tmp_path/'local-admission'))
    manager = app.state.service.remotes
    calls = []

    class Connection:
        def __init__(self, *args):
            self.connected = True
            self.info = remote.dispatch('bootstrap', {})
        def call(self, method, params=None):
            calls.append(method)
            result = remote.dispatch(method, params or {})
            if method == 'output_file':
                # The production server is Unix. Windows loopback workers use
                # extended I/O paths, which are not part of that wire format.
                result['path'] = result['path'].removeprefix('\\\\?\\')
            return result
        def close(self): self.connected = False

    manager.factory = Connection
    profile = manager.save({'name':'Results server', 'host':'example.org', 'username':'test',
                            'app_dir':'/app', 'workspace':'/work'})
    try:
        job, values = _history(remote.service)
        result = remote.service.details(job["id"])
        assert result["status"] == "complete"
        manager.connect(profile['id'], {})
        wrapped = manager.wrap_job(profile['id'], result)
        manager.persist()
        key = wrapped['id']
        with TestClient(app) as client:
            client.headers['X-Studio-Token'] = client.get('/api/bootstrap').json()['token']
            assert any(j['id']==key for j in client.get('/api/jobs').json())
            value = client.get('/api/jobs/'+key).json()
            artifact = next(a for a in value['report']['artifacts'] if a['name']=='pcs')
            url = f"/api/jobs/{key}/artifacts/{artifact['artifact_id']}"
            calls.clear()
            preview = client.get(url+'/preview')
            assert preview.status_code==200 and len(preview.json()['rows'])==20
            # The capacity monitor polls the host independently. Keep a snapshot
            # and require that the only history operation is the small preview.
            during_preview = calls.copy()
            record_property("preview_requests", json.dumps(during_preview))
            assert [m for m in during_preview if m != "host_capacity"] == ["preview"]
            assert "transfer_read" not in during_preview
            download = client.get(url+'/download')
            assert download.status_code==200, download.text
            array = np.load(io.BytesIO(download.content), allow_pickle=False)
            np.testing.assert_array_equal(array, values)
            assert 'transfer_read' in calls
            calls.clear()
            assert client.get(url+'/download').content==download.content
            assert 'transfer_read' not in calls  # Verified cached output is reused.
            index = next(i for i,s in enumerate(value['summary']['steps']) if s['name']=='heatmap')
            export = f'/api/jobs/{key}/exports/{index}'
            report = client.get(export)
            assert report.status_code==200 and report.json()['filename']=='history.png'
            assert client.get(export+'/download').status_code==200
            figure = client.get(export+'/figure')
            assert figure.status_code==200 and figure.content.startswith(b'\x89PNG\r\n')
            assert {f['format'] for f in value['summary']['steps'][index]['figures']} == {'png','pdf','svg'}
            for fmt, signature, media in [('png', b'\x89PNG', 'image/png'), ('pdf', b'%PDF-', 'application/pdf'), ('svg', b'<?xml', 'image/svg+xml')]:
                opened = client.get(export+'/figure', params={'format':fmt})
                assert opened.status_code == 200 and opened.content.startswith(signature)
                assert opened.headers['content-type'].startswith(media)
                assert opened.headers['content-disposition'].startswith('inline;')
                calls.clear()
                assert client.get(export+'/figure', params={'format':fmt}).content == opened.content
                assert 'transfer_read' not in calls
            # Two PDFs from the same remote step must resolve and cache separately.
            step_report = remote.service.export_file(job['id'], index)
            record = json.loads(step_report.read_text(encoding='utf-8'))
            first = next(f for f in record['figures'] if f['format'] == 'pdf')
            second = Path(first['path']).with_name('companion.pdf')
            second.write_bytes(Path(first['path']).read_bytes() + b'\n% companion figure\n')
            record['figures'].append({'id': 'companion', 'title': 'Companion', 'format': 'pdf', 'path': str(second)})
            step_report.write_text(json.dumps(record), encoding='utf-8')
            for figure_id, expected in [(first['id'], Path(first['path']).read_bytes()), ('companion', second.read_bytes())]:
                opened = client.get(export+'/figure', params={'format': 'pdf', 'figure_id': figure_id})
                assert opened.status_code == 200 and opened.content == expected
                calls.clear()
                assert client.get(export+'/figure', params={'format': 'pdf', 'figure_id': figure_id}).content == expected
                assert 'transfer_read' not in calls
            assert client.get(export+'/figure', params={'format':'exe'}).status_code == 422
            assert client.get(export+'/figure', params={'format':'tiff'}).status_code == 404
            assert client.get(f'/api/jobs/{key}/exports/999').status_code in (404,422)
            assert client.get(f'/api/jobs/{key}/artifacts/unknown/download').status_code in (404,422)
            manager.disconnect(profile['id'])
            offline = client.get(url+'/preview')
            assert offline.status_code==422 and offline.json()['code']=='remote_disconnected'
            manager.connect(profile['id'], {})
            assert client.get(url+'/preview').json()['rows']==preview.json()['rows']
    finally:
        manager.close()
        remote.handshake.close()
        remote.service.shutdown()
