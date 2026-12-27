"""Restore previously tested release bytes. Check every file before any upload."""
from pathlib import Path
import gzip
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import zlib

SOURCE = Path(__file__).resolve().parent
DIGEST = '358463282a7d28ca0f347564069b75ae5d34bde532c45d015c2ce0d42eee1679'
SUMS = 'SHA256SUMS.txt'
LINUX = 'operon-1.0.0-portable-linux-x86_64.tar.gz'
WIN = 'operon-1.0.0-portable-windows-x86_64.zip'
SETUP = 'operon-1.0.0-setup-windows-x86_64.exe'
BASELINE = {
    LINUX: '676309170d38b3431641dac8aa56e629e6a970029fa554860716b0d4591906bd',
    WIN: 'a568a1dca27d38826ce21d0d34b1c0dc0b2a643a87bdeca657d9f205c0470b27',
    SETUP: '38f70a9941df0911150ec4e3b892662888b93bc59155dda6810cabddec36bc23',
}
PATCHES = {
    LINUX[:-3]: '3f6d5e0d65c35d373eddee21d8b315ec3f0f8012e65aba888464c4f373ec43fe',
    WIN: '31cf0918f9d4c24ffcdeb8ce0c733563771a48fa584509aaced14b7159e6f4e0',
    'setup-content.bin': '1b9a46d7ae855992770c6b16653dca50d8de22091b188b05330fc25950b20085',
}


def digest(path):
    with path.open('rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest()


def verify(folder):
    assert digest(folder / SUMS) == DIGEST
    expected = {n: h for h, n in (line.split('  ') for line in (folder / SUMS).read_text('ascii').splitlines())}
    assert len(expected) == 11
    expected[SUMS] = DIGEST
    assert {f.name for f in folder.iterdir()} == expected.keys()
    for name, pin in expected.items():
        assert (folder / name).is_file() and not (folder / name).is_symlink()
        assert digest(folder / name) == pin, name
    return expected


def patch(tmp, name, data):
    f = tmp / name
    f.write_bytes(data)
    f.chmod(0o755 if name == WIN else 0o644)
    source = SOURCE / 'patches' / (name + '.patch')
    assert digest(source) == PATCHES[name]
    subprocess.run(['git', 'apply', '--no-index', '-p2', str(source)], cwd=tmp, check=True)
    return f.read_bytes()


def raw_deflate(payload, level, memory):
    compressor = zlib.compressobj(level, zlib.DEFLATED, -15, memory)
    return compressor.compress(payload) + compressor.flush()


def restore(old, out):
    for name, pin in BASELINE.items():
        assert digest(old / name) == pin, name
    shutil.copytree(SOURCE / 'static', out)
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        (out / WIN).write_bytes(patch(tmp, WIN, (old / WIN).read_bytes()))
        tar = patch(tmp, LINUX[:-3], gzip.decompress((old / LINUX).read_bytes()))
        assert hashlib.sha256(tar).hexdigest() == '82f68b51cb7c68a23a709f5bf5c956987efe10c4883d0ef438cb29ff9b8f36e7'
        header = bytes.fromhex('1f8b0808496a306b00ff') + LINUX[:-3].encode('ascii') + b'\0'
        tail = bytes.fromhex('787e0ffa0008db12')
        (out / LINUX).write_bytes(header + raw_deflate(tar, 3, 8) + tail)
        del tar
        head = (SOURCE / 'setup-head.bin').read_bytes()
        stream = zlib.decompressobj(-15)
        raw = stream.decompress((old / SETUP).read_bytes()[len(head):]) + stream.flush()
        assert stream.eof and len(stream.unused_data) == 4
        payload = patch(tmp, 'setup-content.bin', raw)
        (out / SETUP).write_bytes(head + raw_deflate(payload, 9, 9) + (SOURCE / 'setup-tail.bin').read_bytes())
    print(json.dumps(dict(zlib=zlib.ZLIB_RUNTIME_VERSION, assets=verify(out)), sort_keys=True))


if __name__ == '__main__':
    if not __debug__:
        raise RuntimeError('Checks must be enabled')
    before, after = map(Path, sys.argv[1:])
    restore(before, after)

