"""Mirror a remote task ``results/`` tree into the local workspace.

The desktop owns the SSH credentials, so it can copy plain files directly
instead of asking the remote service to stream every artefact through the
job API.  The mirror is incremental: a file is transferred only when it is
missing locally or its size differs, and ``work/`` scratch data is skipped.
"""

from __future__ import annotations

import os
import posixpath
import stat
import threading
from pathlib import Path

import paramiko


def _connect(profile: dict):
    client = paramiko.SSHClient()
    client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    options = {
        'hostname': profile['host'],
        'port': int(profile.get('port') or 22),
        'username': profile['username'],
        'timeout': 30,
        'banner_timeout': 30,
        'auth_timeout': 30,
    }
    if profile.get('auth', 'key') == 'key' and profile.get('key_path'):
        options['key_filename'] = os.path.expanduser(profile['key_path'])
    elif profile.get('password'):
        options['password'] = profile['password']
    client.connect(**options)
    return client


def mirror_tree(profile: dict, remote_root: str, local_root: Path, skip=('work',)) -> dict:
    """Copy ``remote_root`` into ``local_root``; returns a small report."""
    remote_root = remote_root.rstrip('/')
    local_root = Path(local_root)
    local_root.mkdir(parents=True, exist_ok=True)
    client = _connect(profile)
    copied = skipped = failed = 0
    total = 0
    try:
        sftp = client.open_sftp()
        stack = ['']
        while stack:
            rel = stack.pop()
            remote_dir = posixpath.join(remote_root, rel) if rel else remote_root
            try:
                entries = sftp.listdir_attr(remote_dir)
            except IOError:
                continue
            for entry in entries:
                name = entry.filename
                child = posixpath.join(rel, name) if rel else name
                if rel == '' and name in skip:
                    skipped += 1
                    continue
                if stat.S_ISDIR(entry.st_mode):
                    stack.append(child)
                    continue
                target = local_root / child
                if target.is_file() and target.stat().st_size == entry.st_size:
                    skipped += 1
                    continue
                target.parent.mkdir(parents=True, exist_ok=True)
                partial = target.with_name(target.name + '.operonsi-part')
                try:
                    sftp.get(posixpath.join(remote_root, child), str(partial))
                    os.replace(partial, target)
                    copied += 1
                    total += entry.st_size
                except Exception:
                    failed += 1
                    try:
                        partial.unlink()
                    except OSError:
                        pass
    finally:
        client.close()
    return {'copied': copied, 'skipped': skipped, 'failed': failed, 'bytes': total}


def mirror_async(profile: dict, remote_root: str, local_root: Path, report=None) -> threading.Thread:
    def run():
        try:
            value = mirror_tree(profile, remote_root, local_root)
            if report:
                report(value)
        except Exception as exc:  # noqa: BLE001 - a mirror failure must not fail the job
            if report:
                report({'error': str(exc)})
    thread = threading.Thread(target=run, name='operonsi-mirror', daemon=True)
    thread.start()
    return thread
