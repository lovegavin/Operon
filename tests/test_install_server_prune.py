from pathlib import Path

from scripts import install_server


def _version(root: Path, name: str) -> Path:
    directory = root / 'versions' / name
    (directory / 'runtime' / 'bin').mkdir(parents=True)
    (directory / 'runtime' / 'bin' / 'python').write_text('', encoding='utf-8')
    return directory


def test_prune_versions_keeps_every_installed_tree(tmp_path):
    root = tmp_path / 'server'
    kept = _version(root, '20261204T000000-aaaaaaaa')
    old = _version(root, '20261203T000000-bbbbbbbb')
    (root / 'versions' / '.install.lock').write_text('', encoding='utf-8')

    removed = install_server.prune_versions(root, kept)

    assert removed == []
    assert kept.is_dir()
    assert old.is_dir()
    assert (old / 'runtime' / 'bin' / 'python').is_file()
    assert (root / 'versions' / '.install.lock').is_file()


def test_prune_versions_without_a_versions_directory_is_a_no_op(tmp_path):
    assert install_server.prune_versions(tmp_path / 'nothing', tmp_path / 'keep') == []
