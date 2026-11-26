// Loaded with `node --import` in front of the expo-device-hub CLI.
//
// 1. Soft stop. On Windows `terminate()` is a hard kill that leaves `adb forward`
//    entries behind. ARTEMIS closes the hub's stdin instead, and we run the CLI's
//    own SIGTERM handler. The pipe also closes when the ARTEMIS process dies, so
//    the hub never outlives its server.
// 2. Windows emulators. The hub spawns them detached with a visible console, and
//    closing that console kills the emulator. The spawn patch is adapted from
//    T3 Code (apps/server/src/device/deviceHubNodeArgs.ts), MIT License,
//    Copyright (c) 2026 T3 Tools Inc.
import childProcess from "node:child_process";
import { syncBuiltinESMExports } from "node:module";
import { basename } from "node:path";

const SHUTDOWN_DEADLINE_MS = 10_000;

let stopping = false;
const stop = () => {
  if (stopping) return;
  stopping = true;
  // `emit` returns false when the CLI has not registered its handler yet.
  if (!process.emit("SIGTERM", "SIGTERM")) process.exit(0);
  setTimeout(() => process.exit(1), SHUTDOWN_DEADLINE_MS).unref();
};
process.stdin.on("end", stop);
process.stdin.on("close", stop);
process.stdin.on("error", stop);
process.stdin.resume();

if (process.platform === "win32") {
  const spawn = childProcess.spawn;
  childProcess.spawn = function (command, ...args) {
    if (typeof command === "string" && basename(command).toLowerCase() === "emulator.exe") {
      const index = Array.isArray(args[0]) ? 1 : 0;
      args[index] = { ...args[index], detached: false, windowsHide: true };
    }
    return Reflect.apply(spawn, this, [command, ...args]);
  };
  syncBuiltinESMExports();
}
