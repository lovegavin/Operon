import hashlib
import json
from pathlib import Path
import struct
import zipfile

import pytest

from scripts.build_setup import append_payload, payload_spec, MAGIC


def archive(tmp_path, *, full=True, extra=False):
    payload = tmp_path / 'payload.zip'
    with zipfile.ZipFile(payload, 'w') as z:
        z.writestr('OperonSI Studio/example.txt', b'hello')
        z.writestr('OperonSI Studio/package-manifest.json', json.dumps({'version': '3.0.0', 'python_bundled': full,
            'files': [{'path': 'example.txt', 'bytes': 5, 'sha256': hashlib.sha256(b'hello').hexdigest()}]}))
        if extra:
            z.writestr('OperonSI Studio/unlisted.py', 'unexpected')
    return payload


def test_wrapper_preserves_executable_and_exact_verified_payload(tmp_path):
    payload = archive(tmp_path)
    spec = payload_spec(payload)
    host = tmp_path / 'host.exe'; host.write_bytes(b'MZ' + b'prefix' * 100)
    output = tmp_path / 'setup.exe'
    append_payload(host, payload, output)
    raw = output.read_bytes()
    magic, offset, length = struct.unpack('<16sqq', raw[-32:])
    assert magic == MAGIC == b'OPERONSI-SETUP-1'
    assert raw[:offset] == host.read_bytes()
    reader = (Path(__file__).resolve().parents[1] / 'installer' / 'InstallFiles.cs').read_text(encoding='utf-8')
    assert f'FooterMagic = Encoding.ASCII.GetBytes("{magic.decode("ascii")}")' in reader
    assert raw[offset:offset+length] == payload.read_bytes()
    assert spec['bytes'] == length and spec['files'] == 2
    assert hashlib.sha256(raw[offset:-32]).hexdigest() == spec['sha256']


@pytest.mark.parametrize('width', [15, 17])
def test_wrapper_rejects_identifier_that_would_be_padded_or_truncated(tmp_path, monkeypatch, width):
    from scripts import build_setup

    monkeypatch.setattr(build_setup, 'MAGIC', b'X' * width)
    with pytest.raises(ValueError, match='16-byte'):
        append_payload(tmp_path / 'host.exe', tmp_path / 'payload.zip', tmp_path / 'setup.exe')
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize('full,extra', [(False, False), (True, True)])
def test_incomplete_or_unlisted_runtime_is_rejected(tmp_path, full, extra):
    with pytest.raises(ValueError):
        payload_spec(archive(tmp_path, full=full, extra=extra))
