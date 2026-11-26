"""Lifecycle of the device hub child process, against a fake hub."""

import asyncio
import logging
import os
from pathlib import Path
import shutil
import subprocess
import sys

import pytest

from apps.admin_console.services import device_hub_service as service
from apps.admin_console.services.device_hub_service import (
    DeviceHubSupervisor,
    HubError,
    build_command,
    build_environment,
)
from artemis.runtime import device_hub_install
from artemis.runtime.adb_endpoint import AdbEndpoint
from artemis.runtime.device_hub_install import HubInstallation

FAKE_HUB = Path(__file__).parents[2] / "fixtures" / "fake_device_hub.py"
TOKEN = "fake-secret-token-1234567890"


def installation(error: str | None = None) -> HubInstallation:
    return HubInstallation("node", "22.0.0", Path("."), "0.26.1", error, "why" if error else None)


def supervisor(tmp_path, **kwargs) -> DeviceHubSupervisor:
    options = {
        "inspect": installation,
        "command_builder": lambda _install, port: [
            sys.executable,
            str(FAKE_HUB),
            "--port",
            str(port),
        ],
        "adb_endpoint": AdbEndpoint.local,
        "adb_path": lambda: None,
        "state_dir": tmp_path,
        "ready_timeout": 15.0,
    }
    options.update(kwargs)
    return DeviceHubSupervisor(**options)


@pytest.mark.asyncio
async def test_concurrent_requests_start_one_hub(tmp_path):
    spawned = []

    def command(_install, port):
        spawned.append(port)
        return [sys.executable, str(FAKE_HUB), "--port", str(port)]

    hub = supervisor(tmp_path, command_builder=command)
    try:
        endpoints = await asyncio.gather(*(hub.ensure_started() for _ in range(5)))
        assert len(spawned) == 1
        assert len({endpoint.port for endpoint in endpoints}) == 1
        assert endpoints[0].token == TOKEN
        assert (await hub.status())["state"] == "ready"
    finally:
        await hub.shutdown()
    assert not hub.running


@pytest.mark.asyncio
async def test_token_never_reaches_logs_status_or_repr(tmp_path, caplog):
    hub = supervisor(tmp_path)
    with caplog.at_level(logging.DEBUG, logger="artemis.device_hub"):
        endpoint = await hub.ensure_started()
        await asyncio.sleep(0.1)
        status = await hub.status()
        await hub.shutdown()
    assert "token=<redacted>" in caplog.text
    assert TOKEN not in caplog.text
    assert TOKEN not in repr(endpoint)
    assert TOKEN not in str(status)
    assert str(endpoint.port) not in str(status)


@pytest.mark.asyncio
async def test_stop_is_soft(tmp_path, monkeypatch):
    marker = tmp_path / "stopped"
    monkeypatch.setenv("FAKE_HUB_MARKER", str(marker))
    hub = supervisor(tmp_path)
    await hub.ensure_started()
    await hub.stop()
    # Only a hub that saw its stdin close writes the marker; a kill would not.
    assert marker.read_text(encoding="utf-8") == "soft-stop"
    assert (await hub.status())["state"] == "stopped"


@pytest.mark.asyncio
async def test_start_timeout_reports_and_kills(tmp_path, monkeypatch):
    monkeypatch.setenv("FAKE_HUB_MODE", "silent")
    hub = supervisor(tmp_path, ready_timeout=2.0)
    with pytest.raises(HubError) as raised:
        await hub.ensure_started()
    assert raised.value.code == "hub_start_failed"
    assert not hub.running
    assert (await hub.status())["state"] == "error"


@pytest.mark.asyncio
async def test_repeated_crashes_back_off_then_give_up(tmp_path, monkeypatch):
    monkeypatch.setenv("FAKE_HUB_MODE", "crash")
    monkeypatch.setattr(service, "MAX_BACKOFF_SECONDS", 0.01)
    hub = supervisor(tmp_path)
    for _ in range(service.MAX_CRASHES):
        with pytest.raises(HubError) as raised:
            await hub.ensure_started()
        assert raised.value.code == "hub_start_failed"
    with pytest.raises(HubError) as raised:
        await hub.ensure_started()
    assert raised.value.code == "hub_unavailable"


@pytest.mark.asyncio
async def test_crash_while_running_is_noticed_and_restarted(tmp_path, monkeypatch):
    monkeypatch.setattr(service, "MAX_BACKOFF_SECONDS", 0.01)
    hub = supervisor(tmp_path)
    try:
        first = await hub.ensure_started()
        hub._process.kill()
        for _ in range(100):
            if not hub.running and (await hub.status())["state"] == "error":
                break
            await asyncio.sleep(0.05)
        assert (await hub.status())["error_code"] == "hub_unavailable"
        second = await hub.ensure_started()
        assert hub.running
        assert second.port != first.port or hub.running
    finally:
        await hub.shutdown()


@pytest.mark.asyncio
async def test_idle_hub_stops_but_not_while_viewed(tmp_path):
    hub = supervisor(tmp_path, idle_timeout=0.3)
    try:
        async with hub.viewer():
            await asyncio.sleep(0.8)
            assert hub.running
        for _ in range(100):
            if not hub.running:
                break
            await asyncio.sleep(0.05)
        assert not hub.running
    finally:
        await hub.shutdown()


@pytest.mark.asyncio
async def test_shutdown_refuses_new_starts(tmp_path):
    hub = supervisor(tmp_path)
    await hub.ensure_started()
    await hub.shutdown()
    with pytest.raises(HubError):
        await hub.ensure_started()
    assert not hub.running


@pytest.mark.asyncio
async def test_adb_endpoint_change_restarts_hub(tmp_path):
    current = [AdbEndpoint.local()]
    hub = supervisor(tmp_path, adb_endpoint=lambda: current[0])
    try:
        first = await hub.ensure_started()
        first_pid = hub._process.pid
        current[0] = AdbEndpoint.create("127.0.0.1", 5999)
        await hub.ensure_started()
        assert hub._process.pid != first_pid, first.port
    finally:
        await hub.shutdown()


@pytest.mark.asyncio
async def test_remote_adb_server_is_refused(tmp_path):
    hub = supervisor(tmp_path, adb_endpoint=lambda: AdbEndpoint.create("10.0.0.5", 5037))
    with pytest.raises(HubError) as raised:
        await hub.ensure_started()
    assert raised.value.code == "unsupported_adb_endpoint"
    assert not hub.running


@pytest.mark.asyncio
async def test_missing_node_is_unavailable_not_fatal(tmp_path):
    hub = supervisor(tmp_path, inspect=lambda: installation("node_missing"))
    assert (await hub.status()) == {
        "state": "unavailable",
        "version": "0.26.1",
        "error_code": "node_missing",
        "detail": "why",
    }
    with pytest.raises(HubError) as raised:
        await hub.ensure_started()
    assert raised.value.code == "node_missing"


def test_command_binds_loopback_and_requires_token(tmp_path):
    command = build_command(HubInstallation("node", "22.0.0", tmp_path, "0.26.1"), 4321)
    assert command[command.index("--host") + 1] == "127.0.0.1"
    assert "--require-token" in command
    assert command[command.index("--stream-source") + 1] == "scrcpy"
    assert command[command.index("--import") + 1].startswith("file:")


def test_environment_prefers_artemis_adb_and_drops_inherited_hub_settings(tmp_path):
    adb = tmp_path / "platform-tools" / "adb"
    environment = build_environment(
        AdbEndpoint.local(),
        str(adb),
        tmp_path,
        {"PATH": "/usr/bin", "EXPO_DEVICE_HUB_SESSION_TOKEN": "x", "ADB_SERVER_SOCKET": "tcp:y:1"},
    )
    assert environment["PATH"].split(os.pathsep)[0] == str(adb.parent)
    assert "EXPO_DEVICE_HUB_SESSION_TOKEN" not in environment
    assert "ADB_SERVER_SOCKET" not in environment
    assert environment["EXPO_DEVICE_HUB_STATE_DIR"] == str(tmp_path)


def _fake_hub_directory(root: Path, *, version="0.26.1", server: bytes | None = None) -> Path:
    package = root / "node_modules" / "expo-device-hub"
    (package / "dist" / "server").mkdir(parents=True)
    (package / "dist" / "server" / "cli.mjs").write_text("", encoding="utf-8")
    (package / "package.json").write_text(f'{{"version": "{version}"}}', encoding="utf-8")
    (root / "launcher.mjs").write_text("", encoding="utf-8")
    if server is not None:
        vendor = package / "vendor" / "serve-emu" / "vendor"
        vendor.mkdir(parents=True)
        (vendor / "scrcpy-server-v4.0").write_bytes(server)
    return root


@pytest.mark.parametrize(
    ("kwargs", "expected"),
    [
        ({}, "hub_not_installed"),  # scrcpy-server never fetched
        ({"server": b"tampered"}, "hub_not_installed"),
        ({"version": "0.1.0"}, "hub_not_installed"),
    ],
)
def test_installation_is_refused_unless_pinned_and_verified(
    tmp_path, monkeypatch, kwargs, expected
):
    monkeypatch.setenv("ARTEMIS_DEVICE_HUB_DIR", str(_fake_hub_directory(tmp_path, **kwargs)))
    monkeypatch.setattr(device_hub_install, "find_node", lambda: ("node", "22.1.0"))
    assert device_hub_install.inspect_installation().error_code == expected


def test_old_node_is_reported_missing(monkeypatch):
    monkeypatch.setattr(device_hub_install, "find_node", lambda: ("node", "18.19.0"))
    assert device_hub_install.inspect_installation().error_code == "node_missing"


def test_pins_match_between_python_and_installer_script():
    repository = Path(__file__).parents[3]
    prepare = (repository / "apps/device_hub/prepare.mjs").read_text(encoding="utf-8")
    manifest = (repository / "apps/device_hub/package.json").read_text(encoding="utf-8")
    assert device_hub_install.SCRCPY_SHA256 in prepare
    assert f'SCRCPY_VERSION = "{device_hub_install.SCRCPY_VERSION}"' in prepare
    assert f'"expo-device-hub": "{device_hub_install.HUB_VERSION}"' in manifest


@pytest.mark.skipif(shutil.which("node") is None, reason="Node.js is not installed")
def test_launcher_turns_stdin_close_into_sigterm(tmp_path):
    launcher = Path(__file__).parents[3] / "apps/device_hub/launcher.mjs"
    marker = tmp_path / "marker"
    cli = tmp_path / "cli.mjs"
    cli.write_text(
        "import fs from 'node:fs';\n"
        "process.on('SIGTERM', () => { fs.writeFileSync(process.argv[2], 'clean'); process.exit(0); });\n"
        "console.log('up'); setInterval(() => {}, 1000);\n",
        encoding="utf-8",
    )
    process = subprocess.Popen(
        [shutil.which("node"), "--import", launcher.as_uri(), str(cli), str(marker)],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
    )
    try:
        assert process.stdout.readline().strip() == b"up"
        process.stdin.close()
        assert process.wait(timeout=15) == 0
        assert marker.read_text() == "clean"
    finally:
        if process.poll() is None:
            process.kill()
