---
status: proposed
date: 2026-10-24
implementation: built
decision-makers: maintainer
amends: 0039, 0043
amends-0039: a fixed port and paired devices
amends-0043: notifications in the web app
amended-by: 0058, 0078, 0084, 0117, 0166, 0255
related: 0019, 0020, 0027, 0030
implemented-by: 72
---

# 0046: An installable web app on a fixed port, with paired devices and notifications from its service worker

## Context and Problem Statement

The web head ([ADR 0039](0039-a-web-head-a-react-app-served-by-the-api-head.md)) listens on a random port with a token
per process, kept in `sessionStorage`. That makes every `hz ui` a new origin and every new tab a new link, so the app
can't be installed: a progressive web app is bound to its origin, and an icon in the Dock that reopens to "open the link
`hz ui` printed" is no app. Notifications ([ADR 0043](0043-desktop-notifications-one-policy-shown-once.md)) need the
web app to show them while it is open, and the native notifier needs a stable address for a click to open. The
maintainer asked for an installable app with notifications.

## Decision Drivers

- Localhost only, nothing sent home (ADR 0027): no web push, no third-party host, the CSP stays `'self'`.
- A token a web page can't forge or make the browser send (ADR 0039): a header, never a cookie or a URL query.
- Reopening the installed app from the Dock must just work while `hz ui` runs.
- Whatever is kept on disk or in the browser must be revocable, and a leak of the state directory must not leak a
  working credential.

## Considered Options

- **A fixed default port, a per-device token minted with the session token, kept by the app, stored hashed and
  revocable; a service worker for notifications and the app's shell** (chosen)
- **Keep the per-process token in `localStorage`**: dies with every `hz ui`, so the Dock icon still needs a new link.
- **A cookie**: sent by the browser on its own, so it brings CSRF back (ADR 0039).
- **A long-lived token in the configuration file**: one secret for every browser, not revocable per device, readable
  by anything that reads the configuration.
- **Web Push**: the browser vendor's push service relays every notification over the internet (ADR 0043).

## Decision Outcome

Chosen option: **a fixed port, paired devices, a service worker**, because the installed app keeps its origin and its
credential, each device can be revoked on its own, and nothing new crosses the machine's boundary.

- **The port.** `hz ui` listens on `[hz] ui_port` (8737), on 127.0.0.1 only, user scope (a project's `hz.toml` can't
  set it); `--port 0` still picks a free one for a throwaway session. The Host, Origin and `Sec-Fetch-Site` checks are
  unchanged. A second `hz ui` on the same port fails with "is `hz ui` running already?".
- **Paired devices** (amends ADR 0039's token model). `hz ui` still makes a session token per process and opens the
  browser with it in the URL fragment. With that session token, and only with it, the app asks once for a device token
  (`POST /api/_web/device`, outside the OpenAPI schema, behind the API's middleware) and keeps it in `localStorage`.
  Every later `hz ui` accepts it as `Authorization: Bearer`; the session token comes first when a tab has one.
  - A device token is `hzd_` and 32 random bytes. Only its SHA-256 is stored, in `state_dir/web/devices.json` (0700
    directory, 0600 file, written atomically under a lock), with the name the app gave (browser, system, installed or
    not; cleaned and bounded), when it was paired and when last used (to the hour). At most 20.
  - A device token never mints another one (403); the session token can. Lookups compare digests with
    `hmac.compare_digest`.
  - `hz ui --devices` lists them, `hz ui --revoke ID` (or `all`) unpairs; the app's Settings can unpair itself
    (`DELETE /api/_web/device`); a refused device token is dropped by the app, so the next link pairs again.
  - Removing a device also ends what it has open. A terminal, an event stream and an MCP stream (for its own token)
    outlive the check of the request that opened them, and the removal may come from another process, so the server
    asks again every second while one is open and closes it; when the store can't be read, after 30 seconds
    (`heads/web/_removed.py`). A browser on another computer or phone lets go of the link's session token once it is
    paired, so its tab ends with the device too. The native apps and browsers on hz's own computer keep it.
  - A device token unused for 30 days stops working, and its record goes a day later; pairing again takes a link from
    `hz ui`.
  - Trade-off, accepted: a device token lives until it is revoked or goes unused, in the browser profile's storage,
    where any script of this origin could read it, which the CSP limits to the app's own. Someone with the person's
    browser profile can use the app while `hz ui` runs, as they could with the person's terminal. And because the
    origin is now fixed, a process that binds `127.0.0.1:<ui_port>` while `hz ui` isn't running (another local user,
    a stray dev server) is that origin to the browser: the Dock icon or a notification's click would load its page,
    which could read the device token. The expiry, `hz ui --revoke` and the doctor-visible list bound the damage; a
    machine shared with people you don't trust shouldn't pair a browser. The per-process token had no such window but
    made installing impossible.
- **The app is installable.** `manifest.webmanifest` (Heinzelmännchen, `hz`, standalone, `#181818`, icons 192, 512 and
  maskable 512 made from Heinzel Notifier's `heinzel.svg` (one Heinzelmännchen on white; the swarm is the logo, not an icon), an apple-touch-icon), `favicon.svg` and `favicon.ico`.
  "Install app" uses `beforeinstallprompt` on Chrome and Edge; Safari gets the line "File > Add to Dock". The CSP adds
  `worker-src 'self'`; `sw.js` and the manifest are served with `Cache-Control: no-cache`.
- **The service worker** (`sw.js`, same origin, scope `/`, no inline script): it caches the app's shell (the page,
  hashed assets, the manifest and an icon) so the installed app opens even while `hz ui` isn't running, and never
  caches API data; old caches go after a new version activated (best effort, "Bounded waits" below). It shows notifications with
  `registration.showNotification`; a click focuses an open window of the app and routes it, or opens one, at the
  notice's route with `?event=<id>`. Paths are this app's only.
- **Notifications in the app** (amends ADR 0043). `GET /api/system/notify/stream` is server-sent events read with
  `fetch` and the Bearer header, never `EventSource` with a token in the URL. A tab with notifications turned on (the
  browser's permission is asked from that switch or the test button, never on page load) opens it with
  `?popups=true`, claims due notices, pops them up through the service worker and acknowledges them; otherwise it only
  refreshes the list. "Send a test notification" records a test notice and, with `hz system notify test --native`,
  pops it up through the native notifier at once (it may let macOS ask, a person pressed the button; so `test` is for the CLI and the
  web head, not MCP), and through the browser too. The native notifier's click opens `http://127.0.0.1:<ui_port><route>?event=<id>`.

### Consequences

- Good: an icon in the Dock that opens Heinzelmännchen in its own window, with notifications, while `hz ui` runs.
- Good: each browser is a revocable device; the state directory holds digests, not tokens.
- Bad: a credential that outlives the process, in the browser; accepted above, with revocation.
- Bad: one fixed port to keep free; `--port` and `[hz] ui_port` move it, which makes installed apps a new origin.
- Neutral: the app still needs `hz ui` running; starting it on login is the daemon's to offer later.

### Confirmation

- `tests/integration/runtime/client/web_devices_test.py`: pairing with the session token only; device tokens open the app and are
  stored as digests (0600/0700); unknown, malformed and revoked tokens are refused; the REST head's refusals apply to
  device tokens; `hz ui --devices` and `--revoke`; bounded, cleaned names; a damaged file accepts nothing.
- `tests/integration/notify_stream_test.py`: the stream's refusals and what it sends with and without `popups`.
- `tests/integration/web_security_test.py`: the CSP with `worker-src 'self'`, the manifest's type and the worker's
  cache header.
- `web/src/notifications/notifications.test.tsx`, `web/src/pwa/pwa.test.ts`: the permission asked only from a click,
  the test button, notifications through the service worker with the notice's path, pairing and dropping refused
  device tokens, the install states.

## More Information

- Later: `hz ui` started at login by the daemon's unit, so the Dock icon always finds it.

**A splash screen while hz starts.** The app shows a splash from
the first paint until it is ready, in the person's last theme and mode, and the fix instead of a spinner when hz
doesn't answer.

- **What it shows.** The theme's branding (its logo through an `<img>`, or the app's own icon file, `/favicon.svg`, and
  its name, so new artwork reaches the splash unchanged), hz's
  version, one line for what is happening ("Starting…", "Connecting to hz…", "Signing you in…", "Restarting hz…",
  "Reconnecting to hz…") in a `role="status"` region, and a progress bar (one element, `#splash-progress`, that an animation file can replace) which holds still for reduced motion. It stays
  at least 300 ms and fades out in 200 ms once hz answered with the token accepted and the theme is applied. After 8 s
  without an answer it shows what to do: hz ui isn't running, or it no longer accepts this page's token, with the
  command. It comes back over the app on `POST /api/restart` and when hz stops answering, and leaves the person where
  they were. The state machine is `web/src/splash/machine.ts`.
- **Before React.** `web/index.html` holds the splash's markup, its critical CSS and one small inline script that reads
  the mode (`hz.theme`) and a snapshot of the last theme (`hz.splash`: four colours, the font stack and the logo's URLs,
  each checked against the grammar of ADR 0044 again, and the version) from `localStorage`, inside `try`, so a page
  with storage disabled paints the default theme. The web app writes the snapshot whenever the theme changes.
- **The CSP** allows that one script by its hash (`'sha256-…'` in `script-src`, `SPLASH_SCRIPT` in the web head), not by
  `'unsafe-inline'`: every other inline script stays refused, and a changed script fails a test until the hash changes
  with it. The splash's CSS is inline under the existing `style-src 'unsafe-inline'` (ADR 0045's reason, the terminal).
- **The installed app.** The manifest's `background_color` and `theme_color` are the default theme's dark background,
  the one colour a manifest can hold; the page's `theme-color` follows the mode and the last theme.
- **Confirmation**: `web/src/splash/*.test.ts(x)` (the machine's phases and timings, the inline script with storage
  disabled and with values that fail the grammar, reduced motion, the fix, axe), `tests/integration/web_security_test.py`
  (the hash matches the script, no other inline script is allowed), `tests/integration/web_pwa_test.py` (the colours
  agree with the default theme) and `tests/e2e/web_ui_test.py` (the splash with a slow API in light and dark, gone by
  itself, and the fix when hz is gone).

**Bounded waits in the service worker.** No page request waits on `sw.js` without a bound; the offline
page stays.

- **Why.** While a new build's worker is "activating", every page request of the origin waits for it to become
  "activated". The worker held activation on dropping the old builds' caches (`caches.keys`, `caches.delete`) and on
  `clients.claim()`, with no bound: a Cache Storage call that never settled stalled every navigation until the browser
  gave up, in WebKit and in Chromium alike. A worker stuck "installing" does not stall navigations.
- **Activation** holds only on the claim, bounded at `CLAIM_MS` (3 s). The old builds' caches go after activation, best
  effort; a worker stopped first leaves them to the next build's activation. Nothing is dropped while a newer build is
  installing or waiting, and a build whose own cache an older build's late cleanup deleted fetches its shell again
  (checked by its offline page, since a lookup in between creates an empty cache of the same name).
- **A page request** races the network against `NAVIGATION_MS` (15 s), then answers with this build's offline page,
  which reloads itself once hz answers. Without an offline page it ends with the browser's own network error
  (`Response.error()`), never with an unanswered `respondWith`. Any answer from hz, an error page too, is served as it
  is.
- **The browser asks, not the worker.** hz answers a page by the headers the browser sends with it, and a request the
  worker makes carries the worker's own. So activation turns on navigation preload (bounded like the claim), and the
  worker only hands on what hz answered the browser. It never asks for a page itself. Without the browser's answer it
  gives `/again.html`, which asks for the page once more, past the worker (`hz-probe`). hz answers with the same page
  when a page request comes in the mode `same-origin`: only a worker of a build before this one, or a page's own code,
  asks so. The app that opens then brings this build's worker, and nobody has to do anything. Whatever loads itself
  again this way, or once hz is back, only opens: words to send are taken off its address. A page request given up on
  after 15 s can't be aborted any more; the browser ends it with the navigation. All this decides who may open a page.
  What an address may make the open app do is for the app to decide
  ([0170](0170-native-actions-and-chat-links-contract-v1.md)), whoever opened it.
- **Cache lookups** for the offline page and `/assets/` are bounded at `CACHE_MS` (3 s); one that fails or doesn't answer
  is a miss.
- **Where 15 s comes from.** Measured on the Mac mini at a load average of 8 to 12 (8 rounds, isolated profiles,
  `hz ui serve` from a checkout): the first answer came 0.9 to 2.9 s after the start, and a stopped server's replacement
  on the same port answered 1.6 to 2.6 s after the stop. While hz is down the connection is refused and the offline page
  shows at once; the bound only matters when hz holds the connection without answering. 15 s is five times the slowest
  start, and stays under the 18.7 s after which WebKit ended an unanswered page request by itself without a worker.
- **Confirmation**: `web/src/pwa/bounds.test.ts` (each bound with fake timers; the bounds keep their order against the
  measurements) and `web/e2e/sw-activation-bound.mjs` through `tests/e2e/sw_activation_bound_test.py` (a new build whose
  cleanup never answers, in WebKit and Chromium: a navigation during the update is answered; the worker before this
  change stalls it).

**Removing a device removes all of it**: its device token, the session its page was opened with, what it has open, and
the access tokens made there.

- **A session belongs to the devices whose pages hold it.** Whoever pairs with a session (`POST /api/_web/device`), or
  says which paired device it is already (`PUT`), ties the two. Once one of these devices is removed the session is
  refused, so the page can't pair itself again, and what was opened with it ends within seconds (`_removed.py`). Other
  pages that shared the link go on with their own device token; this Mac's app and `hz ui open` ask for the new link.
- **A link that is handed on has a token of its own** (`hz ui open`, "Copy sign-in link": `POST /api/_web/link`), so few
  pages share one. It also ends with the devices of the page that made it. A browser that only has its own key makes
  none: its link opens the page without a sign-in, and the page says so.
- **A link nobody paired with ends**: after an hour, with a restart, and with `hz ui serve --revoke all`. It is access no
  list shows, and it may sit in an old message. The page makes the link it offers again before the hour is over. Only
  the server's own token, which this computer's app and commands ask for each time, has no hour; `--revoke all` ends it
  too, and the next `hz ui open` gets a new one.
- **Room for 50.** Beyond it the oldest link nobody holds goes, else the oldest whose devices all hold another one, so a
  browser that opens a link every day only replaces its own. If each is somebody's only one, no link is made, and hz says
  so and how to remove a device. The link just made always works.
- **The one exception** is the sign-in this Mac's app shares through iCloud: it is not the app's own device, so the app's
  session stays. Only a request that comes to a loopback name and through no proxy may ask for that one.
- **Only a person removes.** A pairing that went unused for 30 days ends its own sign-in and its own push notices, and
  nothing others use: it is taken off the links it shares, and an access token made there keeps working to its own end,
  with its origin unknown from then on. Its record goes once two looks a day apart found it unused, so a clock that is
  wrong for a moment removes nobody, and one notice names all that went. So a device without a record was removed.
- **A new key is no removal.** The Mac app renews that shared sign-in every two weeks: it asks for a new one, then deletes
  the old. The record stays and gets the new key, so the pushes, shells, streams and access tokens of the devices that
  use it go on; the delete with the old key only ends that key. A delete that means the device says `?whole=true`, and
  with `hz ui serve --revoke` it ends at once with both keys, in the middle of a renewal too.
- **Can't tell is not no.** While the list of devices can't be read, every route that asks it answers 503 with one
  sentence (the terminal closes with "try again later", `/mcp` for a token made on a device too), never 401. So a 401
  always means that the device was removed, and the page forgets its key only then, or when its own removal was
  confirmed. A session gets half a minute first.
- **A restart** hands on which devices hold which link, through the same pipe as the token. A link that comes without that
  list, from an older hz, is not taken over: the server starts with a new one. Paired pages go on with their own device
  token and the Mac app asks for the new link; only a page that never paired needs one, and it says why. The same goes
  for a link that names no device while the store can't be read at the start.
- **Using the session counts as using the device**, so an app that never shows its device token does not go unused.
- **Confirmation**: `tests/integration/web_removed_device_test.py`, `tests/integration/web_renewed_device_test.py`,
  `tests/unit/heads/web_sign_ins_test.py` and `web/src/pwa/pwa.test.ts`.

**A session that may only look.**

`hz shot` writes a picture of a page as the person sees it, so a browser hz starts must read what the person's page
reads. It gets a session of its own and never the person's.

- **Made for one picture.** The web server makes it on its private control socket, for a program of the same person on
  the same computer. It ends with the picture, after two minutes at the latest and with the server. It is in memory only.
- **It may only look.** The server answers its `GET` and `HEAD` and refuses everything else, the notice stream too: a page
  that hears a notice could claim it. It opens no terminal, no `/mcp` and no browser bridge, pairs no device, makes no
  link and does not count as someone using hz.
- **The browser refuses first.** Every request passes hz before it is sent. What is no read, and what is not hz's own
  server, never leaves the browser. The page holds a stand-in instead of the token; hz puts the real one into the
  request. So no page, address, argument, file or log has it.
- **No line past that gate.** A call between browsers (WebRTC) speaks UDP, which passes neither the gate nor a proxy. So
  hz takes it, WebSocket and WebTransport away in the page, its frames and their workers; a sandboxed frame has a process
  of its own and gets the same as soon as it begins. The browser does not hold such a frame back until then, so it is
  also started with calls allowed through its proxy only, where nobody answers. Each of the two holds alone.
- **Who may.** The command is on the command line only. A Heinzel has no shell and its tools do not include it; a job's or
  plugin's call inside hz is refused, and so is a command that a service of hz started without a terminal. A program
  that already runs with the person's own rights stands outside this, as it does everywhere in hz (ADR 0193).
- **Confirmation**: `tests/integration/shot_session_test.py`, `tests/unit/modules/shot_test.py` and the page that tries
  every way out, `tests/e2e/shot_hostile_test.py`.
