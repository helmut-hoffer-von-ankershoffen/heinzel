---
name: hz-init
description: Install or update Heinzelmännchen, an open-source crew of Heinzels for product teams, on this machine - the hz CLI via uv, chosen plugins, a starter configuration and the Heinzelmännchen skills for coding agents. Use when the user asks to install, set up, initialize, update or repair Heinzelmännchen, or types /hz-init.
---

# hz-init

Set up Heinzelmännchen end to end and verify it. Ask before anything that changes the machine beyond these steps.

## 0. Already installed?

If `hz --version` answers, don't run the installer over it: it refuses while hz's services run.

- Update: `hz system update --preview`, show the plan, then `hz system update` with the user's go-ahead.
- Repair: `hz system doctor`, then `hz system doctor fix --dry-run`. Show the user what it would do. After their yes run
  `hz system doctor fix --yes`: it makes the safe repairs and names the rest. Without `--yes` you have no terminal to
  answer in, so it changes nothing.
- More plugins: `hz system plugin add <name>` shows the source, `--confirm` installs it.

Go on with step 3.

## 1. Prerequisites

- `uv --version`. Missing → ask the user to install it (`brew install uv` on macOS, or
  `curl -LsSf https://astral.sh/uv/install.sh | sh`); don't pipe to a shell without their go-ahead.
- `git --version`.

## 2. Install

Ask which plugins the user wants (their team usually documents the specs) and whether to pin a Heinzelmännchen release. Then run
the script that ships with this skill; it installs the CLI with uv, adds the plugins, writes a starter
user configuration if there is none and installs Heinzelmännchen's agent skills:

```bash
bash "<this skill's directory>/scripts/install.sh" [--version vX.Y.Z] [--plugin <name> | --plugin git+https://github.com/<owner>/heinzel-<name>@<version>]...
```

Later changes go through `hz system update`, never `uv tool`: hz stops trusting a tool changed outside it. If the script reports that uv's tool directory is not on `PATH`, run
`uv tool update-shell` with the user's go-ahead.

## 3. Verify and report

```bash
hz --version
hz system info
hz system modules
```

Report the version, the plugins, the configuration files (`hz system config show`), and anything that failed with
its fix. To remove Heinzelmännchen later, use the `hz-uninstall` skill.
