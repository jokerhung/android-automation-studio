# Android Automation Studio

Android Automation Studio uses AI to automate tasks on Android phones and emulators. Describe what you want to do in natural language, then follow the execution through a web interface. Schedule recurring tasks and review results with logs and recordings.

**English** · [Tiếng Việt](README_VI.md)

![Home with the task composer and suggested tasks](docs/assets/screenshots/home.png)

---

## 🧭 Tabs

The bar at the top has one tab per page. Phones show the icons only; tablets and computers show icons and names. Private content and phone screens are blurred in the screenshots.

| Tab | Path | What it is for |
| --- | --- | --- |
| **Home** | `/` | Describe a task and run it in Flash or Pro. |
| **Workspace** | `/workspace/` | Follow a task: logs, plan, notes, usage, history and replay. |
| **Remote** | `/remote/` | See and control one Android device. [Details](#remote-phone-and-live-view) |
| **Farm** | `/phone-farm/` | Run one test prompt on several devices. [Details](#farm-phone-farm) |
| **Tester** | `/test-plan/` | Keep test cases and run them on a phone. [Details](#tester-test-plan) |
| **Schedule** | `/task-schedule/` | Run saved tasks on a recurring schedule. |
| **Settings** | `/settings/` | Models, API keys, devices, language and theme. |

### Workspace

![Three-column Workspace with private session content redacted](docs/assets/screenshots/workspace.png)

### Remote

![Remote tab with a framed emulator screen, the control rail and the device status; the screen content is blurred](docs/assets/screenshots/remote.png)

### Farm

![Farm tab with the prompt box, the toolbar with paging and four emulators with their run status; the prompt and screen contents are blurred](docs/assets/screenshots/farm.png)

### Tester

![Test suite on the Tester tab with run options, progress and the test case table; project names, the package and case contents are blurred](docs/assets/screenshots/tester.png)

### Schedule

![Task schedules with private names, instructions and recipients redacted](docs/assets/screenshots/task-schedule.png)

---

## ⚡ Quick Start

Run the command for your operating system:

**Windows (PowerShell):**

```powershell
irm https://raw.githubusercontent.com/jokerhung/android-automation-studio/main/install.ps1 | iex
```

**Linux / macOS (Bash):**

```bash
curl -fsSL https://raw.githubusercontent.com/jokerhung/android-automation-studio/main/install.sh | bash
```

Then open **[http://localhost:8009/](http://localhost:8009/)** or the URL printed by the installer.

See [installation details and release status](docs/installation.md).

---

## ✨ 10 Superpowers

- 🤖 **Natural-language Android automation** — describe a goal and execute it on an authorized phone or emulator.
- ⚡ **Flash and Pro modes** — reactive execution for simple tasks, or planning and verification for complex workflows.
- 🖥️ **Live execution workspace** — action cards, logs, plans, notes, usage and task history in one view.
- 🎬 **Recording and replay** — review device media, recorded steps and video with timeline and speed controls.
- 📅 **Recurring task schedules** — interval, daily and weekly runs with timezone selection, previews and history.
- 🧠 **Configurable AI providers** — choose default/fallback models, API keys or the local OpenAI ACP bridge described below.
- 📱 **Android device tools** — local/remote ADB, emulator controls, and a Remote Phone page with a real-time H.264 screen and touch control.
- 🧩 **Phone farm** — run one test prompt on several devices from the **Farm** tab and compare their screens and results.
- 🧪 **Test case management** — organise projects, suites and cases in the **Tester** tab, run them on a phone and import or export Excel.
- 🔌 **MCP integration** — expose automation capabilities to compatible AI assistants through the inherited ARTEMIS MCP server.

---

## 🛡️ Security Architecture

```mermaid
flowchart LR
    Browser["Browser: Next.js static UI"] -->|"Local or LAN HTTP"| API["FastAPI backend"]
    MCP["Compatible AI assistant / MCP"] --> Runtime["ARTEMIS automation runtime"]
    API --> Runtime
    API --> Config["Local settings and credentials"]
    Runtime -->|"Task text and device observations"| AI["Configured AI provider / local ACP bridge"]
    Runtime -->|"Authorized ADB"| Android["Android phone or emulator"]
```

---

## 📂 Project Structure (Monorepo)

| Path | Purpose |
| --- | --- |
| `artemis/` | Python automation runtime, agents, device drivers, services and CLI |
| `apps/admin_console/` | FastAPI web/API server and administration routes |
| `apps/showcase_next/` | Next.js / TypeScript web interface with shadcn/ui; static export in `out/` |
| `apps/device_hub/` | Pinned `expo-device-hub` runtime behind Live View and Remote Phone |
| `packages/artemis-client/` | Python client SDK, managed as a uv workspace package |
| `mcp_server/` | MCP server integration for compatible AI assistants |
| `scripts/` | Bootstrap, build, lifecycle and verification helpers |
| `config/` | Configuration resources |
| `docs/` | Installation guides, deployment notes and screenshots |
| `tests/` | Automated checks for the backend and integrations |
| `playground/` | Container and backend experiments |

### Development Setup

#### Prerequisites

- Git.
- Python **3.12+**, managed through [uv](https://docs.astral.sh/uv/).
- Node.js **20.9+** and npm, for building the frontend and for running Live View / Remote Phone; the repository CI uses Node **22.22.3**.
- An Android phone with **USB debugging enabled and authorized**, or a running Android emulator.
- ADB for device connectivity; scrcpy/FFmpeg for recording-related capabilities.
- Credentials for the AI provider you intend to use.
- Internet access for initial dependency installation and cloud AI requests.

The startup scripts try to discover or install missing tools, initialize `.env` if absent, synchronize Python dependencies, and build the frontend when necessary. Installation can require permission or fail on an unsupported environment. Review prompts, including the optional IDE/MCP installation.

#### Windows — PowerShell

**Quick start:**

```powershell
git clone https://github.com/jokerhung/android-automation-studio.git
cd android-automation-studio
.\start.bat
```

**Explicit build and run** — after installing the prerequisites:

```powershell
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
uv sync --locked
npm.cmd ci --prefix apps/showcase_next
npm.cmd run build --prefix apps/showcase_next
npm.cmd ci --prefix apps/device_hub
node apps/device_hub/prepare.mjs
uv run python -m artemis ui --port 8009 --open
```

To use another port or skip opening a browser:

```powershell
.\start.bat -Port 8010 -NoOpen
```

**Run as a background daemon, or stop it** — `start.bat` forwards its arguments to `scripts/start.ps1`, which can also launch the server detached from the console (via `artemis restart --daemon`) and stop the identity-verified daemon on a port:

```powershell
.\start.bat -Daemon      # build (if stale) + run detached in the background
.\start.bat -Stop        # stop the running server, no build
```

**Rebuild the frontend and restart** — `scripts/rebuild.ps1` always rebuilds the Next.js Showcase UI (unlike `start.bat`, which only rebuilds when sources changed) and then restarts the unified API + GUI server:

```powershell
.\scripts\rebuild.ps1            # rebuild + run in this console (foreground)
.\scripts\rebuild.ps1 -Daemon    # rebuild + run detached in the background
.\scripts\rebuild.ps1 -Stop      # stop the server, no rebuild
.\scripts\rebuild.ps1 -Port 8010 -NoOpen
```

Both scripts stop and start the server through Artemis's own identity-verified lifecycle commands (`artemis ui --restart`, `artemis restart --daemon`, `artemis stop`), never by killing a PID found on the port directly.

#### macOS

Install the prerequisites, connect an authorized device, then:

```bash
git clone https://github.com/jokerhung/android-automation-studio.git
cd android-automation-studio
bash start.sh
```

For an explicit build and run:

```bash
[ -f .env ] || cp .env.example .env
uv sync --locked
npm ci --prefix apps/showcase_next
npm run build --prefix apps/showcase_next
npm ci --prefix apps/device_hub
node apps/device_hub/prepare.mjs
uv run python -m artemis ui --port 8009 --open
```

macOS setup can use Homebrew if available. Windows sign-in startup/tray integration does not apply to macOS.

#### Linux

Install the prerequisites, ensure your user has permission to access the Android USB device, then:

```bash
git clone https://github.com/jokerhung/android-automation-studio.git
cd android-automation-studio
bash start.sh
```

For an explicit build and run:

```bash
[ -f .env ] || cp .env.example .env
uv sync --locked
npm ci --prefix apps/showcase_next
npm run build --prefix apps/showcase_next
npm ci --prefix apps/device_hub
node apps/device_hub/prepare.mjs
uv run python -m artemis ui --port 8009 --open
```

Linux setup can use the available package manager or supported user-space fallbacks. USB permissions/udev configuration may need manual setup. For a headless session or a different port:

```bash
bash start.sh --port 8010 --no-open
```

#### Remote Phone and Live View

`/remote/` (the **Remote** tab) shows and controls one Android device; the **Live** tab in Workspace is view-only and follows the device of the selected session. Video is H.264 from scrcpy through [`expo-device-hub`](https://github.com/expo/expo-device-hub) (MIT), which ARTEMIS starts on demand on loopback only and reaches through a filtering proxy.

- **Requirements:** Node.js 20.9+ at runtime and the pinned packages in `apps/device_hub`. The start scripts and installers run `npm ci` there, then `node prepare.mjs`, which downloads `scrcpy-server` 4.0 and verifies its published SHA-256. `uv run artemis doctor` reports the state. Without them only the live screen is unavailable.
- **Controls:** click, press and hold, drag, mouse wheel, and the physical keyboard after enabling keyboard capture. A rail beside the framed phone has Back, Home, Recents, Power, save screenshot (the current frame, at stream resolution), show/hide the phone frame and full screen. While a task owns the device the page is view-only.
- **Vietnamese and other non-ASCII text, and Ctrl/⌘+V paste:** these need the ARTEMIS Accessibility Helper to be installed and enabled on the phone (Remote Phone does not install it). The text is pasted through the phone's clipboard, **overwriting what was there**. Plain ASCII typing needs no helper. Without the helper the page shows no notice: typed non-ASCII characters are dropped, and pasted text containing them is not pasted.
- **Access:** control follows the server bind address. A server listening beyond loopback (the installer's default) lets everyone who can open the console control the phone; use `--local-only` or a trusted network.
- **ADB:** the ADB server must run on the same computer as ARTEMIS; a remote ADB server is not supported for the live screen.
- Over plain HTTP on a LAN address the browser falls back from WebCodecs to Media Source Extensions, with somewhat higher latency. Safari on iOS has not been tested.

#### Farm (Phone Farm)

`/phone-farm/` (the **Farm** tab) runs one test prompt on several Android devices connected through ADB. It is for testing software, not for generating automated engagement on social networks.

- **Grid:** devices in pages, 6 per page by default (1, 2, 4, 6, 8 or 10, remembered by the browser). On a screen at least 900 px wide, up to 4 devices share one row and 6, 8 or 10 fill two rows. Only the visible page streams, view-only. Screens can be hidden; tasks keep running. All viewers of the server share a limit of 12 live screens.
- **Run:** select devices (the selection survives page changes), write the prompt, choose Flash or Pro and how many devices run **at the same time** (default 2, at most 20), press **Run task** and confirm. Each selected device runs the prompt once; a waiting device does not reserve anything until its turn. One batch runs at a time, for at most 50 devices.
- **Video:** farm runs save **no screen video** unless you tick **Save video** (not remembered between visits). Without it the video analysis tool is also off and the replay has no video; saving needs scrcpy and ffmpeg on the server. Tasks started elsewhere keep the server's video setting.
- **Results:** the run status and the test verdict are separate. **Done** only means the task ran to the end. **Passed** requires Pro with every check passed; **Not passed** means a failed check or a failed run; everything else, including every finished Flash task, is **Unverified** because the agent reports on itself. State in the prompt when the test passes.
- **Stop:** while a batch runs, the **Run task** button turns into **Stop batch**, and back when the batch ends. **Stop batch** stops only the batch's tasks; the Workspace "stop all" also ends the batch. After a server restart unfinished devices show **Interrupted** and are not restarted.
- **Cost and access:** model cost grows with the number of devices, and the prompt acts on every selected device, so use test devices and test accounts. Whoever can open the console can start a batch; see **Access** above.
- **Network devices** added with `adb connect` are forgotten when the ADB server restarts; connect them again.

#### Tester (Test Plan)

`/test-plan/` (the **Tester** tab) keeps test cases and runs them on a phone. The **List Project** page shows projects as cards; each project has test suites, and each suite has test cases with **ID, Step, Expected, Result and Reason**. The path at the top of a project or suite page leads back.

- **Run:** choose a suite, a phone and **Flash** or **Pro**, then press **RUN** and confirm. Cases run one after another, each as its own task with its own session; the next case starts only after the previous one ended and was judged. Closing the page does not stop the run. Suites on **different** phones run in parallel; one phone and one suite take one run at a time. A case that takes longer than 10 minutes is stopped. If the phone stays disconnected for 30 seconds during a case, the case is stopped as an **Error** and the rest of the run is cancelled.
- **App under test:** not specified, an installed **package**, or an uploaded **APK** (`.apk` only, up to 500 MB; `.aab`, `.apks`, `.xapk` and split APKs are not supported). An APK is installed once per run with `adb install -r`. ARTEMIS never uninstalls and never downgrades, because both can delete app data; on such a conflict the run fails and runs no case. **Grant permissions when installing** is off by default. Uploaded files are deleted a day after their last use.
- **Between cases:** **Leave as is** continues from the previous screen. **Force-stop the app** runs `am force-stop` before every case, the first one included; it does not clear data.
- **Results:** **OK**, **NG** (the app did not do what was expected), **Undetermined** (the case ran but the evidence is not enough) or **Error** (it could not run: device lost or locked, model failure, time limit, installation failure). Missing or contradictory data is never OK. With **Flash** the model judges its own run, so read OK as a self-assessment. With **Pro** the result comes from the checker. Model judgements can be wrong: open the session from a case to check the evidence. Say in **Step** where to start, and make **Expected** something visible on screen.
- **History:** each run keeps its own copy of the cases with their results. **Latest run** puts the newest results on the cases as they are now; a case edited since then does not show its old result. **History** opens an earlier run as it ran. Deleting a suite or project also deletes its runs.
- **Excel:** import and export use one `.xlsx` template with a `TestCases` sheet (`ID`, `Step`, `Expected`, `Result`, `Reason`, `Status`); download the blank template from the suite page. Import reads only `ID`, `Step` and `Expected`, previews the changes, offers **Merge** or **Replace all**, and imports nothing if any row is wrong (500 cases per suite, 5 MB). An export can be edited and imported again; it can also export an earlier run as it ran.
- **Video** is not saved unless you tick **Save video**.
- **Access, privacy and cost:** access is the same as for **Remote Phone**. With a server listening beyond loopback, anyone who can open the console can run suites and **install APKs on your phones**; set `ARTEMIS_TEST_PLAN_APK_UPLOAD=0` to turn uploads off, and use only trusted networks. Step and Expected are sent to the model, kept in logs and written to exports, so use test accounts. Every case costs one agent run.

#### Open the application and configure it

The startup scripts default to **[http://localhost:8009/](http://localhost:8009/)**. Direct CLI lifecycle commands may have a different default, so specify `--port 8009` explicitly.

1. Open **Settings → Models** and set the provider, default/fallback models, API key and optional custom URL. Follow the confirmation before saving/restarting the service.
2. Open **Settings → Android** and verify the device connection.
3. Check prerequisites in **System & Environment**.
4. Return to **Home**, enter a task, and select **Flash** or **Pro**.

Do not overwrite an existing `.env` when upgrading. Never commit credentials or include real passwords in screenshots or public issues.

SMTP passwords use AES-256-GCM in SQLite with a separate key at `%APPDATA%\Artemis\secrets\smtp-aes-gcm.key` (Windows), `~/Library/Application Support/Artemis/secrets/smtp-aes-gcm.key` (macOS), or `${XDG_CONFIG_HOME:-~/.config}/Artemis/secrets/smtp-aes-gcm.key` (Linux). Back up both the database and key securely. New saves do not depend on the Windows login password. If an old DPAPI password cannot be read, the Email form still shows its settings so you can enter and save a replacement password.

The production frontend is a **static export** in `apps/showcase_next/out`, served by FastAPI on the same origin as the API. It does not require a separate Next.js/Node server. Rebuild after frontend changes, then hard-refresh the browser.

#### Build packages and run checks

From the repository root, after building the frontend:

```bash
uv build --package artemis-client --wheel
uv build --package artemis --wheel --sdist
```

Artifacts are written to `dist/`. The ARTEMIS package includes the built frontend; these are Python distributions, not native desktop installers.

```bash
npm run lint --prefix apps/showcase_next
npm run typecheck --prefix apps/showcase_next
npm test --prefix apps/showcase_next
npm run budget:check --prefix apps/showcase_next
```

See [Next.js-only deployment notes](docs/nextjs-only-cutover.md) for packaging details. The commands describe the platform-specific workflows; they are not a claim that every OS/device combination has been validated.

---

## 📄 License

[Apache License 2.0](LICENSE). Free to use, modify and distribute, including commercially, subject to the license terms.

Android Automation Studio is an independently maintained derivative **cloned from [Google's ARTEMIS project](https://github.com/google/artemis)**. Credit for the original ARTEMIS code and architecture belongs to Google and the upstream contributors. This repository is not an official Google release and does not claim Google endorsement.

- **This repository:** [jokerhung/android-automation-studio](https://github.com/jokerhung/android-automation-studio)
- **Original project:** [google/artemis](https://github.com/google/artemis)
- **License:** [Apache 2.0](LICENSE), with upstream notices retained. Inherited code also includes contributions from [Minitap, Inc.](https://github.com/minitap-ai/mobile-use); third-party components retain their own licenses.
