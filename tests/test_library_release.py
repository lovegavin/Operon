"""Release errors must be caught before building/publishing an operator update."""
import json
from pathlib import Path
import runpy
import subprocess
import sys

import pytest

HELPER = runpy.run_path(str(Path(__file__).resolve().parents[1] / 'scripts/release_library.py'))


def test_library_version_and_tag_are_independent_of_application(tmp_path):
    (tmp_path / 'library').mkdir()
    config = {'version': '2026.11.4', 'minimum_application': '2.0.4', 'build_application': '2.0.4'}
    file = tmp_path / 'library/release.json'
    file.write_text(json.dumps(config), encoding='utf-8')
    assert HELPER['configuration'](tmp_path, 'library-v2026.11.4') == config
    with pytest.raises(ValueError, match='tag differs'):
        HELPER['configuration'](tmp_path, 'v2.0.4')
    config['build_application'] = '2.2.2'
    file.write_text(json.dumps(config), encoding='utf-8')
    with pytest.raises(ValueError, match='minimum supported'):
        HELPER['configuration'](tmp_path)


def test_checkout_cannot_impersonate_released_application(tmp_path, monkeypatch):
    import operonsi
    monkeypatch.setattr(operonsi, '__file__', str(tmp_path / 'operonsi/__init__.py'))
    with pytest.raises(ValueError, match='source checkout|python -I'):
        HELPER['released_application'](tmp_path, {'build_application': operonsi.__version__})


def test_wrong_released_application_is_rejected(tmp_path):
    with pytest.raises(ValueError, match='Expected released|python -I'):
        HELPER['released_application'](tmp_path, {'build_application': '0.0.0'})


@pytest.mark.parametrize('name,dependency', [
    ('esm_embedding_autoencoder', 'torch'), ('vhh_humanization_score', 'Bio'),
    *[(name, 'rdkit') for name in ('rdkit_atom_environment_histogram', 'rdkit_charge_profile',
                                  'rdkit_fragment_profile', 'rdkit_reaction_smarts_apply')]])
def test_optional_dependencies_are_not_imported_during_registration(name, dependency):
    import numpy

    source = Path(__file__).resolve().parents[1] / 'library/seed/src/task/step/steps' / (name + '.py')
    code = """
from importlib.util import find_spec
import os, runpy, sys

_, dependency, source, seed, checkout, numpy_parent = sys.argv
sys.modules[dependency] = None
if find_spec('operonsi') is None or find_spec('src') is None:
    sys.path.insert(0, checkout)
if find_spec('numpy') is None:
    sys.path.append(numpy_parent)
import src.task.step.steps as steps
steps.__path__.append(os.path.join(seed, 'src', 'task', 'step', 'steps'))
runpy.run_path(source)
"""
    subprocess.run([sys.executable, '-I', '-c', code, dependency, str(source),
                    str(source.parents[4]), str(Path(__file__).resolve().parents[1]),
                    str(Path(numpy.__file__).resolve().parents[1])], check=True)
