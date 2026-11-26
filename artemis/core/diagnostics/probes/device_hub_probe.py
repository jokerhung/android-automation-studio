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

"""Optional probe: can the console show a live device screen?"""

import asyncio

from artemis.core.diagnostics.probes.base import BaseProbe
from artemis.core.diagnostics.schema import (
    ProbeAction,
    ProbeCategory,
    ProbeResult,
    ProbeStatus,
)
from artemis.runtime.device_hub_install import HUB_VERSION, inspect_installation


class DeviceHubProbe(BaseProbe):
    """Checks Node.js and the pinned expo-device-hub used by Live View / Remote Phone.

    Never a blocker: tasks, replay and MCP work without it.
    """

    title = "Live View (device hub)"

    @property
    def probe_id(self) -> str:
        return "device_hub"

    @property
    def category(self) -> ProbeCategory:
        return ProbeCategory.TOOLCHAIN

    @property
    def is_blocker(self) -> bool:
        return False

    async def probe(self) -> ProbeResult:
        installation = await asyncio.to_thread(inspect_installation)
        metadata = {
            "node_path": installation.node_path,
            "node_version": installation.node_version,
            "hub_dir": str(installation.hub_dir),
            "hub_version": installation.hub_version,
            "required_hub_version": HUB_VERSION,
            "error_code": installation.error_code,
        }
        if installation.ready:
            return ProbeResult(
                id=self.probe_id,
                category=self.category,
                title=self.title,
                status=ProbeStatus.PASS,
                is_blocker=self.is_blocker,
                summary=f"Ready (expo-device-hub {installation.hub_version})",
                description=(
                    f"Node.js {installation.node_version} and expo-device-hub "
                    f"{installation.hub_version} are installed."
                ),
                metadata=metadata,
            )

        if installation.error_code == "node_missing":
            actions = [
                ProbeAction(
                    action_type="hint",
                    label="Install Node.js",
                    payload="Install Node.js 22 LTS from https://nodejs.org, then restart ARTEMIS.",
                )
            ]
        else:
            directory = str(installation.hub_dir)
            actions = [
                ProbeAction(
                    action_type="command",
                    label="Install the pinned hub",
                    payload=f'npm ci --no-audit --no-fund --prefix "{directory}"',
                ),
                ProbeAction(
                    action_type="command",
                    label="Fetch and verify scrcpy-server",
                    payload=f'node "{installation.hub_dir / "prepare.mjs"}"',
                ),
            ]
        return ProbeResult(
            id=self.probe_id,
            category=self.category,
            title=self.title,
            status=ProbeStatus.WARN,
            is_blocker=self.is_blocker,
            summary=(
                "Node.js missing"
                if installation.error_code == "node_missing"
                else "Hub not installed"
            ),
            description=(
                f"{installation.detail} Live View and Remote Phone are unavailable; "
                "tasks and replay are not affected."
            ),
            metadata=metadata,
            actions=actions,
        )
