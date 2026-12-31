"""Prepare Studio releases and switch the running gateway in place (docs/protocol/identity.md)."""

from __future__ import annotations

import asyncio
import contextlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import uuid

from . import github_release as gh, studio_bootstrap as boot, studio_package as packages
from . import updates, version
from .engine.fs import atomic_json, try_file_lease
from .paths import data_dir, secrets_dir
from .studio_worker import StudioWorker


def official_client():
    client = gh.Client()
    client.token = ""  # Public Studio releases need no account or repository credentials.
    return client


def _failure(error):
    if isinstance(error, updates.UnsupportedPlatform):
        return "unsupported_platform"
    if isinstance(error, updates.JobsRunning):
        return "jobs_running"
    if isinstance(error, gh.DigestMismatch):
        return "digest_mismatch"
    if isinstance(error, (gh.Offline, gh.RateLimited)):
        return error.code
    if isinstance(error, gh.NotFound):
        return "no_release"
    if isinstance(error, gh.GitHubError):
        return "repository_error"
    if isinstance(error, (OSError, subprocess.SubprocessError)):
        return "installation_error"
    return "unverified_release"


def _match(expected, observed):
    if (expected.asset.sha256, expected.asset.size_bytes) != (observed.asset.sha256, observed.asset.size_bytes):
        raise gh.DigestMismatch("Studio package content changed")
    if (expected.product, expected.build) != (observed.product, observed.build):
        raise updates.UpdateError("Studio package identity changed")


class StudioUpdate:
    def __init__(self, root):
        self.root = root
        self.folder = boot.installation()
        self.selected = Path(sys.prefix).resolve().parent
        self.product, self.build = version.PRODUCT, version.build_int()
        self.config = self.listener_pid = self.compute_service = None
        self.lock = threading.RLock()
        self.queue_stop = threading.Event()
        self.queue_enabled = threading.Event()
        self.queue_enabled.set()
        self.worker = self.forward_package = None
        self.draining = set()
        self.pending = None
        self.package = self.temporary = self.actor = self.origin = self.verify_origin = None
        self.state = {"state": "idle"}

    def attach(self, arguments, endpoint, token):
        if (self.folder and self.root == self.folder / "workspace"
                and data_dir(self.root) == self.root / "data"
                and secrets_dir(self.root) == self.root / "secrets"
                and not os.environ.get("OPERONSI_BUILD")):
            self.config = dict(endpoint=endpoint, token=token, root=str(self.root), compute_service=self.compute_service,
                               releases=str(arguments.releases) if arguments.releases else None)
            self.listener_pid = os.getpid()

    def status(self, actor=None):
        with self.lock:
            result = dict(self.state, installed=self.product, build=self.build,
                          in_place=bool(self.config), releases=packages.RELEASES + "/latest")
            if not updates.updates_enabled():
                return dict(result, state="disabled", in_place=False)
            if self.actor is not None and self.actor != actor and result["state"] in (
                    "available", "uploading", "verifying", "switching"):
                return dict(in_place=False, state="another_account", installed=self.product, build=self.build)
            if self.folder and result["state"] == "idle":
                try:
                    path = self.folder / boot.UPDATES / "result.json"
                    if boot.plain(path.parent) and boot.plain(path) and path.stat().st_size <= 1024:
                        saved = json.loads(path.read_bytes())
                        if (saved["state"] in ("updated", "rolled_back") and saved["build"] == self.build
                                and saved.get("installed") == self.product):
                            result.update(state=saved["state"], tag=saved["tag"])
                except (OSError, TypeError, KeyError, ValueError):
                    pass
            return result

    def _set(self, state, **fields):
        with self.lock:
            self.state = dict(state=state, **fields)

    def _ready(self):
        if not updates.updates_enabled():
            raise updates.UpdatesDisabled("Update checks are disabled")
        if self.state["state"] in ("checking", "uploading", "downloading", "verifying", "switching"):
            raise updates.UpdateError("An update is already in progress")

    def _discard(self):
        self.package = self.actor = self.origin = self.verify_origin = None
        if self.temporary:
            self.temporary.cleanup()
            self.temporary = None

    def _begin(self, actor, state, **fields):
        with self.lock:
            self._ready()
            self._discard()
            self.actor = actor
            self._set(state, **fields)

    def _background(self, function, *args):
        def run():
            try:
                function(*args)
            except Exception as error:
                with self.lock:
                    self._discard()
                    fields = {}
                    if isinstance(error, gh.RateLimited) and error.reset_at is not None:
                        if 0 < error.reset_at < 100_000_000_000:
                            fields["retry_at"] = int(error.reset_at)
                    self._set(_failure(error), **fields)

        self.pending = asyncio.create_task(asyncio.to_thread(run))

    def check(self, actor):
        raise updates.UpdateError("Select a shared root package")

    async def upload(self, actor, name, digest, length, chunks, *, origin, verify_origin):
        if (not isinstance(origin, str) or not origin.startswith("@root/root-packages/")
                or origin.rsplit("/", 1)[-1] != name or not callable(verify_origin)):
            raise updates.UpdateError("Select a shared root package")
        self._begin(actor, "uploading", received=0, bytes=length)
        try:
            product = packages.check_archive_name(name, installed=self.product)
            if version.release_stamp(product) <= version.release_stamp(self.product):
                self._set("current", latest=product)
                return self.status(actor)
            if digest and not re.fullmatch("[0-9a-f]{64}", digest):
                raise gh.DigestMismatch("Invalid checksum")
            self.temporary = tempfile.TemporaryDirectory(prefix="operonsi-import-", ignore_cleanup_errors=True)
            archive = Path(self.temporary.name) / name
            size = 0
            with archive.open("xb") as output:
                async for chunk in chunks:
                    size += len(chunk)
                    if size > packages.MAX_DOWNLOAD:
                        raise updates.UpdateError("Portable archive too large")
                    if chunk:
                        await asyncio.to_thread(output.write, chunk)
                        self._set("uploading", received=size, bytes=length)
            if not size or (length is not None and size != length):
                raise gh.DigestMismatch("Truncated upload")
            self._set("verifying", latest=product)
            self.origin, self.verify_origin = origin, verify_origin
            self._background(self._inspect, archive, digest)
        except BaseException as error:
            self._discard()
            self._set(_failure(error))
            if not isinstance(error, (updates.UpdateError, gh.DigestMismatch, OSError)):
                raise
        return self.status(actor)

    def _inspect(self, archive, digest):
        package = packages.inspect_local(archive, archive.name, digest)
        self.verify_origin(package.asset.sha256)
        with self.lock:
            if not package.newer(self.product) or not updates.updates_enabled():
                raise updates.UpdateError("No longer eligible")
            self.package = package
            self._set("available", **package.confirmation(), latest=package.product, latest_build=package.build,
                      bytes=package.asset.size_bytes, filename=archive.name,
                      origin=self.origin, source="shared", checksum_supplied=bool(digest))

    def install(self, confirmation, actor, authorized):
        with self.lock:
            self._ready()
            package = self.package
            if (not self.config or self.state["state"] != "available" or not package
                    or actor != self.actor or not package.newer(self.product)
                    or not self.origin or not self.verify_origin or confirmation != package.confirmation()
                    or not authorized()):
                raise updates.UpdateError("Check and confirm your available Studio release first")
            self._set("switching", tag=package.tag)
            self.pending = asyncio.create_task(self._stage(package, authorized))
            return self.status(actor)

    def _prepare(self, directory, package):
        archive = Path(self.temporary.name) / package.asset.name
        staged = directory / "staged"
        _match(package, packages.inspect_archive(archive, staged))
        packages.verify(staged, package)
        return staged

    async def _stage(self, package, authorized):
        directory = self.folder / boot.UPDATES
        target = candidate = None
        started = False
        try:
            directory.mkdir(mode=0o700, exist_ok=True)
            path = directory / "update.lock"
            if not boot.plain(directory) or (os.path.lexists(path) and not boot.plain(path)):
                raise updates.UpdateError("Invalid update directory")
            with try_file_lease(path) as acquired:
                if not acquired:
                    raise updates.JobsRunning("Another update is running")

                def recheck():
                    self.verify_origin(package.asset.sha256)
                    if (not updates.updates_enabled() or not authorized() or not package.newer(self.product)
                            or boot.active(self.folder) != self.selected):
                        raise updates.UpdateError("Update no longer authorized")

                await asyncio.to_thread(recheck)
                staging = tempfile.TemporaryDirectory(dir=directory, ignore_cleanup_errors=True)
                try:
                    staged = await asyncio.to_thread(self._prepare, Path(staging.name), package)
                    target = directory / ("release-" + uuid.uuid4().hex[:16])
                    staged.rename(target)
                finally:
                    await asyncio.to_thread(staging.cleanup)
                started = True
                candidate = await StudioWorker.start(target, self.config, package)
                candidate.package_controller = self
                await asyncio.to_thread(recheck)
                if candidate.process.poll() is not None:
                    raise updates.UpdateError("Candidate did not stay running")
                await asyncio.to_thread(atomic_json, directory / boot.ACTIVE, {"directory": target.name})
                try:
                    await candidate.control("activate")
                except Exception:
                    if self.selected == self.folder:
                        (directory / boot.ACTIVE).unlink()
                    else:
                        atomic_json(directory / boot.ACTIVE, {"directory": self.selected.name})
                    raise

                # All dispatch decisions run on the listener's event loop. Existing calls keep
                # their reference to the previous app. The queue's OS lease spans a whole job.
                previous, self.worker = self.worker, candidate
                self.product, self.build, self.selected = package.product, package.build, target
                self.queue_stop.set()
                if previous:
                    drain = asyncio.create_task(previous.drain())
                    self.draining.add(drain)
                    drain.add_done_callback(self.draining.discard)
                result = "updated"
        except Exception as error:
            result = "rolled_back" if started else _failure(error)
            if candidate:
                await candidate.drain()
            if target and target != self.selected:
                await asyncio.to_thread(shutil.rmtree, target, ignore_errors=True)
        finally:
            await asyncio.to_thread(self._discard)
        if result in ("updated", "rolled_back"):
            with contextlib.suppress(OSError):
                await asyncio.to_thread(atomic_json, directory / "result.json",
                                        dict(state=result, tag=package.tag, installed=self.product, build=self.build))
        self._set(result, tag=package.tag)

    async def close(self):
        if self.pending:
            await self.pending
        if self.worker:
            await self.worker.drain()
        await asyncio.gather(*tuple(self.draining))
        self._discard()


class StudioRouter:
    """Keep the authenticated update surface and the original listener alive across releases."""

    def __init__(self, app, controller):
        self.app, self.controller = app, controller

    async def __call__(self, scope, receive, send):
        worker = self.controller.worker
        path = scope.get("path", "")
        if (worker and scope["type"] == "http" and not path.startswith("/api/studio/update")
                and not (path.rstrip("/") == "/mcp" and self.controller.config["token"])):
            return await worker(scope, receive, send)
        return await self.app(scope, receive, send)
