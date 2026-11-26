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

"""Per-message control gate between a browser and the device hub.

Video and input share one WebSocket, so permission cannot be decided once at
connect time. Every browser message is parsed, rebuilt from validated fields,
and forwarded only while the connection may control the device. Nothing the
browser sends reaches the hub verbatim, and typed text is never logged.
"""

from __future__ import annotations

import asyncio
from collections import deque
from collections.abc import Awaitable, Callable
import json
import logging
import math
from typing import Any

try:
    from admin_console.services.device_input_service import REMOTE_KEYCODES
    from admin_console.services.device_text_service import UnicodeInputUnavailable
except ImportError:
    from apps.admin_console.services.device_input_service import REMOTE_KEYCODES
    from apps.admin_console.services.device_text_service import UnicodeInputUnavailable

logger = logging.getLogger("artemis.device_hub.gate")

MAX_MESSAGE_BYTES = 2048
MAX_TEXT_BYTES = 300  # the hub silently truncates beyond this
MAX_POINTER_ID = 9
MAX_QUEUED_MESSAGES = 256
BUSY_POLL_SECONDS = 0.25
PASTE_KEYCODE = REMOTE_KEYCODES["paste"]

# What @expo/hub-client's keyboard mapping can produce (arrows, Tab, Enter,
# Backspace, forward delete, Home, End, Page Up/Down, hide keyboard).
CLIENT_KEYCODES = frozenset({19, 20, 21, 22, 61, 66, 67, 92, 93, 111, 112, 122, 123})
ALLOWED_KEYCODES = CLIENT_KEYCODES | frozenset(REMOTE_KEYCODES.values())
_BUTTONS = frozenset({"back", "home", "recents", "power"})


def _unit(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value) if math.isfinite(value) and 0 <= value <= 1 else None


def _integer(value: Any, minimum: int, maximum: int) -> int | None:
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    return value if minimum <= value <= maximum else None


def parse_browser_message(raw: str | bytes) -> dict[str, Any] | None:
    """Return a freshly built message, or None for anything not allowed."""
    if not isinstance(raw, str) or len(raw) > MAX_MESSAGE_BYTES:
        return None
    try:
        value = json.loads(raw)
    except (ValueError, RecursionError):
        return None
    if not isinstance(value, dict):
        return None
    kind = value.get("type")
    if not isinstance(kind, str):
        return None
    if kind == "reset-video" or kind in _BUTTONS:
        return {"type": kind}
    if kind == "touch":
        action = value.get("action")
        x, y = _unit(value.get("x")), _unit(value.get("y"))
        pointer = _integer(value.get("pointerId", 0), 0, MAX_POINTER_ID)
        if action not in ("down", "move", "up") or x is None or y is None or pointer is None:
            return None
        return {"type": kind, "action": action, "x": x, "y": y, "pointerId": pointer}
    if kind == "key":
        keycode = _integer(value.get("keycode"), 0, 10_000)
        # A held key (separate down/up) could stick; the client never sends one.
        if keycode not in ALLOWED_KEYCODES or "action" in value or "metaState" in value:
            return None
        return {"type": kind, "keycode": keycode}
    if kind == "text":
        text = value.get("text")
        if not isinstance(text, str) or not text:
            return None
        try:
            size = len(text.encode("utf-8"))
        except UnicodeEncodeError:  # lone surrogate
            return None
        return {"type": kind, "text": text} if size <= MAX_TEXT_BYTES else None
    return None


def encode(message: dict[str, Any]) -> str:
    # ack=False: the browser client does not wait for hub replies.
    return json.dumps({**message, "ack": False}, ensure_ascii=False)


class ControlChannel:
    """Ordered, permission-checked input path of one viewer connection."""

    def __init__(
        self,
        serial: str,
        *,
        send: Callable[[str], Awaitable[None]],
        is_busy: Callable[[], bool],
        paste: Callable[[str, str, Callable[[], Awaitable[None]]], Awaitable[None]],
        can_control: bool,
    ) -> None:
        self.serial = serial
        self.can_control = can_control
        self.dropped = 0
        self._send = send
        self._is_busy = is_busy
        self._paste = paste
        self._queue: deque[dict[str, Any]] = deque()
        self._wakeup = asyncio.Event()
        # Makes "check permission, send, remember the finger" one step.
        self._send_lock = asyncio.Lock()
        self._held: dict[int, tuple[float, float]] = {}

    @property
    def held_pointers(self) -> frozenset[int]:
        return frozenset(self._held)

    async def submit(self, raw: str | bytes) -> None:
        """Accept one browser message. Never blocks on the input queue."""
        message = parse_browser_message(raw)
        if message is None:
            self.dropped += 1
            return
        if message["type"] == "reset-video":  # needed for viewing, not control
            async with self._send_lock:
                await self._send(encode(message))
            return
        if not self.can_control or self._is_busy():
            self.dropped += 1
            return
        self._enqueue(message)

    def _enqueue(self, message: dict[str, Any]) -> None:
        if message["type"] == "touch" and message["action"] == "move" and self._queue:
            last = self._queue[-1]
            if (
                last["type"] == "touch"
                and last["action"] == "move"
                and last["pointerId"] == message["pointerId"]
            ):
                self._queue[-1] = message
                return
        is_release = message["type"] == "touch" and message["action"] == "up"
        if len(self._queue) >= MAX_QUEUED_MESSAGES and not is_release:
            self.dropped += 1
            return
        self._queue.append(message)
        self._wakeup.set()

    async def run(self) -> None:
        """Deliver queued input in order until cancelled."""
        while True:
            while not self._queue:
                self._wakeup.clear()
                await self._wakeup.wait()
            message = self._queue.popleft()
            if message["type"] == "text":
                await self._deliver_text(self._merge_text(message["text"]))
            else:
                await self._deliver(message)

    def _merge_text(self, text: str) -> str:
        """Join text typed while earlier input was being delivered."""
        while self._queue and self._queue[0]["type"] == "text":
            combined = text + self._queue[0]["text"]
            if len(combined.encode("utf-8")) > MAX_TEXT_BYTES:
                break
            text = combined
            self._queue.popleft()
        return text

    async def _deliver_text(self, text: str) -> None:
        if text.isascii():
            await self._deliver({"type": "text", "text": text})
            return
        if self._is_busy():
            self.dropped += 1
            return
        try:
            await self._paste(
                self.serial,
                text,
                lambda: self._deliver({"type": "key", "keycode": PASTE_KEYCODE}),
            )
        except UnicodeInputUnavailable:
            self.dropped += 1
            logger.info("Unicode input unavailable on %s (%d characters)", self.serial, len(text))

    async def _deliver(self, message: dict[str, Any]) -> None:
        async with self._send_lock:
            if self._is_busy():
                self.dropped += 1
                return
            if message["type"] == "touch":
                pointer, action = message["pointerId"], message["action"]
                if action != "down" and pointer not in self._held:
                    # Its "down" was blocked; a lone move or up means nothing.
                    self.dropped += 1
                    return
                if action == "up":
                    self._held.pop(pointer, None)
                else:
                    self._held[pointer] = (message["x"], message["y"])
            await self._send(encode(message))

    async def release(self) -> None:
        """Lift every finger still down and discard input that has not been sent."""
        self._queue.clear()
        async with self._send_lock:
            # Highest first: scrcpy expects secondary pointers to lift first.
            for pointer in sorted(self._held, reverse=True):
                x, y = self._held.pop(pointer)
                await self._send(
                    encode({"type": "touch", "action": "up", "x": x, "y": y, "pointerId": pointer})
                )


class DeviceBusyMonitor:
    """Caches which watched devices an ARTEMIS task currently owns.

    One poll task serves every viewer, so no lock file is read per ``move``.
    A device whose state cannot be read counts as busy.
    """

    def __init__(self, probe: Callable[[str], bool], interval: float = BUSY_POLL_SECONDS):
        self._probe = probe
        self._interval = interval
        self._listeners: dict[str, dict[int, Callable[[], Awaitable[None]]]] = {}
        self._busy: dict[str, bool] = {}
        self._task: asyncio.Task | None = None
        self._next_id = 0

    def is_busy(self, serial: str) -> bool:
        return self._busy.get(serial, True)

    def _read(self, serial: str) -> bool:
        try:
            return bool(self._probe(serial))
        except Exception as exc:
            logger.warning("Cannot read the lock state of %s: %s", serial, type(exc).__name__)
            return True

    async def subscribe(
        self, serial: str, on_busy: Callable[[], Awaitable[None]]
    ) -> Callable[[], None]:
        """Watch ``serial``; ``on_busy`` runs when it becomes busy. Returns an unsubscribe."""
        state = await asyncio.to_thread(self._read, serial)
        self._next_id += 1
        key = self._next_id
        self._busy.setdefault(serial, state)
        self._listeners.setdefault(serial, {})[key] = on_busy
        if self._task is None or self._task.done():
            self._task = asyncio.create_task(self._poll())

        def unsubscribe() -> None:
            listeners = self._listeners.get(serial, {})
            listeners.pop(key, None)
            if not listeners:
                self._listeners.pop(serial, None)
                self._busy.pop(serial, None)
            if not self._listeners and self._task is not None:
                self._task.cancel()
                self._task = None

        return unsubscribe

    async def refresh(self) -> None:
        for serial in list(self._listeners):
            busy = await asyncio.to_thread(self._read, serial)
            if serial not in self._listeners:
                continue
            was_busy, self._busy[serial] = self._busy.get(serial, False), busy
            if busy and not was_busy:
                for listener in list(self._listeners[serial].values()):
                    try:
                        await listener()
                    except Exception as exc:
                        logger.warning(
                            "Could not release input on %s: %s", serial, type(exc).__name__
                        )

    async def _poll(self) -> None:
        while self._listeners:
            await asyncio.sleep(self._interval)
            await self.refresh()
