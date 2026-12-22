# Recover an update interrupted by a restart or crash

For normal removal, run `hz system uninstall`. It stops verified owned services before removing the installed
program, and keeps your data and settings. Running `uv tool uninstall heinzel` removes the program and its command
links without calling Heinzel to remove its services. It can therefore leave service records behind.

Heinzel updates from 0.9.66 or later ([ADR 0180](adr/0180-updates-start-from-0-9-66-or-later.md)). For an older
installation, uninstall it and run `uvx heinzel@latest`; your data and settings stay.

## An interrupted update

An update holds `mutation-pending.json` in the daemon state folder while it changes the installed program. If the
computer restarts or the update's process ends before it finishes, that marker stays, and the web service and every
lifecycle command refuse to start. Never remove it by hand.

The next daemon tick, `hz system update`, `hz system daemon restart` or `hz system daemon install` recovers it when
the evidence proves the update ended: no other lifecycle writer holds its lock, the marker comes from an earlier boot
or from a process that no longer exists, no rollback copy or other pending change from that update remains, and the
installed program still matches its verified startup checkpoint. The marker is moved, unchanged, to
`abandoned-mutation-DIGEST.json` beside a `.receipt.json` that records this evidence. No settings, data, sign-ins or
services are changed. The web service starts by itself within seconds afterwards; `hz ui status --json` confirms it.

The supervised web launcher checks the recovery runtime that the automatic updater staged outside the tool.
It restores and verifies an armed rollback copy, then archives the abandoned mutation before it starts the
web server. Any verified handover request from the same transaction stays available for the daemon.
For an older owned web launcher, run `hz ui install` at its recorded port before applying automatic updates.

If the installed program no longer matches its checkpoint (for example `uv tool` rebuilt it by hand), it cannot vouch
for the interrupted update. Run `hz system doctor fix`: it names the commands that stop the daemon, reinstall with
the installer that fits your update channel and data, and start the daemon again. The installer accepts the marker only when the update
that wrote it provably ended and no rollback copy or other pending change remains. The marker stays until the new
program is verified, so a failed install can be run again; then the marker and any daemon handover request are moved to
the archive.

If the updater is still running or the recovery evidence is incomplete, the marker stays. For unresolved updates, check
`hz system daemon status --json` and `hz ui status --json`, and the web server's own errors in `web.err.log` in the
log folder (`hz system config get hz.log_dir`).
