---
title: Install Heinzel
description: Install the standard Heinzel app, start the web workspace, and verify your first session.
---

# Install Heinzel.

The standard app installs the core and the default Clock, Resource, Tailscale and theme plugins. It runs on
**macOS and Linux**. Windows may work, but is not supported. You need no separate Python.

## Install the standard app

If you already have [uv](https://docs.astral.sh/uv/getting-started/installation/), run:

<!-- hz:install -->

`@latest` asks uv for the newest release on every start; a plain `uvx heinzel` keeps reusing whatever uv cached or
installed first, however old.

**Need uv installed for you?** Use the guided installer instead:

<!-- hz:install-script -->

It reuses uv, or runs [Astral's official installer](https://docs.astral.sh/uv/getting-started/installation/),
then starts the same launcher. No administrator access. You can
[inspect the script](https://github.com/helmut-hoffer-von-ankershoffen/heinzel/blob/main/docs/install.sh) first. With wget:

```sh
wget -qO- https://heinzel.team/install.sh | sh
```

The first run picks the newest standard release, verifies its hashes, installs the default plugins and opens
the workspace. Later interactive runs check the latest standard release and update an older verified app when
the managed installation can safely change. If the release server cannot be reached, the launcher reports the
installed version before opening it. The launcher also reports when it defers a newer release because the
owned daemon is loaded or applying the standard profile would replace newer or explicitly selected plugins.

On Linux you need a systemd user manager in your session.
Tailscale sharing is opt-in; installing its plugin does not make your workspace public.

First interactive setup asks for missing name, team name and required profile details through normal configuration.
Existing values are preserved. Setup is complete only when system health is green.

The interactive launcher offers the scheduled daemon, web server after login and native notifier separately;
each prompt defaults to **Yes**. Decline any choice with **No**. All selected installation runs in the verified
persistent standard app. Noninteractive, help and machine-readable calls make no automatic service choices.
Unsupported native notification platforms or desktops are reported; OS permission and visible delivery remain
separate checks.

If macOS has notifications turned off for Heinzel Notifier, open **System Settings → Notifications → Heinzel
Notifier** and enable **Allow notifications**. Run `hz system notify install` to send a test notification, then
run `uvx heinzel@latest` again to finish setup.

`hz ui` displays help. Use `hz ui serve` for foreground serving, stopped with **Ctrl-C**, or `hz ui open` to open
the installed service and otherwise serve in the foreground. `hz ui install` is available without a preview flag;
`hz ui status`, `restart` and `uninstall` manage its owned service. Run `hz setup` to configure AI access.
`hz system doctor` may report missing optional credentials; configure an integration before you rely on it.

[Continue to your first session →](first-steps.md)

## One update for everything

```sh
hz system update            # one checklist: hz, plugins, daemon and web server, desktop app; no questions
hz system update --preview  # only the plan; nothing is installed
```

The update never asks anything, in a terminal or anywhere else (`--json`, the REST API and MCP run the same defaults).
Rows start pending and tick in place; plugins that stay as they are are one row, and the last line says what was done:

```text
 ✓ hz                         OLD → NEW
 ✓ heinzel-clock              1.4.2 → 1.5.0
 ✓ 15 plugins                 already newest
 ✓ Daemon, web server         restarted, run NEW
 ✓ Desktop app                OLD → NEW, quit and reopened
Updated to hz NEW in 48 s. What's new: hz system changelog --newer
```

A plugin you added in the app or with `hz system plugin add` is recorded at exactly the version or commit it was
installed from. Such a plugin moves too: to the newest release on the package index, which it follows from then on, or
to the commit of its newest release tag. A plugin from a branch, a folder, a URL or a repository that tags no releases
stays as it is, and the plan says so; `--keep-pins` keeps every pin. A plugin installed newer than its newest stable
release (a pre-release, a yanked release) stays too: an update never lowers a version.

The daemon and the web server restart when hz or a plugin changed, or when the daemon runs older code than is
installed. The desktop app is replaced with `hz app install`; an open app is quit and opened again, and a closed one
stays closed. If it is still open 20 seconds after it was asked to quit, it stays open, installs when you quit it, and
the row says so with a warning.

| Flag | What it does |
| --- | --- |
| `--no-desktop-app` | Leave the desktop app alone; update it later with `hz app install`. |
| `--no-desktop-app-restart` | Never quit an open app: it installs when you quit it. |
| `--no-daemon` | Do not restart the daemon or the web server; the row says which version they still run. |
| `--keep-pins` | Leave pinned plugins where they are. |

`--yes` is still accepted and does nothing. With automatic updates enabled, the local Mac app offers a
30-second countdown after the backend updates. The app then quits, updates and reopens. Cancel to keep it open,
then choose **Restart to update** from the footer when you're ready. The new app is downloaded before the open one is
quit. If the download fails, hz tries again every 6 hours. If the update fails after the app was quit, hz tries again after
1 hour and after 6 hours, then leaves it to you: `hz system doctor` says why. The countdown waits while you type, while text you
haven't sent or saved is left in a field, while a dialog or terminal is open, while music plays and while a page in the
built-in browser plays or holds text you typed. An open window that nobody uses and a locked screen don't hold it.

## A plugin whose repository can't be read

A plugin installed from GitHub can't be updated once its repository is private, renamed or deleted. The update then
stops, names the plugin and why, and changes nothing until you choose:

```sh
hz system update --skip NAME   # update the rest; NAME stays installed until its repository can be read again
hz system keep NAME            # keep the installed version in every update, automatic ones too
hz system keep NAME --undo     # take it from its repository again
```

**Coming from [this release](https://github.com/helmut-hoffer-von-ankershoffen/heinzel/releases/tag/v0.9.64)
or an earlier one**, which can't update past such a plugin: take it out once with
`hz system plugin remove NAME`, run `hz system update`, and add the plugin again if you still can. This removes the
installed plugin. With two or more such plugins, `uv tool install --reinstall --managed-python heinzel` installs hz
from PyPI without plugins; then add back those you can read.

## Stable by default, Beta or Dev if you ask

Every command above, the app's update prompt and `hz system update` follow **Stable**: releases that passed every test
on macOS and Linux. Nothing moves you off it by accident.

- **Beta** gets the next release about a day earlier, while it is still being tried out. If it holds, the very same
  files become Stable.
- **Dev** gets every new build at once, with fewer tests. A build is numbered `X.Y.Z-dev.N`.

To choose one, or to go back:

```sh
hz system channel --to beta        # says what would change; changes nothing
hz system channel --to beta --yes  # chooses Beta; the next hz system update installs it
hz system channel --to dev --yes
hz system channel --to stable --yes
```

**Update channel** in Settings makes the same choice. It survives updates, and choosing a channel installs nothing
until you update. Going back never downgrades: you stay on your version until the channel you chose is newer, and then
it updates by itself again. Your settings, plugins and data stay as they are. Settings files store Dev under its
earlier name, `edge`, which every command still takes.

The channel also survives `hz system uninstall`, and `hz-install` follows it: on Beta and Dev it installs the newest
release of that channel that passed its acceptance tests (or Stable, once that is newer), on Stable and on a new Mac the
latest stable release. `hz system uninstall` ends with the command that brings back an app that fits what it kept. If a newer version
wrote the kept data than the one `hz-install` would install, it changes nothing and prints the command that installs the
fitting one; `--profile` names an app yourself. `hz-install --dry-run` says the same without installing.

## Tools the app uses

Git and the GitHub CLI (`gh`) are part of the standard app: they clone team repositories and plugin sources.
On macOS the installer shows what is missing and installs it with [Homebrew](https://brew.sh); it does not install
Homebrew itself: without it, the installer links to brew.sh and the app still installs.

On Linux it prints the steps for your distribution and installs nothing. Add `--no-tools` to `hz-install` to only check. After you install
a tool yourself, `hz system prerequisite check` tells you when everything is usable. Installing `gh` never signs you in:
run `gh auth login` yourself.

Features bring their own tools only when you choose them: the Claude Code or Codex command line for the agent runner
you select, for example. `hz setup` shows what a step needs, asks before installing it on macOS, and leaves the
program in place if you later remove a plugin. Each plugin's page lists its prerequisites.

## Building a plugin? Start with the SDK

```sh
uv tool install heinzel
```

This installs the core without the standard plugins. You need no core checkout to
[scaffold, test or publish a plugin](../PLUGIN_AUTHORING.md).

## Add a capability

```sh
hz system plugin search --text weather --json
hz system plugin add weather
hz system plugin add weather --confirm
```

The first `add` previews. Check the source and compatibility, then confirm. Some plugins need credentials. The
[catalog](../CATALOG.md) links each plugin's source and declared metadata; it does not certify a plugin for your setup.

## If something is missing

| Symptom | Next step |
| --- | --- |
| `uv` is unavailable | Use the guided installer above; it installs uv and continues immediately. |
| The Linux user manager is unavailable during installation | Open a user session with its systemd user manager, then retry. |
| `hz` is unavailable in another terminal | Run `uv tool update-shell`, then open a new terminal. |
| An older installation cannot update or start | Follow the [uninstall steps](../../README.md#install), then use the standard installer above. Your configuration stays. |
| A module reports unhealthy | Read `hz system doctor` and configure that integration with `hz setup`. |
| A private plugin cannot be found | Run `gh auth login` using an account allowed to read its repository. |
| You want exact command options | Use `hz --help` and the [CLI reference](../CLI_REFERENCE.md). |

### The daemon or the web service refuses after an update

When `hz system doctor` reports **installation continuity**, or `hz system daemon restart` or `hz ui install` refuses,
run `hz system doctor fix` in a terminal. It walks four checks in order, because each one can hold the next:

1. **Daemon gates.** A change that did not finish left a gate. An abandoned installation change is recovered the way hz
   does after a crash, with a receipt. It leaves every other gate in place and names the next step.
2. **Installation continuity.** A stale unfinished marker is removed when the tool matches its verified record. A tool
   changed outside hz (for example by `uv tool` by hand) needs a reinstall: it shows the commands in their order
   (stop the daemon, the installer that fits your update channel and data, `hz system daemon restart`, and
   `hz ui install` with its port), waits for you and looks again. Your plugins, settings and data are kept. The reinstall never
   lowers a version: what hz updated past the standard app stays, or, in a tool hz can't verify, it refuses and shows
   the way out.
3. **Daemon load.** A label launchd keeps disabled is enabled; a daemon that is not loaded is restarted. When macOS
   blocks it by policy, it opens **System Settings > General > Login Items & Extensions**, says which switch to turn on
   and waits for you.
4. **Web launcher.** It moves an older web launcher to the standard launchd job and completes a move that
   stopped halfway.

For each problem it says what is wrong and what the fix does, asks (Enter is yes), runs it and looks again. A check
whose prerequisite is not fixed is reported as blocked. `--dry-run` shows the plan without changing anything. With
`--yes` it applies only the automatic fixes and reports the rest; without a terminal and without `--yes` it changes
nothing and reports what it found. When something stays broken, it
prints a short summary (versions, the failing check and the service manager's words and exit code) to paste to support.

### Install or remove the desktop app

`hz app install` installs the managed desktop app into your user Applications folder (`~/Applications`, not the system
`/Applications`) and shows every step: resolving the release, downloading with size, speed and time remaining, checking
the checksum and provenance, extracting, marking the download for macOS, installing and verifying the result. It ends with
`Installed Heinzelmännchen X at <path>` and the next step. When the output is redirected the same steps print as plain lines
on stderr and stdout keeps only the result. Ctrl-C cancels and leaves no half-installed app. If the release has no desktop app
yet it says so; run `hz system update` or try again later. A stalled network is reported after 20 to 30 seconds per request
(retried twice), and a second install waits at most two minutes for the first. `hz app uninstall` removes the app and keeps your profile.

The desktop app has a built-in browser, and a Heinzel or an outside agent can use its own tabs there with your website
sign-ins. Some websites forbid automated use of an account: whether an agent may use a site with yours is your choice.

For updates, removal and platform details, see the tested instructions in the
[repository README](../../README.md#install). The desktop lifecycle has
[explicit production gates](../DESKTOP_PRODUCTION_GATES.md); the local web command above is the starting path.

### Notification history needs recovery

If `hz system doctor` reports **notification store: down**, hz cannot safely read the durable record of notices
already queued. Some integrity failures block notification writes to avoid repeating a notice whose result is uncertain.
Reinstalling the native notifier does not repair this history. Doctor leaves the existing state unchanged.

For a read-only, bounded check, doctor verifies at most 4 MiB of notification state and rejects linked, nonregular,
public or inaccessible store paths. Larger histories report verification unavailable; this does not prove corruption
and does not impose a new limit on durable writes. Preserve the full history for review rather than trimming keys.

Preserve the existing notification store and its `durable-notices` marker. Recovery requires a coherent, trusted
backup of the same profile: the notification state must include both its notices and complete durable replay-key set,
with the corresponding marker. A plain list of notices alone is insufficient; display history is bounded and cannot
reconstruct missing replay keys. Do not delete the marker, reset the store or convert a plain list to an empty-key
record to silence the warning.

Before any restoration, stop writers using that profile through their supported controls and ensure they use the
current hz version. Have the backup and restoration procedure reviewed before changing the preserved state, then run
`hz system doctor` again before resuming notification delivery. If no coherent backup is available, keep the store
unchanged and ask for recovery help.

A notice that no longer applies, such as *hz X is available* once X is installed, is a different matter:
`hz system notify resolve` counts such notices, and with `--apply` marks them resolved.


On first interactive setup, provide your real name, team and required profile details. Existing values are kept.
Choose **Set up AI later** to use Heinzel without an AI account; this saves an explicit unconfigured choice for uses
that run only when asked. Existing provider selections are kept.

Asking or sending a chat still requires configured
access, and an active scheduled Heinzel still reports missing capabilities. Setup finishes only after actual system
health is up. A bare noninteractive first use with missing required profile details returns an incomplete result
without prompting or opening the app.

Scripts and applications start a foreground server with `hz ui serve`; bare `hz ui` shows the group's help and
never starts a listener.

## Uninstall offline

For a verified standard installation, run `hz system uninstall`. At a terminal it first lists what it removes and
what stays, with the folders of your data, state, logs, cache and configuration, and asks before it stops anything;
`--yes` skips the question. `hz system uninstall --dry-run` shows the same list and changes nothing. Scripts, agents and
`--json` or `--format json` calls are never asked and print only the observed result on stdout. Add `--yes` to
scripts now: without it they get a notice on stderr, and from 0.10 they are refused.

The desktop app is not removed and stops working without the tool: run `hz app uninstall` first. Agent skills go with
`hz system agent uninstall`, also before the tool. Afterwards the summary names each folder that was kept.

It needs no network or running web UI. Your logged-in user service manager must be available: it stops only the installation's verified owned web, daemon and calendar-reminder jobs across all recorded profiles, then removes its uv tool
and command scripts. Your data, configuration, agent skills, notifier and private recovery history stay.

Core installs an exact pinned uv dependency. Removal authenticates its native bytes and stages a private copy before
stopping any service; it never executes uv from PATH. A missing artifact, changed SDK, foreign service or
unsupported installation refuses before unsafe removal. Unmarked SDK and desktop runtime installations use their
own local installer. No purge or network bootstrap runs as part of this command.

If removal is interrupted, follow the concrete offline recovery command printed by the failure. Its private script
uses the already installed external Python and retained verified remover, so it remains usable after the command's
SDK is gone. Keep its journal and integration files until recovery reports completion.


Older owned web launchers remain inspectable after an upgrade. Run `hz ui status` to find the current port, then use
`hz ui install --port 8738` with that value in place of 8738, or restart the ready owned service, to update its launcher
before loading current code. An interrupted update prints the exact install or uninstall command to retry; retain its
journal and recovery fences until that
operation completes. Offline uninstall retains compatible fences for older shells through verified SDK removal and
integration cleanup, and its copied recovery remains usable after the SDK is gone.
