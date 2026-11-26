// Fetches the scrcpy server that expo-device-hub pushes to the phone and runs there.
//
// The hub would otherwise download it on first use without verifying it, so the
// installers run this after `npm ci`, and ARTEMIS refuses to start the hub unless
// the file matches the checksum published with the scrcpy release
// (https://github.com/Genymobile/scrcpy/releases/download/v4.0/SHA256SUMS.txt).
// Keep SCRCPY_VERSION and SCRCPY_SHA256 in step with artemis/runtime/device_hub_install.py.
import { createHash } from "node:crypto";
import { existsSync, mkdirSync, readFileSync, renameSync, rmSync, writeFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const SCRCPY_VERSION = "4.0";
const SCRCPY_SHA256 = "84924bd564a1eb6089c872c7521f968058977f91f5ff02514a8c74aff3210f3a";

const here = dirname(fileURLToPath(import.meta.url));
const vendor = join(here, "node_modules", "expo-device-hub", "vendor", "serve-emu", "vendor");
const target = join(vendor, `scrcpy-server-v${SCRCPY_VERSION}`);
const sha256 = (bytes) => createHash("sha256").update(bytes).digest("hex");

if (!existsSync(join(here, "node_modules", "expo-device-hub", "package.json"))) {
  console.error("expo-device-hub is not installed. Run `npm ci` in apps/device_hub first.");
  process.exit(1);
}

if (existsSync(target) && sha256(readFileSync(target)) === SCRCPY_SHA256) {
  console.log(`scrcpy-server v${SCRCPY_VERSION} is present and verified.`);
  process.exit(0);
}

// A mirror may be used (same release layout); the checksum still has to match.
const base = (
  process.env.SERVE_EMU_SCRCPY_BASE_URL || "https://github.com/Genymobile/scrcpy/releases/download"
).replace(/\/+$/, "");
const url = `${base}/v${SCRCPY_VERSION}/scrcpy-server-v${SCRCPY_VERSION}`;

let bytes;
for (let attempt = 1; attempt <= 3 && !bytes; attempt++) {
  try {
    const response = await fetch(url, { signal: AbortSignal.timeout(60_000) });
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    bytes = Buffer.from(await response.arrayBuffer());
  } catch (error) {
    console.error(`Download attempt ${attempt} failed: ${error.message}`);
    if (attempt < 3) await new Promise((resolve) => setTimeout(resolve, 2000 * attempt));
  }
}
if (!bytes) process.exit(1);

const actual = sha256(bytes);
if (actual !== SCRCPY_SHA256) {
  console.error(`Checksum mismatch for scrcpy-server v${SCRCPY_VERSION}: got ${actual}. File discarded.`);
  process.exit(1);
}

mkdirSync(vendor, { recursive: true });
const temporary = `${target}.download`;
writeFileSync(temporary, bytes);
rmSync(target, { force: true });
renameSync(temporary, target);
console.log(`scrcpy-server v${SCRCPY_VERSION} downloaded and verified.`);
