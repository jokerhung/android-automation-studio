# Copyright 2026 Google LLC
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""Lifecycle of the loopback-only ``expo-device-hub`` child process.

The hub is a full device administration tool, so it never listens beyond
loopback, always requires a session token, and only ARTEMIS knows that token.
Browsers reach it exclusively through the filtering proxy.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable, Mapping, Sequence
from contextlib import asynccontextmanager
from dataclasses import dataclass
import logging
import os
from pathlib import Path
import re
import socket
import subprocess
import time

import httpx

from artemis.config.paths import get_temp_dir
from artemis.runtime.adb_endpoint import AdbEndpoint, current_adb_endpoint
from artemis.runtime.device_hub_install import (
    HUB_VERSION,
    HubInstallation,
    inspect_installation,
)
from artemis.toolchain import find_adb
from artemis.utils.subprocess_utils import hidden_process_kwargs

logger = logging.getLogger("artemis.device_hub")

READY_TIMEOUT_SECONDS = 20.0
STOP_TIMEOUT_SECONDS = 8.0
IDLE_TIMEOUT_SECONDS = 120.0
MAX_CRASHES = 5
CRASH_WINDOW_SECONDS = 300.0
MAX_BACKOFF_SECONDS = 8.0

# Starting values from the P0 measurements.
MAX_DIMENSION = 1280
VIDEO_FPS = 60
VIDEO_BITRATE = 8_000_000

_TOKEN_PATTERN = re.compile(r"token=([\w.~+/-]+)")
_LOCAL_ADB_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})


class HubError(Exception):
    """A failure with a stable, user-facing error code."""

    def __init__(self, code: str, detail: str, status: int = 503):
        super().__init__(detail)
        self.code, self.detail, self.status = code, detail, status


@dataclass(frozen=True)
class HubEndpoint:
    """Private connection details; never serialize this to a client."""

    port: int
    token: str

    @property
    def http_base(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    @property
    def ws_base(self) -> str:
        return f"ws://127.0.0.1:{self.port}"

    @property
    def auth_headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.token}"}

    def __repr__(self) -> str:  # keep the token out of tracebacks and logs
        return f"HubEndpoint(port={self.port}, token=<redacted>)"


def redact(line: str, token: str | None = None) -> str:
    line = _TOKEN_PATTERN.sub("token=<redacted>", line)
    return line.replace(token, "<redacted>") if token else line


def _free_loopback_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
        listener.bind(("127.0.0.1", 0))
        return int(listener.getsockname()[1])


def build_command(installation: HubInstallation, port: int) -> list[str]:
    return [
        str(installation.node_path),
        "--import",
        # A bare Windows path would be read as a URL with the scheme "c:".
        installation.launcher_path.resolve().as_uri(),
        str(installation.cli_path),
        "--host",
        "127.0.0.1",
        "--port",
        str(port),
        "--require-token",
        "--platform",
        "android",
        "--stream-source",
        "scrcpy",
        "--max-dimension",
        str(MAX_DIMENSION),
        "--video-fps",
        str(VIDEO_FPS),
        "--video-bitrate",
        str(VIDEO_BITRATE),
        "--hide-sidebar",
        "--hide-boot-device",
    ]


def build_environment(
    endpoint: AdbEndpoint,
    adb_path: str | None,
    state_dir: Path,
    base: Mapping[str, str] | None = None,
) -> dict[str, str]:
    environment = dict(os.environ if base is None else base)
    # The hub reads its own settings from these; none may be inherited.
    for key in [key for key in environment if key.startswith("EXPO_DEVICE_HUB_")]:
        del environment[key]
    environment["EXPO_DEVICE_HUB_STATE_DIR"] = str(state_dir)
    environment["NO_COLOR"] = "1"
    endpoint.apply_to_environment(environment)
    if endpoint.is_local_default:
        # An explicit server socket stops adb from starting the local server.
        environment.pop("ADB_SERVER_SOCKET", None)
    if adb_path and Path(adb_path).parent != Path("."):
        # serve-emu runs a bare `adb`; it must be the same binary ARTEMIS uses,
        # otherwise two versions keep restarting each other's ADB server.
        path_key = next((key for key in environment if key.upper() == "PATH"), "PATH")
        environment[path_key] = (
            f"{Path(adb_path).parent}{os.pathsep}{environment.get(path_key, '')}"
        )
    return environment


class DeviceHubSupervisor:
    """Starts the hub on demand, keeps one instance, and stops it when idle."""

    def __init__(
        self,
        *,
        inspect: Callable[[], HubInstallation] = inspect_installation,
        command_builder: Callable[[HubInstallation, int], Sequence[str]] = build_command,
        adb_endpoint: Callable[[], AdbEndpoint] = current_adb_endpoint,
        adb_path: Callable[[], str | None] = find_adb,
        state_dir: Path | None = None,
        ready_timeout: float = READY_TIMEOUT_SECONDS,
        stop_timeout: float = STOP_TIMEOUT_SECONDS,
        idle_timeout: float = IDLE_TIMEOUT_SECONDS,
    ) -> None:
        self._inspect = inspect
        self._command_builder = command_builder
        self._adb_endpoint = adb_endpoint
        self._adb_path = adb_path
        self._state_dir = state_dir
        self._ready_timeout = ready_timeout
        self._stop_timeout = stop_timeout
        self._idle_timeout = idle_timeout

        self._lock = asyncio.Lock()
        self._process: asyncio.subprocess.Process | None = None
        self._endpoint: HubEndpoint | None = None
        self._adb_identity: str | None = None
        self._output_task: asyncio.Task | None = None
        self._watch_task: asyncio.Task | None = None
        self._idle_task: asyncio.Task | None = None
        self._viewers = 0
        self._crashes: list[float] = []
        self._state = "stopped"
        self._error: HubError | None = None
        self._closed = False

    # -- public API -----------------------------------------------------

    @property
    def viewers(self) -> int:
        return self._viewers

    @property
    def running(self) -> bool:
        return self._process is not None and self._process.returncode is None

    def reopen(self) -> None:
        """Allow starting again after :meth:`shutdown` (server restart in-process)."""
        self._closed = False

    async def ensure_started(self) -> HubEndpoint:
        async with self._lock:
            if self._closed:
                raise HubError("hub_unavailable", "The server is shutting down.")
            adb = self._adb_endpoint()
            if adb.host.lower() not in _LOCAL_ADB_HOSTS:
                raise HubError(
                    "unsupported_adb_endpoint",
                    "Live View needs the ADB server to run on this computer.",
                    409,
                )
            if self.running and self._endpoint is not None:
                if self._adb_identity == adb.identity:
                    return self._endpoint
                await self._stop_locked()
            await self._wait_for_backoff()
            return await self._start_locked(adb)

    @asynccontextmanager
    async def viewer(self):
        """Hold the hub for one viewer connection."""
        self._viewers += 1
        self._cancel_idle_timer()
        try:
            yield await self.ensure_started()
        finally:
            self._viewers -= 1
            self._schedule_idle_stop()

    def touch(self) -> None:
        """Restart the idle countdown after a request that is not a viewer."""
        if self._viewers == 0:
            self._schedule_idle_stop()

    async def stop(self) -> None:
        async with self._lock:
            await self._stop_locked()

    async def shutdown(self) -> None:
        self._closed = True
        self._cancel_idle_timer()
        await self.stop()

    async def status(self) -> dict:
        """Client-safe status; contains no token or port."""
        state, error = self._state, self._error
        version = HUB_VERSION
        if not self.running and state != "starting":
            installation = await asyncio.to_thread(self._inspect)
            version = installation.hub_version
            if not installation.ready:
                state = "unavailable"
                error = HubError(
                    installation.error_code or "hub_unavailable", installation.detail or ""
                )
            elif state == "unavailable":
                state, error = "stopped", None
        return {
            "state": state,
            "version": version,
            "error_code": error.code if error else None,
            "detail": error.detail if error else None,
        }

    # -- internals ------------------------------------------------------

    def _recent_crashes(self) -> list[float]:
        threshold = time.monotonic() - CRASH_WINDOW_SECONDS
        self._crashes = [stamp for stamp in self._crashes if stamp >= threshold]
        return self._crashes

    async def _wait_for_backoff(self) -> None:
        crashes = self._recent_crashes()
        if not crashes:
            return
        if len(crashes) >= MAX_CRASHES:
            raise HubError(
                "hub_unavailable",
                f"The device hub failed {len(crashes)} times recently. "
                "Wait a few minutes or restart ARTEMIS.",
            )
        delay = min(MAX_BACKOFF_SECONDS, 0.5 * 2 ** (len(crashes) - 1))
        remaining = crashes[-1] + delay - time.monotonic()
        if remaining > 0:
            await asyncio.sleep(remaining)

    def _fail(self, error: HubError, *, state: str = "error") -> HubError:
        self._state, self._error = state, error
        return error

    async def _start_locked(self, adb: AdbEndpoint) -> HubEndpoint:
        installation = await asyncio.to_thread(self._inspect)
        if not installation.ready:
            raise self._fail(
                HubError(installation.error_code or "hub_unavailable", installation.detail or ""),
                state="unavailable",
            )
        await self._stop_locked()
        self._state, self._error = "starting", None
        state_dir = self._state_dir or get_temp_dir("device-hub")
        state_dir.mkdir(parents=True, exist_ok=True)
        port = _free_loopback_port()
        try:
            process = await asyncio.create_subprocess_exec(
                *self._command_builder(installation, port),
                cwd=str(state_dir),
                env=build_environment(adb, self._adb_path(), state_dir),
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                **hidden_process_kwargs(),
            )
        except OSError as exc:
            self._crashes.append(time.monotonic())
            raise self._fail(HubError("hub_start_failed", f"Could not run Node.js: {exc}")) from exc

        self._process = process
        token: asyncio.Future[str] = asyncio.get_running_loop().create_future()
        tail: list[str] = []
        self._output_task = asyncio.create_task(self._drain_output(process, token, tail))
        try:
            endpoint = await asyncio.wait_for(
                self._wait_ready(process, port, token), self._ready_timeout
            )
        except (TimeoutError, HubError) as exc:
            await self._stop_locked()
            self._crashes.append(time.monotonic())
            reason = "did not become ready in time" if isinstance(exc, TimeoutError) else str(exc)
            last = f" Last output: {tail[-1]}" if tail else ""
            raise self._fail(
                HubError("hub_start_failed", f"The device hub {reason}.{last}")
            ) from exc
        except BaseException:
            await self._stop_locked()
            raise

        self._endpoint, self._adb_identity = endpoint, adb.identity
        self._state = "ready"
        self._watch_task = asyncio.create_task(self._watch(process))
        logger.info("Device hub %s is ready on loopback port %s", HUB_VERSION, port)
        if self._viewers == 0:
            self._schedule_idle_stop()
        return endpoint

    async def _wait_ready(
        self, process: asyncio.subprocess.Process, port: int, token: asyncio.Future[str]
    ) -> HubEndpoint:
        exited = asyncio.create_task(process.wait())
        try:
            done, _ = await asyncio.wait({token, exited}, return_when=asyncio.FIRST_COMPLETED)
            if token not in done:
                raise HubError("hub_start_failed", f"exited with code {exited.result()}")
            endpoint = HubEndpoint(port, token.result())
            async with httpx.AsyncClient(trust_env=False, timeout=2.0) as client:
                while True:
                    if process.returncode is not None:
                        raise HubError("hub_start_failed", f"exited with code {process.returncode}")
                    try:
                        response = await client.get(
                            f"{endpoint.http_base}/readyz", headers=endpoint.auth_headers
                        )
                        if response.status_code == 200:
                            return endpoint
                    except httpx.HTTPError:
                        pass
                    await asyncio.sleep(0.1)
        finally:
            if not exited.done():
                exited.cancel()

    async def _drain_output(
        self,
        process: asyncio.subprocess.Process,
        token: asyncio.Future[str],
        tail: list[str],
    ) -> None:
        """Keep the pipe empty, learn the token, and log only redacted lines."""
        assert process.stdout is not None
        secret: str | None = None
        while True:
            try:
                raw = await process.stdout.readline()
            except ValueError:  # line longer than the stream limit
                continue
            if not raw:
                break
            line = raw.decode(errors="replace").rstrip()
            match = _TOKEN_PATTERN.search(line)
            if match and secret is None:
                secret = match.group(1)
                if not token.done():
                    token.set_result(secret)
            clean = redact(line, secret)
            if clean:
                tail.append(clean[-300:])
                del tail[:-20]
                logger.debug("hub: %s", clean)

    async def _watch(self, process: asyncio.subprocess.Process) -> None:
        code = await process.wait()
        if self._process is process:
            logger.warning("Device hub exited unexpectedly with code %s", code)
            self._crashes.append(time.monotonic())
            self._process, self._endpoint = None, None
            self._fail(HubError("hub_unavailable", f"The device hub exited with code {code}."))

    async def _stop_locked(self) -> None:
        process, self._process = self._process, None
        self._endpoint = None
        if self._watch_task is not None:
            self._watch_task.cancel()
            self._watch_task = None
        if process is not None and process.returncode is None:
            # Soft stop first: the launcher turns stdin EOF into the CLI's own
            # SIGTERM handler, which releases its adb forwards.
            if process.stdin is not None:
                process.stdin.close()
            try:
                await asyncio.wait_for(process.wait(), self._stop_timeout)
            except TimeoutError:
                logger.warning("Device hub did not stop in time; terminating it")
                try:
                    process.kill()
                except ProcessLookupError:
                    pass
                await process.wait()
        if self._output_task is not None:
            try:
                await asyncio.wait_for(self._output_task, 2.0)
            except (TimeoutError, asyncio.CancelledError):
                pass
            self._output_task = None
        self._state, self._error = "stopped", None

    def _cancel_idle_timer(self) -> None:
        if self._idle_task is not None and self._idle_task is not asyncio.current_task():
            self._idle_task.cancel()
        self._idle_task = None

    def _schedule_idle_stop(self) -> None:
        self._cancel_idle_timer()
        if self._viewers == 0 and not self._closed:
            self._idle_task = asyncio.create_task(self._stop_when_idle())

    async def _stop_when_idle(self) -> None:
        await asyncio.sleep(self._idle_timeout)
        async with self._lock:
            if self._viewers == 0 and self.running:
                logger.info("Stopping the idle device hub")
                # Detach first so a new viewer cannot cancel a stop half way.
                self._idle_task = None
                await self._stop_locked()


device_hub = DeviceHubSupervisor()
