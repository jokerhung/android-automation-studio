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

"""Unicode text entry through the device clipboard.

scrcpy's text injection drops everything outside ASCII, so such text is placed
on the device clipboard through the Artemis Accessibility Helper and pasted at
the cursor. This overwrites the phone's clipboard. The text is never logged.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
import logging

from artemis.clients.accessibility_client import AccessibilityClient

logger = logging.getLogger("artemis.device_text")

# Android handles an injected PASTE asynchronously: the next clipboard write must
# not overtake it, or the same characters are pasted twice and others are lost.
PASTE_SETTLE_SECONDS = 0.12


class UnicodeInputUnavailable(RuntimeError):
    code = "unicode_input_unavailable"
    detail = (
        "Typing non-ASCII text needs the ARTEMIS Accessibility Helper to be installed "
        "and enabled on the phone."
    )

    def __init__(self) -> None:
        super().__init__(self.detail)


class DeviceTextService:
    def __init__(self, client_factory: Callable[[str], AccessibilityClient] | None = None):
        # Attach only: the Remote page never installs or upgrades the helper.
        self._client_factory = client_factory or (
            lambda serial: AccessibilityClient(serial, provision_on_connect=False)
        )
        self._clients: dict[str, AccessibilityClient] = {}
        self._locks: dict[str, asyncio.Lock] = {}
        self._errors: dict[str, str] = {}

    def last_error(self, serial: str) -> str | None:
        """Why the most recent Unicode input on this device failed, if it did."""
        return self._errors.get(serial)

    def _set_clipboard(self, serial: str, text: str) -> bool:
        client = self._clients.get(serial)
        if client is None:
            client = self._clients[serial] = self._client_factory(serial)
        try:
            if client.set_clipboard(text):
                return True
        except Exception as exc:  # transport errors must not break the viewer
            logger.warning("Clipboard write on %s failed: %s", serial, type(exc).__name__)
        # The session may be stale (replug, helper restart): rebuild it next time.
        self._clients.pop(serial, None)
        return False

    async def paste(
        self, serial: str, text: str, send_paste_key: Callable[[], Awaitable[None]]
    ) -> None:
        """Set the clipboard, then press PASTE, as one step per device."""
        lock = self._locks.setdefault(serial, asyncio.Lock())
        async with lock:
            if not await asyncio.to_thread(self._set_clipboard, serial, text):
                self._errors[serial] = UnicodeInputUnavailable.code
                raise UnicodeInputUnavailable()
            self._errors.pop(serial, None)
            await send_paste_key()
            await asyncio.sleep(PASTE_SETTLE_SECONDS)

    def close(self, skip: Callable[[str], bool] | None = None) -> None:
        """Release helper sessions, except for devices that ``skip`` reports as in use."""
        for serial, client in list(self._clients.items()):
            if skip is not None and skip(serial):
                continue
            try:
                client.disconnect()
            except Exception as exc:
                logger.warning("Helper disconnect on %s failed: %s", serial, type(exc).__name__)
            self._clients.pop(serial, None)


device_text_service = DeviceTextService()
