# Electron desktop shell

This development shell starts the installed `hz` CLI as an owned foreground child, verifies its authenticated
lifecycle and opens the actual product UI in a sandboxed Electron window. It stops that child when the app quits.
Run `uvx heinzel@latest` once to install the standard app and its default plugins. After the workspace opens,
stop that foreground session with Ctrl-C. Then, from this directory:

```sh
pnpm install
pnpm start
pnpm test
```

Run `pnpm test:native` to launch the real Electron 45 app against a temporary loopback lifecycle endpoint. On Linux,
run it in a graphical session or under Xvfb. The packaged-app variant is restricted to explicitly disposable CI
because its profile isolation is not yet verified; local native tests use the isolated development bootstrap.

To exercise the installed CLI rather than the fake lifecycle server, first run the repository's `make setup` and
`pnpm install` here, then run `HZ_REAL_CLI="$(command -v hz)" pnpm test:real-backend`. This opt-in smoke uses a
temporary Electron profile and temporary CLI home, configuration, data, state and cache directories. It verifies
authenticated lifecycle, reload, and owned-child shutdown on a fresh loopback port, and reports the installed CLI
version. It also verifies the rendered Today page, authenticated browser API access and reload, with renderer Node
access disabled. It does not test a packaged, signed or notarized app.

`HZ_REAL_CLI="$(command -v hz)" pnpm test:real-backend-crash` uses the same isolation and kills only the verified
test-owned child after the UI loads. It checks that the shell reports the unexpected stop and that the child and
its temporary listener are gone. If launch or shutdown leaves the controller's state uncertain, the harness retains
and reports the temporary profile for inspection. It does not simulate installation, update or background operation.

`HZ_JOURNEY_PYTHON="$PWD/../.venv/bin/python" pnpm test:browser-journey` is the journey of ADR 0162
(agents control the built-in browser): an agent drives the built-in browser of the real app, once as a chat turn on a scripted model that calls the tools directly and once as an outside agent over `/mcp`
with a write token. It needs the built web app (`uv run --script scripts/web_build.py build`). The app stays hidden,
and the only site is a fixture on loopback, served to the guest under two made-up public names through a test proxy,
so nothing reaches the network. It checks reading with refs, typing, an ordinary click, a form submit that waits for
the person, a click let go when the page swaps its target, refused password and card fields, refused non-public
addresses, and Stop. The Heinzel works in a tab that is never shown, which must have a real size all the same; for the
outside agent the person opens the panel on its tab. The run's last line says what size the tab had. On every third raced try the journey's own bootstrap holds the engine's press until the page has drawn its frame
of the other site, so that case does not depend on luck; it changes no command and records each use. A press that lands inside a frame of another site's
process can only be raced in a really shown window, so that part runs on Linux under Xvfb, in a container without
network. Commit the head first (after a rebase too), since the image is built from the commit:
`git archive --format=tar HEAD | docker build -f desktop/e2e/browser-journey.Dockerfile -t hz-browser-journey -`,
then `docker run --rm --network none --cap-add=SYS_ADMIN --shm-size=1g hz-browser-journey`. It does not use the product's own CONNECT broker, and it confirms through the calls the
confirmation cards make, not through their pixels.

The web head adopts its initial bearer fragment into the window's session storage, as in the browser. The native
preload exposes only lifecycle status, checks the owning main frame and exact loopback origin, and exposes no token
or generic native operation. Main-document navigation and redirects stay on that owned origin; new windows remain
blocked. A public `http(s)` link (target=_blank, `window.open()`, middle-click or a same-window link) or a `mailto:`
address (subject, body, cc and bcc only) opens in the default browser through `shell.openExternal`, at most one per
2 s per window and only within 1 s of trusted pointer, key or click input that the preload reports from the owned
main frame; a page script's click or `window.open()` without that input is denied. Local services (loopback, private, link-local and tailnet IPs, `.local`-style and single-label names),
credentials in the URL and every other scheme are denied. Notification and audio-only microphone requests require a separate native confirmation for the current
document; other permission requests remain denied. That confirmation does not establish an OS grant or prove
delivery or audio capture. These restrictions are development limitations, not a completed native permission lifecycle.

Marked public-media links use a separate trusted-click handoff: the isolated preload requires a real activated
click, and the main process validates the owning frame and a narrow immutable-raster/YouTube URL allowlist before
asking the OS browser to open it. The page has no callable opener. Failed handoffs show a message beside the link;
ordinary browser links retain their normal behavior. See [ADR 0124](../docs/adr/0124-native-public-media-links-require-trusted-clicks.md).

`pnpm test:navigation` separately exercises real Electron page navigation and redirects, including an initial
fragment-bearing redirect, against isolated temporary servers. Cross-origin destinations receive no request.
It also records trusted public-media handoffs with a stubbed OS opener, without opening a browser or contacting a
media provider. Scripted clicks, unsafe destinations and popups remain refused.

## Menu bar

The Heinzel in the menu bar opens a panel with a quick entry above the calendar, the same page the web app draws
(`?surface=menubar`). Type into **What can I help you with?** and press Return to send it to the Heinzel shown: the
last one you sent to, otherwise the most recently approved one. Shift-Return adds a line and Escape closes the panel.
**Sent** appears once the Heinzel's inbox has your message; **Open chat** shows the reply, which the host finishes
even if the panel or window closes. While the item is on, closing the window keeps Heinzel running without a Dock
icon; Quit still stops it. **Show in Menu Bar** and **Menu Bar Shortcut ⌥Space** in the app menu turn the item and its
shortcut off. The panel runs in its own sandboxed window and session; its preload can only post checked panel
messages.

## Installing on a Mac: `hz app install`

`hz app install` downloads the macOS arm64 app from the official release, checks its sha256 against the release
manifest and its build provenance, and installs `Heinzelmaennchen.app` into `/Applications`, where Finder,
Launchpad and Spotlight expect apps. It uses `/Applications` when this user can write there without a password
(administrator accounts can); it never runs `sudo` or asks for one. Otherwise it installs into `~/Applications`
and says why; once the account is an administrator, `hz app install` moves it.
`hz app install` moves an earlier `~/Applications` install into `/Applications` in one rename while the app is
closed, so there is only ever one copy. Automatic updates keep the app where it is, `hz app uninstall` removes it
from whichever folder holds it, and both commands print the real path. Heinzel Notifier stays in `~/Applications`:
it is a per-user helper that Heinzel launches itself, not an app people open. The published app is signed with this
project's Apple Developer ID and notarized by Apple. `hz app install` and automatic updates install nothing else, and
keep the present app when a download fails that check; it needs no network. A local build carries only an ad-hoc code
seal (`codesign --sign -`, no identity), because Apple silicon refuses to run arm64 code without a valid signature.

What macOS does with it (macOS 15 to 27 on Apple silicon):

- Valid seal, not quarantined: a double-click opens it. This is the default after `hz app install`, since Heinzel
  downloaded and verified the bytes itself and macOS never quarantined them.
- Published app, quarantined (`hz app install --keep-quarantine`, or a copy downloaded with a browser): macOS asks once.
- Local build, quarantined: macOS says it cannot verify the app. Choose Done, open System Settings, Privacy & Security, and click Open Anyway next to
  Heinzelmaennchen. Right-click, Open no longer skips this step on current macOS.
- Broken seal and quarantined: macOS says the app "is damaged and can't be opened" and offers only Move to Trash.
  Releases up to 0.9.26 shipped without a bundle seal and the installer quarantined them, which produced this.

`hz app doctor` reports the signature, quarantine and Gatekeeper's `spctl --assess` verdict in plain words without
launching anything (a local build is always "rejected" there; that is expected). `hz app doctor --fix`, with the
app closed, never seals a changed app: it says what is wrong and installs the published app of the same version again,
with the same check as every install. Without a network it changes nothing and says so. It also removes the quarantine
mark, but only one that Heinzel itself added.

## Local unsigned packaging

Node.js 24.19.0 and pnpm 12.15.0 are pinned by repository CI, which (`CI=true`) requires exactly that Node.js. Local
builds accept Node.js 24 or newer and print a notice when it differs from the pin. Set `HZ_DESKTOP_STRICT_NODE=1`
to require exactly 24.19.0 locally too. From this directory, run
`pnpm install --node-linker=hoisted --frozen-lockfile`, then `pnpm build` and `pnpm verify:package`. Packaging takes
the app version from the core `pyproject.toml` without editing either project's version files. The build targets the
current host by default; CI builds Linux x64 on Ubuntu and macOS arm64 on macOS. To select a target explicitly, use
`pnpm build -- linux x64` or `pnpm build -- darwin arm64`. The app is written under `desktop/dist/` with files in
ASAR; Linux emits an unpacked app directory and macOS emits an `.app` bundle. CI checks that both contain the expected
ASAR payload.

These are unsigned (ad-hoc sealed on macOS) local/CI verification artifacts. They are not notarized, published, or suitable for a trusted
production install. Gatekeeper may block macOS launches, and Linux desktop integration/package-manager installation
is not included. There is no auto-update, login item, background service, OS permission request, installer/uninstaller,
or Python runtime provisioning. The shell runs `hz ui attach --bridge-token-stdin` without a shell: it starts or
installs this computer's one owned web service when needed, prints a single verified loopback URL line and exits. The
shell passes the fragment only to the owned web UI and its browser-bridge token only on stdin. It never starts a web
server of its own, so Quit, a crash or SIGTERM, SIGINT or SIGHUP leave the service running for the next launch.
An unpackaged dev run attaches with `hz` from `PATH`, which installs or starts your own login service. To keep a
dev run off it, set `HZ_DESKTOP_DEV_CLI` to an absolute path of another CLI, such as an isolated stand-in made with
`e2e/isolated-service.mjs` (the opt-in e2e harnesses do this). Packaged apps ignore the variable.
This does not install the `hz` CLI or enable background operation; the CLI must already be installed and the
user must launch the app while it is on `PATH`.

## Workspace connections

Choose **Workspaces…** in the application menu (Shift-Command-comma on Mac) or **Workspaces** in the profile menu to switch between **This Mac** and a
private HTTPS workspace. Paste the host's private sign-in link. Recent hosts appear in the same paper-style picker
as the Swift app, with a sign-in prompt when their saved access is unavailable. **Try Again** retries a failed
renderer attachment. Confirmed session loss opens the chooser. Pause and Resume control authenticated, read-only retries on the affected row.

Remote sign-ins use OS-encrypted storage when available; otherwise the picker reports that access is remembered
only for this session. Forget removes the saved sign-in. Each opened workspace has a separate temporary browser
session. Remote pages cannot access local native tools, the local service token or another workspace's sign-in.
The managed local service keeps running across workspace switches, disconnect and app quit. iCloud sign-in sync is
available in the Swift shell only. See [ADR 0165](../docs/adr/0165-electron-workspace-switching-and-remote-isolation.md).
