"""Small deterministic archives for asset-library integration tests."""

import hashlib
import io
import zipfile

from operonsi.assets.materialize import materialize


def payload(entry):
    archive = io.BytesIO()
    with zipfile.ZipFile(archive, "w") as bundle:
        bundle.writestr(zipfile.ZipInfo("payload.bin"), entry["id"].encode())
    return archive.getvalue()


def pinned_zip(entry):
    raw = payload(entry)
    pins = {"size": len(raw), "sha256": hashlib.sha256(raw).hexdigest()}
    return {**entry, **pins, "urls": [{**url, **pins} for url in entry.get("urls", [])]}


def install_zips(tmp_path, store, entries):
    for entry in entries:
        archive = tmp_path / (entry["id"] + ".zip")
        archive.write_bytes(payload(entry))
        materialize(entry, archive, store, index=store.index, force=True)
