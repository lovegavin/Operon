"""SSH bootstrap without a preinstalled Python. Only owned server paths change."""
import base64
import hashlib
import gzip
import io
import json
from pathlib import Path
import re
import shlex
import tarfile
import time
import uuid

MAMBA_URL = 'https://conda.anaconda.org/conda-forge/linux-64/micromamba-2.10.0-0.tar.bz2'
# Native helpers only: Python, pip and the two Hi-C command line tools.
# Compilers are added on demand when a source build is actually required.
CONDA_PACKAGES = 'python=3.11 pip bwa=0.7.19 samtools=1.22.1'
# Shell-safe tokens: each spec must reach micromamba as its own argument.
CONDA_SPECS = ' '.join(spec for spec in CONDA_PACKAGES.split() if spec)
CONDA_MARKER = '.operonsi-conda-packages'
MAMBA_ARCHIVE_SHA = '9a97976244929bbae28fb1fae504e74a3e7e6d1932870e3a03321f01b7fbd07b'
MAMBA_SHA = '701f39c06f8e6a670a0e186c8479b9e5c0502a2f0cda6cef65d83bdd2875e8bd'
# Fixed ordinary epoch retains reproducible archives without old-timestamp warnings.
SOURCE_EPOCH = 946684800  # 2000-01-01 UTC
# Mirrors scripts/package_release.py: the shipped payload carries code and
# metadata from the operator seed, never datasets, lock files or .gitignore
# entries. Both sides must agree or a source checkout and the packaged tree
# would compute different source digests for the same application.
SEED_SUFFIXES = frozenset({'.py', '.json', '.md', '.sql', '.png', '.jpg',
                           '.jpeg', '.webp', '.gif', '.svg', '.xml', '.pdb',
                           '.txt', '.cif', '.mmcif', '.csv', '.tsv', '.yaml',
                           '.yml', '.npy', '.npz'})
SEED_NAMES = frozenset({'LICENSE', 'LICENSE.txt', 'NOTICE', 'README'})
ROUTE_SUFFIXES = frozenset({'.json', '.yaml', '.yml'})


def _seed_member(path, seed):
    """Whether the packaged operator seed carries this file."""
    if '__pycache__' in path.parts or path.suffix == '.pyc':
        return False
    if path.name in SEED_NAMES:
        return True
    suffix = path.suffix.lower()
    if suffix in SEED_SUFFIXES:
        return True
    parts = path.relative_to(seed).parts
    return bool(parts) and parts[0] == 'routes' and suffix in ROUTE_SUFFIXES


def archive_digest(data):
    """Hash the canonical tar inside an archive payload.

    The gzip container is not portable: zlib and the gzip OS byte differ between
    platforms, so two hosts would hash the same tree differently.  The tar bytes
    are canonical; plain (already decompressed) payloads hash as they are.
    """
    payload = gzip.decompress(data) if data[:2] == b'\x1f\x8b' else data
    return hashlib.sha256(payload).hexdigest()


def source_archive(root, *, include_library=True):
    """Explicit code allowlist. Never includes profiles, datasets, SSH or git files."""
    root = Path(root)
    files = [root / name for name in ('pyproject.toml', 'README.md', 'requirements-hic-linux.txt',
                                     'scripts/run.py', 'scripts/desktop_server.py') if (root / name).is_file()]
    # The managed installer builds the server library from this source tree.
    # Without it the deployment records the desktop identity but carries no
    # library and therefore no environment manifest.  Identity hashing asks for
    # the code only: walking a two gigabyte seed tree to drop it costs tens of
    # seconds on every connect, so skip the whole library scan in that case.
    named = {}
    if include_library:
        for bundle in sorted((root / 'library').glob('operonsi-library-*.zip')):
            named[bundle] = 'library/' + bundle.name
        for bundle in sorted((root / 'library/libraries').glob('*/archive.zip')):
            named[bundle] = 'library/operonsi-library-' + bundle.parent.name + '.operon-library.zip'
        files += sorted(named)
        library = root / 'library'
        files += [library / name for name in ('pyproject.toml', 'release.json', 'README.md')
                  if (library / name).is_file()]
        seed = library / 'seed'
        if seed.is_dir():
            files += [p for p in seed.rglob('*') if p.is_file()
                      and _seed_member(p, seed)]
    for directory in ('operonsi', 'operonsi_sdk', 'operonsi', 'src'):
        files += [p for p in (root / directory).rglob('*') if p.is_file()
                  and p.suffix in ('.py', '.json', '.md', '.png', '.jpg', '.jpeg', '.svg', '.webp', '.gif', '.yaml', '.yml')
                  and '__pycache__' not in p.parts]
    if not include_library:
        files = [p for p in files if p.relative_to(root).parts[0] != 'library']
    stream = io.BytesIO()
    # Sort by archive member name, not by Path: PurePath ordering folds case on
    # Windows, which would permute the tar and change the digest on that host.
    entries = sorted(((named.get(path, path.relative_to(root).as_posix()), path) for path in files),
                     key=lambda item: item[0])
    with tarfile.open(fileobj=stream, mode='w') as archive:
        for name, path in entries:
            if path.is_symlink() or not path.resolve().is_relative_to(root.resolve()):
                raise ValueError('Deployment source cannot contain symlinks outside its code root')
            data = path.read_bytes()
            member = tarfile.TarInfo(name)
            member.size = len(data); member.mode = 0o644; member.mtime = SOURCE_EPOCH
            archive.addfile(member, io.BytesIO(data))
    return gzip.compress(stream.getvalue(), mtime=0)


class Shell:
    """Small acknowledged commands work on normal SSH and numbered PTY gateways."""
    def __init__(self, connection, progress, cancel):
        self.connection, self.progress, self.cancel = connection, progress, cancel

    def run(self, command, *, timeout=None):
        from .client import RemoteError
        if self.cancel.is_set():
            raise RemoteError('环境准备已取消。', code='remote_cancelled')
        marker = 'BP_SETUP_' + uuid.uuid4().hex
        # A subshell confines cd/env/exit and redirects only this command's output.
        self.connection.channel.sendall(('( ' + command + ' ) 2>&1; printf "\\n' + marker + ' %s\\n" "$?"\n').encode())
        end = None if timeout is None else time.monotonic() + timeout
        output = []
        while end is None or time.monotonic() < end:
            if self.cancel.is_set():
                self.connection.close()
                raise RemoteError('环境准备已取消；重新连接可重试。', code='remote_cancelled')
            try:
                line = self.connection._line(time.monotonic() + 1 if end is None else min(end, time.monotonic() + 1))
            except TimeoutError:
                continue
            match = re.search(re.escape(marker) + r' (\d+)\s*$', line)
            if match:
                if int(match[1]):
                    raise RemoteError('服务器环境准备失败：\n' + '\n'.join(output[-12:]), code='remote_setup_failed')
                return '\n'.join(output)
            if line.strip():
                output.append(line[-2000:]); output = output[-80:]
                self.progress(line[-2000:])
        raise RemoteError('服务器环境准备超时；可重新连接重试。', code='remote_setup_failed')

    def upload(self, path, data):
        """Upload the file in one SFTP request, then verify its checksum."""
        from .client import RemoteError
        client = getattr(self.connection, 'client', None)
        if client is not None:
            try:
                from io import BytesIO
                self.progress('直接上传程序 %d 字节' % len(data))
                sftp = client.open_sftp()
                try:
                    sftp.putfo(BytesIO(data), path, confirm=True)
                finally:
                    sftp.close()
                self.run('printf %s ' + shlex.quote(hashlib.sha256(data).hexdigest() + '  ' + path + '\n')
                         + ' | sha256sum -c -')
                return
            except Exception as exc:
                self.progress('直接上传不可用，改用分块上传：' + str(exc)[:120])
        target = shlex.quote(path)
        encoded = base64.b64encode(data).decode()
        chunk_size = 16384
        chunks = [encoded[i:i+chunk_size] for i in range(0, len(encoded), chunk_size)]
        staging = path + '.parts-' + uuid.uuid4().hex
        self.run('mkdir -m 700 -- ' + shlex.quote(staging))
        for index, chunk in enumerate(chunks):
            self.run('printf %s ' + shlex.quote(chunk) + ' > ' + shlex.quote(staging + f'/{index:08d}'))
            if index % 100 == 0:
                self.progress(f'上传程序 {index + 1}/{len(chunks)}')
        # No recursive cleanup or executable unpack until exact content verified.
        self.run('cat ' + shlex.quote(staging) + '/* | base64 -d > ' + target +
                 ' && printf %s ' + shlex.quote(hashlib.sha256(data).hexdigest() + '  ' + path + '\n') +
                 ' | sha256sum -c - && rm -- ' + shlex.quote(staging) + '/* && rmdir -- ' + shlex.quote(staging))


def deployment_root(profile, home):
    """Deployment root that owns ``managed-v1``; explicit roots are never guessed.

    A 1.0.0 default root is ``<home>/.local/share/OperonSI``; 5.x deployments used
    the lowercase spelling.  An explicitly configured root is used as is.
    """
    configured = str(profile.get('managed_root') or '').strip().rstrip('/')
    if configured:
        return configured
    return str(home).rstrip('/') + '/.local/share/OperonSI'


def _stable_workspace(profile, user_home, base, data_root, recorded=None):
    """Workspace that belongs to the stable data root, not to a moved tree.

    5.x kept a default workspace next to the application directory and the
    desktop remembered that path verbatim. A derived default is not a user
    choice: serving it after an upgrade would start on an empty directory
    instead of the workspace already migrated under the stable data root.
    """
    configured = str(profile.get('workspace') or recorded or '').strip().rstrip('/')
    if not configured:
        return data_root + '/workspace'
    derived = {base + '/workspace', data_root + '/workspace',
               user_home + '/.local/share/operonsi/workspace'}
    if configured in derived:
        return data_root + '/workspace'
    return configured



def locate(connection, profile, progress, cancel, expected=None):
    """Read one server-owned receipt; never build/upload code or repair packages."""
    from .client import RemoteError
    from .installation import MAX_RECEIPT_BYTES, validate
    shell = Shell(connection, progress, cancel)
    progress('读取服务端安装登记')
    base = profile.get('managed_root')
    found = None
    if not base:
        home = shell.run('printf "\\nBP_HOME=%s\\n" "$HOME"')
        found = re.search(r'BP_HOME=(/[^\r\n]*)', home)
        if not found:
            raise RemoteError('无法确定服务器用户目录。', code='server_not_installed')
        base = deployment_root(profile, found[1])
    base = str(base).rstrip('/')
    managed = base + '/managed-v1'
    # 1.0.0 registers in the stable data root; the two older spellings keep a
    # 5.x server readable until the next installation upgrades it.
    receipts = [managed + '/data/installation.json', managed + '/server.json',
                base + '/server.json']
    if not profile.get('managed_root'):
        # A 5.x default deployment registered next to the lowercase root.
        receipts.append(found[1].rstrip('/') + '/.local/share/operonsi/server.json')
    q = shlex.quote
    output = shell.run('for bp_receipt in ' + ' '.join(q(path) for path in receipts)
                       + '; do if test -f "$bp_receipt"; then printf "\\nBP_SERVER_DOCUMENT\\n"; head -c '
                       + str(MAX_RECEIPT_BYTES + 1) + ' -- "$bp_receipt"'
                       + '; printf "\\nBP_SERVER_END\\n"; break; fi; done')
    if 'BP_SERVER_DOCUMENT\n' not in output:
        raise RemoteError('未找到服务端安装登记。请先选择“安装 / 升级服务端”，或登记已有安装后重连。', code='server_not_installed')
    document = output.split('BP_SERVER_DOCUMENT\n', 1)[1].rsplit('\nBP_SERVER_END', 1)[0]
    try:
        if len(document.encode('utf-8')) > MAX_RECEIPT_BYTES:
            raise ValueError('Server installation document is too large')
        value = validate(json.loads(document))
    except (ValueError, TypeError, KeyError) as exc:
        raise RemoteError('服务端安装登记无效，请重新登记或修复安装。', code='server_installation_invalid') from exc
    build = value.get('build')
    if expected is not None:
        from operonsi.build_identity import matches
        if not matches(expected, build):
            raise RemoteError('服务端代码或算子库与桌面端不一致；请安装 / 升级服务端后再连接。',
                              code='stale_build')
    progress('复用已安装的服务端；不上传程序、不安装依赖')
    return {**profile, 'app_dir': value['app_dir'], 'python': value['python'],
            'workspace': _stable_workspace(profile, found[1].rstrip('/') if found else '',
                                           base, managed + '/data', value.get('workspace')),
            'managed_root': base,
            'installation_id': value['server_id'], 'build': build}


RETIRE_SCRIPT = r"""
import glob, hashlib, json, os, shutil, signal, socket, struct, sys, tempfile, time
home = os.path.realpath(sys.argv[1])
force = len(sys.argv) > 2 and sys.argv[2] == "force"
uid = os.getuid()
socket_dir = os.path.join(tempfile.gettempdir(), f"operonsi-ssh-{uid}")
ACTIVE = {"queued", "preparing", "uploading", "running", "waiting_connection", "recovery_required"}


def args_of(pid):
    try:
        with open(f"/proc/{pid}/cmdline", "rb") as stream:
            return [os.fsdecode(value) for value in stream.read().split(b"\x00") if value]
    except OSError:
        return []


def workspace_of(args):
    for index, value in enumerate(args):
        if value == "--workspace" and index + 1 < len(args):
            return args[index + 1]
        if value.startswith("--workspace="):
            return value.split("=", 1)[1]
    return None


def request(address, payload):
    client = socket.socket(socket.AF_UNIX)
    client.settimeout(8)
    try:
        client.connect(address)
        body = json.dumps(payload, ensure_ascii=False).encode()
        client.sendall(struct.pack("!Q", len(body)) + body)
        header = b""
        while len(header) < 8:
            block = client.recv(8 - len(header))
            if not block:
                raise OSError("short response header")
            header += block
        size = struct.unpack("!Q", header)[0]
        data = b""
        while len(data) < size:
            block = client.recv(size - len(data))
            if not block:
                raise OSError("short response body")
            data += block
        return json.loads(data)
    finally:
        client.close()


def alive(pid):
    return os.path.exists(f"/proc/{pid}")


def wait_gone(pid, seconds):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if not alive(pid):
            return True
        time.sleep(.1)
    return not alive(pid)


def kill(pid, sig):
    try:
        os.killpg(os.getpgid(pid), sig)
    except OSError:
        try:
            os.kill(pid, sig)
        except OSError:
            pass


def cancel(address, pid, workspace, forced):
    try:
        history = request(address, {"id": os.urandom(8).hex(), "method": "history", "params": {}})
        jobs = history.get("value") or []
        for job in jobs if isinstance(jobs, list) else []:
            if isinstance(job, dict) and job.get("status") in ACTIVE and job.get("id"):
                try:
                    request(address, {"id": os.urandom(8).hex(), "method": "cancel",
                                      "params": {"job_id": job["id"]}})
                except OSError:
                    pass
        time.sleep(.4)
        response = request(address, {"id": os.urandom(8).hex(), "method": "retire_if_idle", "params": {}})
        value = response.get("value") or {}
        return bool(response.get("ok") and value.get("retired"))
    except OSError:
        return False


retired, forced, blocked, skipped, pools = [], [], [], [], []


def pool_pids():
    # Every shared pool belonging to this home, recorded or not.
    found = {}
    for family in (".operonsi", ".biopipe"):
        pattern = os.path.join(home, family, "admission", "*", "managed-pool", "instance.json")
        for path in glob.glob(pattern):
            try:
                record = json.loads(open(path, encoding="utf-8").read())
                pid = int(record.get("pid") or 0)
            except (OSError, ValueError, TypeError):
                pid = 0
            found[pid] = path
    for entry in os.listdir("/proc"):
        if not entry.isdigit():
            continue
        pid = int(entry)
        if pid == os.getpid():
            continue
        joined = " ".join(args_of(pid))
        if "operonsi.managed_pool" not in joined and "biopipe.managed_pool" not in joined:
            continue
        if home not in joined:
            continue
        found.setdefault(pid, None)
    return found


# The pool outlives the daemon, so stop it before the code it serves is replaced.
for pid, record in pool_pids().items():
    pool_dir = os.path.dirname(record) if record else None
    if not pid or pid == os.getpid():
        if pool_dir:
            shutil.rmtree(pool_dir, ignore_errors=True)
        continue
    if not alive(pid):
        if pool_dir:
            shutil.rmtree(pool_dir, ignore_errors=True)
        skipped.append({"pid": pid, "reason": "pool record without a process"})
        continue
    if not force:
        skipped.append({"pid": pid, "reason": "shared pool is running; stop it first or use force"})
        continue
    kill(pid, signal.SIGTERM)
    if wait_gone(pid, 6) or (kill(pid, signal.SIGKILL) or wait_gone(pid, 3)):
        pools.append({"pid": pid, "record": record})
        if pool_dir:
            shutil.rmtree(pool_dir, ignore_errors=True)
    else:
        blocked.append({"pid": pid, "reason": "shared pool did not exit"})
for entry in os.listdir("/proc"):
    if not entry.isdigit() or int(entry) == os.getpid():
        continue
    pid = int(entry)
    args = args_of(pid)
    joined = " ".join(args)
    if "operonsi.remote.server" not in joined and "biopipe.remote.server" not in joined:
        continue
    workspace = workspace_of(args)
    if not workspace:
        skipped.append({"pid": pid, "reason": "workspace missing"})
        continue
    try:
        cwd = os.path.realpath(f"/proc/{pid}/cwd")
    except OSError:
        continue
    if not (cwd == home or cwd.startswith(home + os.sep)):
        continue
    address = os.path.join(socket_dir, hashlib.sha256(os.path.realpath(workspace).encode()).hexdigest()[:24] + ".sock")
    if not os.path.exists(address):
        if not force:
            skipped.append({"pid": pid, "workspace": workspace, "reason": "socket missing"})
            continue
        kill(pid, signal.SIGTERM)
        if wait_gone(pid, 5) or (kill(pid, signal.SIGKILL) or wait_gone(pid, 3)):
            forced.append({"pid": pid, "workspace": workspace, "reason": "no control socket"})
        else:
            blocked.append({"pid": pid, "workspace": workspace, "reason": "server did not exit"})
        continue
    try:
        response = request(address, {"id": os.urandom(8).hex(), "method": "retire_if_idle", "params": {}})
    except OSError as exc:
        if not force:
            blocked.append({"pid": pid, "workspace": workspace, "reason": f"control socket: {exc}"})
            continue
        response = {"ok": False, "value": {"reason": f"control socket: {exc}"}}
    value = response.get("value") or {}
    if response.get("ok") and value.get("retired"):
        retired.append({"pid": pid, "workspace": workspace})
        continue
    if not force:
        blocked.append({"pid": pid, "workspace": workspace,
                        "reason": response.get("error") or value.get("reason") or "retire refused"})
        continue
    if cancel(address, pid, workspace, forced):
        retired.append({"pid": pid, "workspace": workspace, "reason": "tasks cancelled"})
        continue
    kill(pid, signal.SIGTERM)
    if wait_gone(pid, 6) or (kill(pid, signal.SIGKILL) or wait_gone(pid, 3)):
        forced.append({"pid": pid, "workspace": workspace, "reason": "force-cancelled"})
    else:
        blocked.append({"pid": pid, "workspace": workspace, "reason": "server did not exit"})
print("BP_RETIRE_RESULT " + json.dumps({"retired": retired, "forced": forced, "blocked": blocked,
                                         "skipped": skipped, "pools": pools},
                                         ensure_ascii=False, separators=(",", ":")))
"""


def _retire_old_servers(shell, home, progress, force=False):
    """Stop idle daemons before immutable replacement; active work blocks the upgrade."""
    from .client import RemoteError
    q = shlex.quote
    path = home + '/.operonsi-retire-' + uuid.uuid4().hex + '.py'
    shell.upload(path, RETIRE_SCRIPT.encode())
    try:
        output = shell.run(
            'if command -v python3 >/dev/null 2>&1; then python3 ' + q(path) + ' ' + q(home) + (' force' if force else '') +
            '; else printf "BP_RETIRE_RESULT {\"retired\":[],\"forced\":[],\"blocked\":[],\"skipped\":[],\"pools\":[]}\n"; fi',
            timeout=90)
    except RemoteError as exc:
        raise RemoteError('无法检查旧版服务端；为避免覆盖运行中的任务，升级已停止。\n' + str(exc),
                          code='remote_upgrade_blocked') from exc
    finally:
        try:
            shell.run('rm -f -- ' + q(path))
        except RemoteError:
            pass
    marker = 'BP_RETIRE_RESULT '
    start = output.rfind(marker)
    if start < 0:
        raise RemoteError('旧版服务端状态无法确认；升级已停止，未修改任何文件。', code='remote_upgrade_blocked')
    tail = output[start + len(marker):].lstrip()
    try:
        # The JSON may span several lines when the shell wrapper relays it, so
        # decode it as a stream instead of matching up to the first newline.
        result, _end = json.JSONDecoder().raw_decode(tail)
    except ValueError:
        # The shell wrapper can drop the JSON quotes while it relays the marker;
        # the payload is still unambiguous, so quote bare keys and parse again.
        repaired = re.sub(r'([{,])\s*([A-Za-z_][A-Za-z0-9_]*)\s*:', r'\1"\2":', tail, count=64)
        try:
            result, _end = json.JSONDecoder().raw_decode(repaired)
        except ValueError as exc:
            raise RemoteError('旧版服务端状态无效；升级已停止，未修改任何文件。', code='remote_upgrade_blocked') from exc
    if not isinstance(result, dict):
        raise RemoteError('旧版服务端状态无效；升级已停止，未修改任何文件。', code='remote_upgrade_blocked')
    blocked = result.get('blocked') or []
    if blocked:
        detail = '; '.join(f"PID {item.get('pid')}: {item.get('reason')}" for item in blocked[:4])
        message = ('强制升级未能停止旧版服务端。' if force else
                   '旧版服务端仍有任务或无法安全停止，升级已取消。请等待任务结束后重试。')
        raise RemoteError(message + detail, code='remote_upgrade_blocked')
    if result.get('retired'):
        progress('已释放 %d 个旧版服务端' % len(result['retired']))
    if result.get('forced'):
        progress('已强制停止 %d 个旧版服务端' % len(result['forced']))
    if result.get('pools'):
        progress('已关闭 %d 个旧版共享池' % len(result['pools']))
    skipped = result.get('skipped') or []
    if any('shared pool is running' in str(item.get('reason', '')) for item in skipped):
        progress('共享池仍在运行；下一次提交会按新版本重新启动它')


CLEANUP_SCRIPT = r"""
import os, shutil, sys

managed, code, log = sys.argv[1:4]
keep = {os.path.basename(code), os.path.basename(log), "current"} | set(sys.argv[4:])
failed = []
for name in os.listdir(managed):
    if name in keep or name == "data":
        continue
    if not name.startswith(("code-", "env-", "source-", "install-", "retire-", "setup-")):
        continue
    target = os.path.join(managed, name)
    try:
        if os.path.isdir(target) and not os.path.islink(target):
            shutil.rmtree(target)
        else:
            os.unlink(target)
    except OSError as exc:
        failed.append(name + ":" + str(exc)[:160])
if failed:
    print("BP_CLEANUP_PARTIAL " + " | ".join(failed))
else:
    print("BP_CLEANUP_OK")
"""


def application_root() -> Path:
    """Locate the shipped application tree, never the interpreter's site-packages.

    The desktop runtime imports `operonsi` from
    `runtime/python/Lib/site-packages`, so `Path(__file__).parents[2]` points at
    site-packages when the package is imported there. `code_root()` already
    knows how to find the version directory that holds `operonsi` and `src/task`.
    """
    try:
        from operonsi.environments import code_root
        return Path(code_root())
    except Exception:  # noqa: BLE001 - installed trees keep no source checkout
        pass
    # Installed builds ship the package inside runtime/python/Lib/site-packages
    # while the application tree (runtime + library) sits two levels up from
    # ``operonsi/__init__.py``'s package parent's parent.  Walk upwards for the
    # installation root so this helper never answers site-packages: the desktop
    # hashes that root at connect time and the installer must hash the same one.
    for parent in Path(__file__).resolve().parents:
        if (parent / 'library' / 'registry.json').is_file() and (parent / 'runtime').is_dir():
            return parent
    return Path(__file__).resolve().parents[2]


def provision(connection, profile, progress, cancel, root=None, expected=None, force=False):
    from .client import RemoteError
    shell = Shell(connection, progress, cancel)
    progress('检查服务器系统与部署目录')
    probe = shell.run('printf "\\nBP_SYSTEM=%s\\nBP_ARCH=%s\\nBP_HOME=%s\\n" "$(uname -s)" "$(uname -m)" "$HOME"; for bp_tool in bash tar base64 sha256sum flock tee; do command -v "$bp_tool" || exit 1; done')
    if not re.search(r'BP_SYSTEM=Linux\s*(?:\n|$)', probe) or not re.search(r'BP_ARCH=x86_64\s*(?:\n|$)', probe):
        raise RemoteError('自动部署目前支持 Linux x86_64；其他系统请使用已有环境。')
    home = re.search(r'BP_HOME=(/[^\r\n]*)', probe)
    if not home:
        raise RemoteError('无法确定服务器用户目录。')
    user_home = home[1].rstrip('/')
    base = deployment_root(profile, user_home)
    q = shlex.quote
    managed = base + '/managed-v1'
    data_root = managed + '/data'
    legacy_base = user_home + '/.local/share/operonsi'
    legacy_managed = legacy_base + '/managed-v1'
    # Release old daemons before touching the layout: an upgrade blocked by
    # active work must leave the previous deployment exactly as it was.
    _retire_old_servers(shell, user_home, progress, force=force)
    shell.run('umask 077; mkdir -p -- ' + q(base) + '; test -w ' + q(base))
    if not profile.get('managed_root'):
        # Adopt the owned 5.x namespace in place: the downloaded environments
        # and tool caches keep working instead of being copied or deleted.
        shell.run('umask 077; if test -d ' + q(legacy_managed) + ' && test ! -e '
                  + q(managed) + '; then mv -- ' + q(legacy_managed) + ' ' + q(base) + '/; fi')
    # Own only a dedicated namespace, never an existing arbitrary installation.
    shell.run('umask 077; mkdir -p -- ' + q(managed) + ' ' + q(data_root) + ' '
              + q(data_root + '/library') + ' ' + q(data_root + '/environments') + ' '
              + q(data_root + '/logs'))
    # Adopt the workspace before new code is published. Merge into a stable
    # workspace that already exists instead of dropping a source tree.
    workspace = _stable_workspace(profile, user_home, base, data_root)
    stable_workspace = q(data_root + '/workspace')
    for source in (base + '/workspace', legacy_base + '/workspace'):
        if source == data_root + '/workspace':
            continue
        if source == legacy_base + '/workspace' and profile.get('managed_root'):
            continue
        shell.run('umask 077; if test -d ' + q(source) + '; then '
                  + 'if test -z "$(ls -A ' + stable_workspace + ' 2>/dev/null)"; then '
                  + 'rmdir -- ' + stable_workspace + ' 2>/dev/null || true; '
                  + 'mv -- ' + q(source) + ' ' + q(data_root + '/') + '; else '
                  + 'cp -a -n -- ' + q(source) + '/. ' + stable_workspace + '/; fi; fi')
    shell.run('umask 077; mkdir -p -- ' + stable_workspace)
    # 5.x isolated operator environments lived inside the replaceable runtime
    # tree; move them into the stable root before cleanup deletes that tree.
    adopt = 'umask 077; for bp_source in '
    adopt += ' '.join(q(root) + '/env-*/external/*' for root in (
        [legacy_managed] if not profile.get('managed_root') else []) + [managed])
    adopt += '; do test -d "$bp_source" || continue; bp_name=${bp_source##*/}; '
    adopt += 'if test -e ' + q(data_root + '/environments/') + '"$bp_name"; then continue; fi; '
    adopt += 'mv -- "$bp_source" ' + q(data_root + '/environments/') + ' || true; done'
    shell.run(adopt)
    data = source_archive(root or application_root())
    digest = archive_digest(data)
    from operonsi.build_identity import build_identity, source_digest
    # The uploaded archive may carry the bundled library while the published
    # identity stays the application digest; using the full archive digest here
    # can never match the connect-time expectation (build_changed).
    identity = build_identity(root or application_root(),
                              source_sha256=source_digest(root or application_root()))
    if expected is not None and expected.get('build_id') != identity['build_id']:
        progress('本地程序在连接后发生变化：连接时 build=%s，当前 build=%s；'
                 '未上传任何文件，服务器保留原版本。' % (expected.get('build_id'), identity['build_id']))
        raise RemoteError('本地程序在准备期间发生变化，请重试。', code='build_changed')
    code = managed + '/code-' + digest[:20]
    archive = managed + '/source-' + digest[:20] + '.tar.gz'
    log = managed + '/setup-' + digest[:20] + '.log'
    progress('服务端安装日志：' + log)
    shell.run('umask 077; printf "\\n%s\\n" ' + q('OperonSI deployment ' + digest) + ' >> ' + q(log))
    present = shell.run('if test -f ' + q(code + '/.source-sha') + '; then cat ' + q(code + '/.source-sha') + '; fi')
    if digest not in present:
        progress('上传与桌面端匹配的 OperonSI 程序')
        shell.upload(archive, data)
        # Concurrent publishers serialize extraction; published code stays immutable.
        extract = ('flock ' + q(managed + '/publish.lock') + ' bash -c ' + q(
            'set -eu; mkdir -p -- ' + q(code) + '; tar -xzf ' + q(archive) + ' -C ' + q(code) +
            '; printf %s ' + q(digest) + ' > ' + q(code + '/.source-sha')))
        shell.run('bash -o pipefail -c ' + q(extract + ' 2>&1 | tee -a ' + q(log)))
    env = data_root + '/environments/managed'
    python = env + '/bin/python'
    workspace = _stable_workspace(profile, user_home, base, data_root)
    installer = code + '/operonsi/remote/install_linux.py'
    # micromamba is static: the server does not need Python, Conda, sudo or a compiler.
    # Some package post-link hooks require the executable basename `micromamba`.
    mamba = managed + '/tools/micromamba-2.10.0/bin/micromamba'
    install = f'''set -eu
umask 077
unset CONDA_PREFIX CONDA_DEFAULT_ENV CONDA_SHLVL CONDA_PROMPT_MODIFIER CONDA_EXE CONDA_PYTHON_EXE MAMBA_EXE MAMBA_ROOT_PREFIX _CE_CONDA _CE_M
mkdir -p -- {q(mamba.rsplit('/', 1)[0])}
if ! printf '%s  %s\\n' {q(MAMBA_SHA)} {q(mamba)} | sha256sum -c - >/dev/null 2>&1; then
  echo 'Downloading the verified environment manager'
  if command -v curl >/dev/null; then
    for bp_attempt in 1 2 3; do
      curl --fail --location --continue-at - --connect-timeout 30 --max-time 600 --silent --show-error {q(MAMBA_URL)} -o {q(mamba + '.download')} && break
      echo "Download interrupted; resuming attempt $bp_attempt"
    done
  elif command -v wget >/dev/null; then wget --continue --timeout=30 --tries=3 -O {q(mamba + '.download')} {q(MAMBA_URL)};
  else echo 'Install curl or wget to download the managed runtime'; exit 1; fi
  printf '%s  %s\\n' {q(MAMBA_ARCHIVE_SHA)} {q(mamba + '.download')} | sha256sum -c -
  tar -xOjf {q(mamba + '.download')} bin/micromamba > {q(mamba + '.new')}
  printf '%s  %s\\n' {q(MAMBA_SHA)} {q(mamba + '.new')} | sha256sum -c -
  chmod 700 {q(mamba + '.new')}; mv -- {q(mamba + '.new')} {q(mamba)}
fi
export MAMBA_ROOT_PREFIX={q(managed + '/mamba-cache')}
if ! test -f {q(env + '/operonsi-ready.json')} || ! test -x {q(env + '/bin/bwa')} || ! test -x {q(env + '/bin/samtools')} || test "$(cat {q(env + '/.operonsi-conda-packages')} 2>/dev/null)" != {q(CONDA_SPECS)}; then
  echo 'Preparing Python and native Hi-C dependencies'
  bp_action=create; bp_repair=''
  if test -d {q(env + '/conda-meta')}; then
    bp_action=install
    if ! test -x {q(env + '/bin/bwa')} || ! test -x {q(env + '/bin/samtools')} || ! test -x {q(python)}; then bp_repair=--force-reinstall; fi
  fi
  {q(mamba)} --no-rc "$bp_action" $bp_repair -y -p {q(env)} --override-channels -c https://conda.anaconda.org/conda-forge -c https://conda.anaconda.org/bioconda --strict-channel-priority {CONDA_SPECS}
  printf '%s' {q(CONDA_SPECS)} > {q(env + '/.operonsi-conda-packages')}
fi
export PATH={q(env + '/bin')}:"$PATH"
export PYTHONNOUSERSITE=1
unset PYTHONPATH PYTHONHOME
export OPERONSI_MAMBA={q(mamba)}
OPERONSI_PROVISION_SEED_IDENTITY=1 {q(python)} -I {q(installer)} --code {q(code)} --digest {q(digest)} --workspace {q(workspace)} --data {q(data_root)} --build {q(json.dumps(identity, separators=(",", ":")))}
'''
    # Redirect noisy resolver output on the server, but show bounded live lines.
    # The lock prevents two desktops from mutating the same target environment.
    # The installer runs detached with its own session: a dropped SSH channel
    # must not interrupt a ten minute setup. A digest-bound completion marker
    # lets a retry resume (the environment keeps whatever already succeeded).
    script = managed + '/install-' + uuid.uuid4().hex + '.sh'
    shell.upload(script, install.encode())
    progress('检查并补齐 Python、OperonSI 与 Hi-C 依赖（首次可能需要数分钟）')
    marker = managed + '/install-' + digest[:20] + '.done'
    detached = ('umask 077; rm -f ' + q(marker) + '; setsid nohup bash -c ' +
                q('flock ' + q(managed + '/environment.lock') + ' bash ' + q(script) +
                  ' >> ' + q(log) + ' 2>&1; echo $? > ' + q(marker)) +
                ' >/dev/null 2>&1 < /dev/null & printf "\\nBP_DETACHED=%s\\n" "$!"')
    try:
        shell.run(detached)
    except RemoteError as exc:
        raise RemoteError(str(exc) + '\n完整安装日志：' + log, code=exc.code) from exc
    progress('安装在服务端独立运行；连接中断不会中止，重新执行安装即可继续')
    status = None
    disconnected = ('SSH 连接中断；安装已在服务端独立运行。重新连接后再次执行“安装 / 升级服务端”即可完成登记。'
                    '\n完整安装日志：' + log)
    while status is None:
        if cancel.is_set():
            raise RemoteError('环境准备已取消；服务端安装会继续完成，重新执行安装可继续。', code='remote_cancelled')
        try:
            answer = shell.run('if test -s ' + q(marker) + '; then printf "BP_DONE="; cat ' + q(marker) + '; fi')
        except RemoteError as exc:
            if exc.code == 'remote_disconnected':
                raise RemoteError(disconnected, code='remote_disconnected') from exc
            raise
        found = re.search(r'BP_DONE=(\d+)', answer)
        if found:
            status = int(found[1])
            break
        try:
            line = shell.run('tail -n 1 ' + q(log) + ' 2>/dev/null')
        except RemoteError as exc:
            if exc.code == 'remote_disconnected':
                raise RemoteError(disconnected, code='remote_disconnected') from exc
            raise
        if line.strip():
            progress(line.strip()[-2000:])
        time.sleep(3)
    if status:
        detail = shell.run('tail -n 12 ' + q(log) + ' 2>/dev/null')
        raise RemoteError('服务器环境准备失败：\n' + detail + '\n完整安装日志：' + log, code='remote_setup_failed')
    # Publish a stable, server-owned entry point only after successful setup.
    # Other desktop versions read this document without uploading their code.
    previous_target = ''
    try:
        previous_target = shell.run('readlink -- ' + q(managed + '/current')
                                    + ' 2>/dev/null || true').strip()
    except RemoteError:
        previous_target = ''
    shell.run(q(python) + ' -I -m operonsi.remote.installation register --base ' + q(data_root)
              + ' --app-dir ' + q(code) + ' --workspace ' + q(workspace)
              + ' --source-sha256 ' + q(digest)
              + ' --build ' + q(json.dumps(identity, separators=(',', ':'))))
    # Point the stable entry at the new immutable tree only after its receipt
    # exists; the previous target keeps running until this atomic rename.
    shell.run('ln -sfn -- ' + q('code-' + digest[:20]) + ' ' + q(managed + '/current.new')
              + ' && mv -Tf -- ' + q(managed + '/current.new') + ' ' + q(managed + '/current'))

    progress('清理旧的程序与运行环境')
    cleanup = managed + '/cleanup-' + uuid.uuid4().hex + '.py'
    shell.upload(cleanup, CLEANUP_SCRIPT.encode())
    try:
        keep = previous_target.rsplit('/', 1)[-1]
        shell.run(q(python) + ' -I ' + q(cleanup) + ' ' + q(managed) + ' ' + q(code) + ' ' + q(log)
                  + ((' ' + q(keep)) if keep.startswith('code-') else ''), timeout=None)
    finally:
        try:
            shell.run('rm -f -- ' + q(cleanup))
        except RemoteError:
            pass
    progress('环境就绪，正在连接运行服务')
    return {**profile, 'python': python, 'app_dir': code, 'workspace': workspace, 'data_root': data_root,
            'setup_log': log, 'managed_root': base, 'build': identity}
