"""The next start finishes the version cleanup Setup had to abandon."""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from operon.installation_maintenance import installation_root, prune_versions  # noqa: E402


def _installation(tmp_path, current='versions/5.12.2-abc'):
    (tmp_path / 'installation.json').write_text(
        json.dumps({'version': '5.12.2', 'current': current}), encoding='utf-8')
    for name in ('5.12.1-old', '5.12.2-abc'):
        (tmp_path / 'versions' / name).mkdir(parents=True)
        (tmp_path / 'versions' / name / 'marker.txt').write_text(name, encoding='utf-8')
    return tmp_path


def test_removes_superseded_release_and_keeps_current(tmp_path):
    root = _installation(tmp_path)
    assert prune_versions(root) == ['5.12.1-old']
    assert sorted(p.name for p in (root / 'versions').iterdir()) == ['5.12.2-abc']


def test_locked_release_is_kept_without_an_error(tmp_path):
    root = _installation(tmp_path)
    locked = root / 'versions' / '5.12.1-old'
    original = Path.rename

    def refuse(self, target):
        if self == locked:
            raise PermissionError(13, 'Access is denied', str(self))
        return original(self, target)

    Path.rename = refuse
    try:
        assert prune_versions(root) == []
    finally:
        Path.rename = original
    assert locked.is_dir()


def test_stable_data_root_record_is_recognised(tmp_path):
    root = _installation(tmp_path)
    (root / 'data').mkdir()
    (root / 'installation.json').rename(root / 'data' / 'installation.json')
    assert installation_root(root / 'versions' / '5.12.2-abc') == root
    assert prune_versions(root) == ['5.12.1-old']


def test_missing_record_is_not_an_installation(tmp_path):
    (tmp_path / 'versions' / '5.12.1-old').mkdir(parents=True)
    assert prune_versions(tmp_path) == []
    assert (tmp_path / 'versions' / '5.12.1-old').is_dir()


def test_release_marker_does_not_masquerade_as_the_installation_root(tmp_path):
    """Every release carries operon-install.json; only the record locates the root."""
    root = _installation(tmp_path)
    release = root / 'versions' / '5.12.2-abc'
    (release / 'operon-install.json').write_text(json.dumps({'profile_id': '0' * 32}), encoding='utf-8')
    assert installation_root(release) == root
    assert prune_versions(installation_root(release)) == ['5.12.1-old']


def test_leftover_scratch_directory_is_cleaned_up(tmp_path):
    root = _installation(tmp_path)
    scratch = root / 'versions' / '.prune-5.12.0-crashed'
    scratch.mkdir()
    (scratch / 'marker.txt').write_text('crashed', encoding='utf-8')
    removed = prune_versions(root)
    assert sorted(removed) == ['.prune-5.12.0-crashed', '5.12.1-old']
    assert sorted(p.name for p in (root / 'versions').iterdir()) == ['5.12.2-abc']
