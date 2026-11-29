# README screenshots

Home, Workspace, Remote, Farm, Tester and Schedule (task-schedule.png) were
captured on 2026-11-29 from the real application at http://localhost:8009/.
These are the six images displayed in the root README. English UI, dark theme,
1440×960 viewport.
Private task text, session history, test project and case contents, package
names, email recipients, device media and live screen contents are blurred in
the disposable browser before capture. Screen contents are blurred for
emulators too, because they can reveal a location. The script never opens the
live screen of a physical phone and blurs its serial number and tile.
Emulator model names and serials stay readable.
The older settings.png and new-schedule.png are retained but not displayed.
Screenshots are not mocked UI or AI-generated images.

The capture script uses an isolated browser profile, only allows read-only API
requests and selects an existing session for the Workspace screenshot. The
Tester picture is the first suite of the first project. Remote and Farm need a
connected emulator; they open its live screen without sending any input.
It does not start tasks, send email, change backend settings or modify the user's
browser preferences. Review every screenshot for sensitive content before publishing.

To refresh, start the app on port 8009, then from apps/showcase_next run:

```text
node scripts/capture-readme.mjs
```

Pass a directory, for example `node scripts/capture-readme.mjs ../../tmp-shots`,
to review the pictures before they replace the ones here.

Playwright requires a browser. Set PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH to a local
Chrome/Chromium executable if Playwright's Chromium is not installed.
