from operonsi.engine.cache_environment import inspect


def test_same_version_dependency_code_change_invalidates_fingerprint(tmp_path, monkeypatch):
    """A same-version reinstall cannot hide behind unchanged METADATA."""
    site = tmp_path / 'site'
    metadata = site / 'operonsi_cache_fixture-1.0.dist-info'
    metadata.mkdir(parents=True)
    (metadata / 'METADATA').write_text(
        'Metadata-Version: 2.1\nName: operonsi-cache-fixture\nVersion: 1.0\n', encoding='utf-8')
    (metadata / 'RECORD').write_text(
        'operonsi_cache_fixture.py,,\noperonsi_cache_fixture-1.0.dist-info/METADATA,,\n'
        'operonsi_cache_fixture-1.0.dist-info/RECORD,,\n', encoding='utf-8')
    code = site / 'operonsi_cache_fixture.py'
    code.write_text('value = 1\n', encoding='utf-8')
    monkeypatch.syspath_prepend(str(site))
    before = inspect(['operonsi-cache-fixture==1.0'])
    code.write_text('value = 2\n', encoding='utf-8')
    after = inspect(['operonsi-cache-fixture==1.0'])
    assert before['verified'] and after['verified']
    assert before['digest'] != after['digest']
