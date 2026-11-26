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

"""Locate and verify the pinned ``expo-device-hub`` runtime.

Shared by the console's hub supervisor and ``artemis doctor`` so both agree on
what "installed" means. Nothing here downloads or installs anything.
"""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess

from artemis.utils.subprocess_utils import hidden_process_kwargs

HUB_VERSION = "0.26.1"
# Keep in step with apps/device_hub/prepare.mjs.
SCRCPY_VERSION = "4.0"
SCRCPY_SHA256 = "84924bd564a1eb6089c872c7521f968058977f91f5ff02514a8c74aff3210f3a"
MIN_NODE_VERSION = (20, 9, 0)

NODE_ENV = "ARTEMIS_NODE"
HUB_DIR_ENV = "ARTEMIS_DEVICE_HUB_DIR"

_SOURCE_ROOT = Path(__file__).resolve().parents[2]

INSTALL_HINT = (
    "Run the ARTEMIS installer or start script again, or run `npm ci` followed by "
    "`node prepare.mjs` in apps/device_hub."
)


@dataclass(frozen=True)
class HubInstallation:
    """Result of inspecting the host. ``error_code`` is None when it can run."""

    node_path: str | None
    node_version: str | None
    hub_dir: Path
    hub_version: str | None
    error_code: str | None = None
    detail: str | None = None

    @property
    def ready(self) -> bool:
        return self.error_code is None

    @property
    def cli_path(self) -> Path:
        return self.hub_dir / "node_modules" / "expo-device-hub" / "dist" / "server" / "cli.mjs"

    @property
    def launcher_path(self) -> Path:
        return self.hub_dir / "launcher.mjs"


def hub_directory() -> Path:
    """Directory holding the pinned manifest, launcher and ``node_modules``."""
    override = os.environ.get(HUB_DIR_ENV)
    return Path(override) if override else _SOURCE_ROOT / "apps" / "device_hub"


def _node_candidates() -> list[str]:
    override = os.environ.get(NODE_ENV)
    if override:
        return [override]
    exe = "node.exe" if os.name == "nt" else "node"
    managed = _SOURCE_ROOT / ".tools" / "node"
    candidates = [str(managed / (exe if os.name == "nt" else Path("bin") / exe))]
    on_path = shutil.which("node")
    if on_path:
        candidates.append(on_path)
    # Portable locations used by the start scripts.
    if os.name == "nt":
        local = os.environ.get("LOCALAPPDATA")
        if local:
            candidates.append(str(Path(local) / "Programs" / "node" / exe))
    else:
        candidates.append(str(Path.home() / ".local" / "share" / "node" / "bin" / exe))
    return candidates


def _node_version(path: str) -> str | None:
    try:
        result = subprocess.run(
            [path, "-p", "process.versions.node"],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=10,
            check=True,
            **hidden_process_kwargs(),
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return result.stdout.strip() or None


def _version_tuple(value: str) -> tuple[int, ...]:
    try:
        return tuple(int(part) for part in value.split("-", 1)[0].split("."))
    except ValueError:
        return (0,)


def find_node() -> tuple[str | None, str | None]:
    """Return ``(path, version)`` of the first compatible Node, else the best found."""
    fallback: tuple[str | None, str | None] = (None, None)
    for candidate in _node_candidates():
        if not Path(candidate).is_file():
            continue
        version = _node_version(candidate)
        if version is None:
            continue
        if _version_tuple(version) >= MIN_NODE_VERSION:
            return candidate, version
        fallback = (candidate, version)
    return fallback


def inspect_installation() -> HubInstallation:
    """Check Node, the pinned hub package and the verified scrcpy server."""
    hub_dir = hub_directory()
    node_path, node_version = find_node()

    def result(hub_version: str | None, code: str | None = None, detail: str | None = None):
        return HubInstallation(node_path, node_version, hub_dir, hub_version, code, detail)

    if node_version is None or _version_tuple(node_version) < MIN_NODE_VERSION:
        minimum = ".".join(str(part) for part in MIN_NODE_VERSION)
        found = f"found {node_version}" if node_version else "none was found"
        return result(None, "node_missing", f"Node.js {minimum} or newer is required; {found}.")

    package = hub_dir / "node_modules" / "expo-device-hub" / "package.json"
    try:
        hub_version = str(json.loads(package.read_text(encoding="utf-8"))["version"])
    except (OSError, ValueError, KeyError, TypeError):
        return result(
            None, "hub_not_installed", f"expo-device-hub is not installed. {INSTALL_HINT}"
        )
    if hub_version != HUB_VERSION:
        return result(
            hub_version,
            "hub_not_installed",
            f"expo-device-hub {hub_version} is installed but {HUB_VERSION} is required. "
            f"{INSTALL_HINT}",
        )

    probe = result(hub_version)
    if not probe.cli_path.is_file() or not probe.launcher_path.is_file():
        return result(hub_version, "hub_not_installed", f"Hub files are missing. {INSTALL_HINT}")
    server = package.parent / "vendor" / "serve-emu" / "vendor" / f"scrcpy-server-v{SCRCPY_VERSION}"
    try:
        digest = hashlib.sha256(server.read_bytes()).hexdigest()
    except OSError:
        digest = None
    if digest != SCRCPY_SHA256:
        reason = "is missing" if digest is None else "does not match the published checksum"
        return result(
            hub_version,
            "hub_not_installed",
            f"scrcpy-server v{SCRCPY_VERSION} {reason}. {INSTALL_HINT}",
        )
    return probe
