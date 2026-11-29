"""The app under test: uploaded APKs, installing them and stopping them."""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
import hashlib
import logging
import os
from pathlib import Path, PurePosixPath
import re
import subprocess
import time
from typing import Any, AsyncIterator
import uuid
import zipfile

from artemis.config import DB_PATH
from artemis.runtime import DeviceExecutionLock
from artemis.runtime.adb_endpoint import current_adb_endpoint
from artemis.toolchain import find_adb
from artemis.utils.subprocess_utils import hidden_process_kwargs

try:
    from admin_console.database.repositories.testplan_repository import (
        TestPlanError,
        testplan_repo,
    )
except ImportError:
    from apps.admin_console.database.repositories.testplan_repository import (
        TestPlanError,
        testplan_repo,
    )

logger = logging.getLogger("artemis.test_plan")

MAX_APK_BYTES = 500 * 1024 * 1024
APK_KEEP_SECONDS = 24 * 3600
INSTALL_TIMEOUT_SECONDS = 300
ADB_TIMEOUT_SECONDS = 30
UPLOAD_SWITCH = "ARTEMIS_TEST_PLAN_APK_UPLOAD"
# The value goes into an ``adb shell`` command line.
PACKAGE_NAME = re.compile(r"^[A-Za-z][A-Za-z0-9_]*(\.[A-Za-z0-9_]+)+$")
INSTALL_FAILURE = re.compile(r"INSTALL_[A-Z0-9_]+")
INSTALL_HINTS = {
    "INSTALL_FAILED_UPDATE_INCOMPATIBLE": "The phone has this app signed with another key. "
    "ARTEMIS does not uninstall it because that deletes its data; uninstall it yourself, "
    "then run again.",
    "INSTALL_FAILED_VERSION_DOWNGRADE": "The phone has a newer version. ARTEMIS does not "
    "downgrade; uninstall the app yourself if you accept losing its data.",
    "INSTALL_FAILED_INSUFFICIENT_STORAGE": "The phone does not have enough free storage.",
    "INSTALL_FAILED_NO_MATCHING_ABIS": "The APK has no native code for this phone's CPU.",
    "INSTALL_FAILED_MISSING_SPLIT": "This is one part of a split APK, which is not supported.",
    "INSTALL_FAILED_USER_RESTRICTED": "The phone blocked the installation. Allow installing "
    "over USB in its developer options and confirm the prompt on its screen.",
    "INSTALL_FAILED_OLDER_SDK": "The app needs a newer Android version than the phone has.",
    "INSTALL_FAILED_TEST_ONLY": "This is a test-only build, which Android refuses to install.",
}


class AppError(Exception):
    """The app could not be prepared on the device; the message says why."""


def valid_package(value: str) -> bool:
    return len(value) <= 255 and bool(PACKAGE_NAME.match(value))


async def run_adb(serial: str, *args: str, timeout: float = ADB_TIMEOUT_SECONDS):
    """``(exit code, stdout, stderr)``; a cancelled or late command is killed."""
    process = await asyncio.create_subprocess_exec(
        find_adb(), "-s", serial, *args,
        stdout=subprocess.PIPE, stderr=subprocess.PIPE, **hidden_process_kwargs(),
    )
    try:
        out, err = await asyncio.wait_for(process.communicate(), timeout)
    except BaseException:
        if process.returncode is None:
            process.kill()
        raise
    return process.returncode, out.decode("utf-8", "replace"), err.decode("utf-8", "replace")


class DeviceApps:
    """ADB operations on the app under test."""

    def __init__(self, adb=run_adb):
        self.adb = adb

    async def _command(self, serial: str, *args: str, timeout: float = ADB_TIMEOUT_SECONDS):
        try:
            return await self.adb(serial, *args, timeout=timeout)
        except TimeoutError as exc:
            raise AppError(f"ADB did not answer within {timeout:.0f} seconds") from exc
        except OSError as exc:
            raise AppError(f"Could not run ADB: {exc}") from exc

    async def is_installed(self, serial: str, package: str) -> bool:
        if not valid_package(package):
            raise AppError("This is not a valid Android package name")
        code, out, err = await self._command(serial, "shell", "pm", "path", package)
        if "package:" in out:
            return True
        if code and err.strip():
            raise AppError(f"Could not ask the phone about the app: {err.strip()[-300:]}")
        return False

    async def force_stop(self, serial: str, package: str) -> None:
        """``am force-stop`` says nothing about an unknown package: check first."""
        if not await self.is_installed(serial, package):
            raise AppError(f"{package} is not installed on this phone")
        code, out, err = await self._command(serial, "shell", "am", "force-stop", package)
        if code or "Error" in out + err:
            raise AppError(f"Could not stop the app: {(err or out).strip()[-300:]}")

    async def install(self, serial: str, path: Path, package: str, grant: bool) -> None:
        """Replace in place only: never uninstalls and never allows a downgrade."""
        command = ["install", "-r", *(["-g"] if grant else []), str(path)]
        code, out, err = await self._command(serial, *command, timeout=INSTALL_TIMEOUT_SECONDS)
        output = f"{out}\n{err}"
        if code or "Success" not in out:
            found = INSTALL_FAILURE.search(output)
            reason = found[0] if found else output.strip()[-400:] or f"adb exited with {code}"
            hint = INSTALL_HINTS.get(reason, "")
            raise AppError(f"Installation failed: {reason}. {hint}".strip())
        if not await self.is_installed(serial, package):
            raise AppError(f"adb reported success but {package} is not installed")


@asynccontextmanager
async def device_hold(serial: str):
    """The device's execution lease, so no task touches it meanwhile.

    Yields ``False`` at once when something else holds or waits for the device.
    """
    lock = DeviceExecutionLock(
        device_id=serial,
        description="Test Plan is preparing the app under test",
        ingress="test_plan",
        lock_scope=current_adb_endpoint().identity,
    )
    try:
        # Not in a thread: a cancellation there could leave the lease held.
        lock.acquire(blocking=False)
    except Exception as exc:
        logger.debug("Device %s is not free: %s", serial, exc)
        yield False
        return
    try:
        yield True
    finally:
        lock.release()


def read_apk(path: Path) -> dict[str, Any]:
    """Package, label and version of an APK file."""
    try:
        with zipfile.ZipFile(path) as archive:
            if "AndroidManifest.xml" not in archive.namelist():
                raise ValueError("no AndroidManifest.xml")
        from pyaxmlparser import APK

        apk = APK(str(path))
        package = str(apk.package or "")
        if not valid_package(package):
            raise ValueError("no package name")
        try:
            label = str(apk.application or "") or None
        except Exception:
            label = None  # a label is nice to have, not needed to install
        return {
            "package": package,
            "label": label,
            "version_name": str(apk.version_name or "") or None,
            "version_code": str(apk.version_code or "") or None,
        }
    except Exception as exc:
        raise TestPlanError(422, f"This file is not a readable APK ({exc})") from exc


class ApkStore:
    """Uploaded APKs, kept for a day after their last use."""

    def __init__(self, repo=testplan_repo, directory: Path | None = None, *, clock=time.time,
                 max_bytes: int = MAX_APK_BYTES, parse=read_apk):
        self.repo = repo
        self.directory = directory or DB_PATH.parent / "testplan_apks"
        self.clock = clock
        self.max_bytes = max_bytes
        self.parse = parse

    @staticmethod
    def uploads_enabled() -> bool:
        return os.environ.get(UPLOAD_SWITCH, "").strip().lower() not in {"0", "false", "no", "off"}

    def path(self, apk_id: str) -> Path:
        return self.directory / f"{apk_id}.apk"

    async def save(self, filename: str, chunks: AsyncIterator[bytes]) -> dict[str, Any]:
        if not self.uploads_enabled():
            raise TestPlanError(403, f"APK upload is turned off on this server ({UPLOAD_SWITCH})")
        # The name is only displayed; it never becomes a path.
        name = PurePosixPath(filename.replace("\\", "/")).name.strip()[:200]
        if not name.lower().endswith(".apk"):
            raise TestPlanError(422, "Choose an .apk file (.aab, .apks and .xapk are not supported)")
        apk_id = str(uuid.uuid4())
        self.directory.mkdir(parents=True, exist_ok=True)
        partial = self.directory / f"{apk_id}.part"
        digest, size = hashlib.sha256(), 0
        try:
            with partial.open("wb") as stream:
                async for chunk in chunks:
                    size += len(chunk)
                    if size > self.max_bytes:
                        raise TestPlanError(
                            413, f"The APK is larger than {self.max_bytes // (1024 * 1024)} MB")
                    digest.update(chunk)
                    await asyncio.to_thread(stream.write, chunk)
            if not size:
                raise TestPlanError(422, "The file is empty")
            details = await asyncio.to_thread(self.parse, partial)
            partial.replace(self.path(apk_id))
        finally:
            partial.unlink(missing_ok=True)
        now = self.clock()
        record = {"id": apk_id, "filename": name, "size": size, "sha256": digest.hexdigest(),
                  **details, "uploaded_at": now, "last_used_at": now}
        self.repo.add_apk(record)
        logger.info("Test Plan APK uploaded: %s (%s, sha256 %s)",
                    name, details["package"], record["sha256"])
        return record

    def get(self, apk_id: str) -> dict[str, Any]:
        record = self.repo.get_apk(apk_id)
        if record is None or not self.path(record["id"]).is_file():
            raise TestPlanError(422, "This APK is no longer on the server; upload it again")
        return record

    def cleanup(self) -> None:
        for apk_id in self.repo.expired_apks(self.clock() - APK_KEEP_SECONDS):
            try:
                self.path(apk_id).unlink(missing_ok=True)
            except OSError as exc:
                logger.warning("Could not delete an expired APK: %s", exc)
                continue
            self.repo.delete_apk(apk_id)
        if not self.directory.is_dir():
            return
        known = self.repo.all_apk_ids()
        for file in self.directory.iterdir():
            # Left behind by a crash during an upload; an upload takes less than a day.
            if file.stem not in known and file.suffix in {".apk", ".part"}:
                try:
                    if file.stat().st_mtime < self.clock() - APK_KEEP_SECONDS:
                        file.unlink()
                except OSError:
                    continue


device_apps = DeviceApps()
apk_store = ApkStore()
