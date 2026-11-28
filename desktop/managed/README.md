# Managed backend foundation

This private verification library owns a backend process for an explicitly selected private profile. It starts only
a hash-verified runtime, keeps a broker-owned loopback listener and returns an authenticated readiness endpoint.
It is independent of the initial Electron window and is not an installer or shipped desktop application.

From the repository root:

```sh
make managed-backend-setup
make managed-backend-check
```

`RuntimeInventory` reads complete private deployment/environment inventories without changing activation or journal
state. `OwnedBackend.start()` takes an optional exact activation fence and refuses stale generations, foreign
listeners, changed bytes and an already starting controller. `stop()` closes the parent pipe and joins the owned
broker/worker; forceful or uncertain cleanup cannot report a graceful stop. A broker retains its listener over
bounded worker recovery. Parent death revokes its lease. It never signals a remembered, already-reaped PID.

The private endpoint includes a fresh bearer token in its fragment. The token stays in the host and is never a
log message or installer credential. The broker checks the actual authenticated lifecycle instance/version and
UI response digest before reporting ready. Process creation, a port, a PID or a local hash alone is insufficient.
These checks establish local ownership and byte identity; publisher authenticity belongs to later trusted setup.

The shared Python lifecycle authority remains the only transition writer. No activation, update, uninstall,
background scheduler, login item, notification or audio permission is added here. Fixtures use temporary profiles
and an offline HTTP worker. Native source packaging, signed bootstrap/catalog inputs, real app/core/plugin updates,
full uninstall and macOS/Linux application lifecycle remain separate release gates.

`OwnedMcpRuntime` starts the fixed trusted Core CLI in a new private, plugin-free profile per generation. It mints
a separate read-only bearer and requires an actual authenticated MCP initialize/tools exchange after its retained
child reports its listener. Credentials stay in the native parent and are passed to the existing check command
only on stdin. Typed start/check receipts distinguish protocol readiness, retained-child ownership and remaining
unverified descendants. Stop joins the actual child and its stdio, then requires an explicit refusal from the
exact loopback port before reporting that the owned server is closed and permitting a new generation. A timeout,
still-open endpoint or uncertain child retains the generation and blocks restart. Only a live retained child
handle receives bounded signals; remembered numeric PIDs and process groups are never signalled. Forced stop is
reported explicitly, as is unexpected termination. Repeated stop and Quit retain prior descendant uncertainty.
An uncertain Quit can retry cleanup, while its terminal request prevents any new launch.

Every command runs in the owned generation directory, with an exclusive empty nearest `hz.toml`. Private
`HZ_CONFIG_HOME` and `XDG_CONFIG_DIRS` select user and site configuration inside that generation, using the locked
SDK's supported macOS/Linux XDG behavior. Caller configuration and machine site configuration are not authority for
this mode. Both automatic updates and update checks are explicitly off. The isolated CLI fixture audits all actual
configuration paths, forbids public network attempts and release-source refreshes, and runs under poisoned caller
configuration. Older SDK/configuration implementations without this site-scope behavior remain unqualified.

The desktop app hosts this controller (ADR 0175): `pnpm run build` copies the built `order`, `profile`, `mcp-runtime`
and `mcp-control` modules into `desktop/src/managed-*.js` (`check` fails when they differ), and
`desktop/src/mcp-owner.js` starts the owner when the app is ready and quits its server with the app. The app chooses the
CLI (the installed one, or the development one); no preload or IPC handler reaches the owner, so no renderer can name an
executable, profile, endpoint, port or token. Its server runs with `--exit-with-stdin` on a pipe only the app holds, so
it ends with the app; a verified stop removes the generation's profile, and a record (pid, start time, command line, no
token) lets the next owner stop a server a crash left, after checking that identity. Existing stdio project
configuration does not connect a client to this separate authenticated HTTP mode. Endpoint/auth-bound client
configuration, actual clients/weather/tool use and packaged acceptance remain separate requirements.

`McpControl` makes that controller the one owner the CLI and the signed-in web app ask (ADR 0175). The native host
passes hz's configuration folder; the controller takes an exclusive lock on `mcp-owner/owner.lock` there, then binds
a fresh socket name in that 0700 folder, makes it 0600 and renames it to `control.sock` (refused when the folder is
linked, loose or foreign, or while another host holds the lock; no umask change). A request is one JSON line with only
`version` and `op` (`start`, `check` or `stop`); an executable, profile, endpoint, port or token is refused. Requests
run in order, a few more wait and the rest are busy. An answer is the typed receipt with `descendants: "unverified"`,
never the token, or a bare refusal (`failed`, `busy`, `not-running`, `invalid`). Quit stays native.
