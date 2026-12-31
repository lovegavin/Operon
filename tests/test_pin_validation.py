"""Historical pin validation must classify unavailable generations."""
import pytest
from types import SimpleNamespace

from src.web.execution_pins import validated_pins


def test_missing_generation_is_classified_and_not_accepted():
    pin = {'version': '1.0', 'package': 'demo', 'sha256': 'a' * 64,
           'code_sha': 'b' * 64}

    def missing(graph):
        raise FileNotFoundError('snapshots/generation.json')

    result = validated_pins(SimpleNamespace(plugins=SimpleNamespace(snapshot=missing)),
                            {'portable': [pin]})
    assert 'portable' not in result
    assert result['__errors__'][0]['operator'] == 'portable'
    assert result['__errors__'][0]['reason'] == 'pin_generation_missing'


def test_unreadable_generation_is_classified():
    pin = {'version': '1.0', 'package': 'demo', 'sha256': 'a' * 64,
           'code_sha': 'b' * 64}

    def unreadable(graph):
        raise PermissionError('snapshots/generation.json')

    result = validated_pins(SimpleNamespace(plugins=SimpleNamespace(snapshot=unreadable)),
                            {'portable': [pin]})
    assert 'portable' not in result
    assert result['__errors__'][0]['reason'] == 'pin_generation_unreadable'


def test_pin_conflict_keeps_its_error_subclass(monkeypatch):
    """A CommandError conflict keeps its code when the missing pins are appended."""
    from operonsi import pins
    from operonsi.documents import CommandError

    def requirements(graph, replacements=None, state=None):
        raise CommandError('pin_conflict', '未满足的插件版本')

    monkeypatch.setattr(pins, 'requirements', requirements)
    monkeypatch.setattr(pins, 'refresh_bundled', lambda raw, bundled: raw)
    monkeypatch.setattr(pins, 'unresolved', lambda state, required, limit=5: ' demo (demo, pinned 1.0).')

    candidates = [{'descriptors': [], 'plugin_lock': {}}]
    bundled = {'descriptors': []}
    with pytest.raises(CommandError) as caught:
        pins.resolve(SimpleNamespace(nodes=[], edges=[], plugin_lock={}), candidates, bundled)
    assert isinstance(caught.value, CommandError)
    assert caught.value.code == 'pin_conflict'
    assert '未满足的插件版本' in str(caught.value)


def test_released_replacement_compares_operator_version_not_package_version():
    """A bundled package bumped past the operator version still migrates old pins."""
    import json
    from pathlib import Path

    from operonsi import pins
    from src.web.models import Graph

    root = Path(__file__).resolve().parents[1]
    history = json.loads((root / 'operonsi/bundled_history.json').read_text(encoding='utf-8'))
    package = next(item for item in history['packages']
                   if 'describe' in item['operators']
                   and any(release['tag'] == 'v0.5.1' for release in item['releases']))
    old = package['implementation']
    current = {
        'id': 'describe', 'version': '1.0.0', 'origin': 'bundled',
        'distribution': 'operonsi-core',
        'implementation': {**old, 'version': '1.0.4', 'code_sha': 'c' * 64},
    }
    graph = Graph.model_validate({
        'schema_version': 2, 'name': 'pin-probe', 'base_dir': '.',
        'nodes': [
            {'id': 'input', 'kind': 'source', 'position': {'x': 0, 'y': 0},
             'source': {'path': 'input.csv', 'dims': ['sample', 'feature'],
                        'labels': {'sample': 'auto', 'feature': 'builtin'}}},
            {'id': 'summary', 'kind': 'operator', 'position': {'x': 1, 'y': 0},
             'operator': 'describe', 'params': {}},
        ],
        'edges': [{'id': 'e1', 'source': 'input', 'target': 'summary'}],
        'plugin_lock': {'describe': old},
    })
    released = pins.released_replacements(graph, {'describe': current})
    assert released[('describe', pins.identity(old))] == current['implementation']
