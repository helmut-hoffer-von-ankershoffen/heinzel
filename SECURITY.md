# Security policy

<!-- badges:start -->
[![CI](https://img.shields.io/github/actions/workflow/status/helmut-hoffer-von-ankershoffen/heinzel/ci.yml?branch=main&label=CI)](https://github.com/helmut-hoffer-von-ankershoffen/heinzel/actions/workflows/ci.yml)
[![Coverage](https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/helmut-hoffer-von-ankershoffen/heinzel/python-coverage-comment-action-data/endpoint.json)](https://github.com/helmut-hoffer-von-ankershoffen/heinzel/tree/python-coverage-comment-action-data)
[![CodeQL](https://img.shields.io/github/actions/workflow/status/helmut-hoffer-von-ankershoffen/heinzel/codeql.yml?branch=main&label=CodeQL)](https://github.com/helmut-hoffer-von-ankershoffen/heinzel/actions/workflows/codeql.yml)
[![OpenSSF Scorecard](https://img.shields.io/ossf-scorecard/github.com/helmut-hoffer-von-ankershoffen/heinzel?label=OpenSSF%20Scorecard)](https://scorecard.dev/viewer/?uri=github.com/helmut-hoffer-von-ankershoffen/heinzel)
[![OpenSSF Best Practices](https://img.shields.io/cii/level/15863?label=OpenSSF%20Best%20Practices)](https://www.bestpractices.dev/en/projects/15863/passing)
[![PyPI](https://img.shields.io/pypi/v/heinzel)](https://pypi.org/project/heinzel/)
[![Python](https://img.shields.io/badge/python-3.15-blue)](pyproject.toml)
[![Quality Gate Status](https://img.shields.io/sonar/quality_gate/helmut-hoffer-von-ankershoffen_heinzel?server=https://sonarcloud.io&label=Quality%20Gate%20Status)](https://sonarcloud.io/summary/overall?id=helmut-hoffer-von-ankershoffen_heinzel)
[![Security Rating](https://sonarcloud.io/api/project_badges/measure?project=helmut-hoffer-von-ankershoffen_heinzel&metric=security_rating)](https://sonarcloud.io/summary/overall?id=helmut-hoffer-von-ankershoffen_heinzel)
[![License: MIT](https://img.shields.io/badge/license-MIT-44bb00)](LICENSE)
<!-- badges:end -->

## Reporting a vulnerability

Please report vulnerabilities privately, not through public issues:
[open a private security advisory](../../security/advisories/new) for this repository (its Security tab →
**Report a vulnerability**; GitHub explains the steps in
[Privately reporting a security vulnerability](https://docs.github.com/en/code-security/how-tos/report-and-fix-vulnerabilities/report-privately)).
Include what is affected (version, command, plugin), how to reproduce it and what an attacker gains. If you can't use
GitHub, open a public issue that asks for a private contact, without any details of the vulnerability.

## How we handle a report

| Step | What happens | When |
| --- | --- | --- |
| Acknowledge | A maintainer replies in the advisory | Within 7 days of the report |
| Assess | We confirm or reject the report, rate its severity with CVSS and tell you | Within 14 days of the report |
| Fix | The fix is developed in the advisory's private fork, reviewed and tested like every change, and released | Critical and high: as fast as possible, at most 30 days; medium: within 60 days; low: in a regular release |
| Disclose | The advisory is published with a CVE (GitHub assigns it), the affected and fixed versions; the release notes and `CHANGELOG.md` list the fix under **Security** and name the advisory | With the release that fixes it |
| Credit | You are credited in the advisory and the release notes, unless you ask not to be | With the disclosure |

We keep you informed at least every 14 days until the advisory is published, and ask you not to disclose the
vulnerability before the fix is released or 90 days have passed, whichever comes first. Vulnerabilities in a
dependency are fixed by updating it (Dependabot security updates, `make audit`) in a release, with the same
deadlines: Dependabot security updates and weekly updates cover the Python packages, the web app's packages and the
GitHub Actions, and `make audit` (pip-audit and `pnpm audit`) fails the build while a known vulnerability remains. Such
a fix is committed as `fix(security): ...` or names the advisory (GHSA or CVE) in its body, so the release notes list
it under **Security** too. A vulnerability in a plugin from another repository is reported to that plugin's
repository.

## Supported versions

Only the latest release receives security fixes while the project is on 0.x; update with `hz system update`.

## What Heinzelmännchen does on your machine

- It runs with your user's rights. It writes to its configuration, data, cache, state and log directories (see
  `hz system config show`), to the uv tool environment it is installed in, and installs the desktop app and the
  background services you say yes to.
- **Plugins run with the same rights.** Only add plugins you trust, from sources you trust; `hz system plugin list`
  shows where each one came from.
- **No telemetry, crash reports or usage pings.** By itself a command makes one request, the update check: at most once
  an hour it asks `github.com` for the latest release (on Beta and Dev `pypi.org` too, `api.github.com` as the
  fallback), with a `heinzel/<version>` User-Agent and no token or identifier. It adds at most 2 seconds and never runs
  in CI. `hz system config set hz.update_check false` or `HZ_UPDATE_CHECK=false` turns it off
  ([ADR 0031](https://github.com/helmut-hoffer-von-ankershoffen/heinzel/blob/main/docs/adr/0031-update-check.md)).
  Every other request, and what each host learns, is in the [privacy notice](https://heinzel.team/privacy/).
- **A town hz doesn't know is asked online**, from Photon, a free service of komoot with the map of OpenStreetMap: the
  name you typed, or, once you let hz know where you are, the place to about a kilometre, when its own list of towns has
  none there. `hz system config set system.place.ask_online false` turns it off
  ([ADR 0251](https://github.com/helmut-hoffer-von-ankershoffen/heinzel/blob/main/docs/adr/0251-two-places-and-two-clocks-the-persons-and-the-workspaces.md)).
- **The running web app installs updates by itself** unless you turn that off with
  `hz system config set hz.auto_update false`. It warns for 30 seconds first, and on Stable it waits 6 hours after a
  release of hz (24 for a plugin), so a broken or hijacked release can be withdrawn before it arrives.
- **Push notices to the iPhone, iPad and Mac apps are a preview, off by default** (`push_notices`). They go through the
  project's relay, `push.heinzel.team`, to Apple. The relay sees the device's push token, a key of this installation,
  the time and the size; the text is end-to-end encrypted
  ([ADR 0176](https://github.com/helmut-hoffer-von-ankershoffen/heinzel/blob/main/docs/adr/0176-push-notices-through-a-heinzel-relay-end-to-end-encrypted.md)).
- **Sound in the web app is off until you press Play.** Nothing from YouTube or a music host loads before that, the
  page's CSP admits only the player in use, and a repository's `hz.toml` can't switch sound on or name a host
  ([ADR 0058](https://github.com/helmut-hoffer-von-ankershoffen/heinzel/blob/main/docs/adr/0058-soundscapes-are-data-a-plugin-ships-chosen-like-a-theme.md),
  [ADR 0166](https://github.com/helmut-hoffer-von-ankershoffen/heinzel/blob/main/docs/adr/0166-soundscapes-may-play-native-tracks-from-an-allowlisted-media-host.md)).
- `hz system serve api` has no authentication, so it listens on this computer only and refuses to start otherwise;
  `--private` adds an expiring token. It answers only requests to `localhost`, `127.0.0.1` or `[::1]` on its port and
  refuses requests another site made, so a web page can't call it. `hz heinzel wake` and `hz system daemon tick` aren't
  REST endpoints at all.
- External commands (uv, git, copier, and vendor CLIs such as `gh` that adapters call) run without a shell, from
  argument lists, with timeouts. An adapter that calls a vendor CLI acts with that CLI's login, which may allow
  more than the adapter needs; the GitHub plugin only sends GET requests.
- **The web server can start at login.** `hz ui install`, or your yes at the first start, installs one launchd or
  systemd service of your user. It listens on loopback only, with the same sign-in and origin checks as `hz ui serve`,
  and writes no session token to files or logs. `hz ui uninstall` removes it.
- **The daemon runs jobs unattended.** Once you run `hz system daemon install`, or say yes at the first start or in
  the web app, launchd or systemd keep one background process running from login on. It runs the jobs your modules and
  plugins declare, with your rights, without asking. MCP and REST can't install it. `hz system daemon jobs` lists what
  would run; `hz system daemon pause` stops all jobs until `resume`, meeting reminders too; a run under way may finish.
  `hz system daemon uninstall` removes it, and `disabled_modules` switches off a module's jobs. Receipts, state and logs
  are readable only by you (0700/0600).
- **MCP over HTTP takes a token per agent.** `hz system serve mcp --transport streamable-http` refuses every
  request without a bearer token made by `hz system serve mcp-token create --actor NAME --scope read|write` (CLI
  only, shown once; only its SHA-256 is kept, 0700/0600, 90-day expiry by default). A `read` token runs read-only
  tools only; every call is logged with its actor, never the token. It listens on loopback; reach it from your
  tailnet through Tailscale Serve (`--allowed-host` names the Serve host); another interface needs `--expose`
  with the `--allowed-host` names other devices use. Refused tokens are logged with their reason. `hz system serve mcp-token revoke ID` cuts one agent off at its next request.
- Credentials that modules and plugins need are kept in your OS keychain (`hz system credential set NAME` reads
  the value from a hidden prompt or standard input) and are never shown, logged or returned; on Linux without a
  keychain they are read from `HZ_CREDENTIAL_<SERVICE>_<NAME>` variables, and `hz system doctor` warns about it.
  Credentials are not isolated between plugins: every plugin runs in the same process with your rights and can read
  all of them, which is one more reason to add only plugins you trust.
- If you configure a personal state repository, hz pushes your handle, a random machine id, its version, the kind of
  system and the day it was seen to a branch of that repository. Without one nothing is pushed.

## How we keep the project secure

| Area | Measure | Where |
| --- | --- | --- |
| Dependencies | Locked in `uv.lock`; CI installs exactly the lockfile | `UV_FROZEN` in CI |
| | Known vulnerabilities in runtime dependencies fail the build (pip-audit, daily as well) | `make audit`, CI |
| | Licenses of runtime dependencies must be on an allow-list (permissive, plus LGPL/MPL), so releases stay MIT | `.license-allowlist`, `make licenses` (in `make audit` and Publish) |
| | New dependencies with moderate or worse advisories block pull requests | dependency-review in CI |
| | Weekly grouped updates with a 7-day cooldown, so compromised releases are usually caught first; security updates as they appear | Dependabot (`.github/dependabot.yml`), Dependabot alerts and security updates |
| Code | Static analysis on every pull request and weekly | CodeQL |
| | Strict typing and an extensive lint rule set, including security rules (`S`) | ruff, mypy, pyright |
| Secrets | Credentials (API keys, tokens, private keys) are blocked on commit and the whole history is scanned in CI | gitleaks (prek hook, `Secret scan` job) |
| | Pushes with known secret formats are rejected | GitHub secret scanning with push protection |
| | Credentials modules need live in the OS keychain behind one injected service, never in plaintext files; values never appear in output, logs or results, and the environment fallback is a doctor warning (ADR 0030) | `heinzel.Credentials`, `hz system credential`, `tests/integration/credential_test.py` |
| | Confidential names (employers, customers, internal projects) are blocked in files, commit messages, branch names and pull request titles, against a private list kept outside the repository | `scripts/check_confidentiality.py`, hooks, CI, Publish |
| | Commit emails made up from the machine's hostname (`name@Some-MacBook-Air.local`) are refused, so commits publish a mailbox or GitHub's noreply address, not a machine name | `check_confidentiality.py --identity` (pre-commit hook) |
| Background jobs | Installed only from the CLI or, after your confirmation, the web app; jobs run with your rights, each with a timeout, and are listed, paused and removed with `hz system daemon jobs`, `pause` and `uninstall`; receipts, state and logs are private files written atomically; the configuration a project's `hz.toml` sets can't move them (ADR 0020) | `hz system daemon`, `tests/unit/modules/daemon_service_test.py` |
| Local servers | The REST head refuses requests whose Host isn't a loopback name on its port (DNS rebinding) and requests from another origin, with `403`; operations that spend money or act unattended aren't REST endpoints (ADR 0019) | `heinzel.heads.api`, `tests/integration/rest_security_test.py` |
| Terminal output | The CLI prints values from configuration, plugins and contracts as plain text without control characters, so escape sequences (colours, OSC 8 links, OSC 52 clipboard writes, C1 controls) never reach your terminal; JSON escapes them | `heinzel.heads.cli._render`, `tests/integration/cli_plain_text_test.py` |
| Workflow contracts | Contract files are data: the parser refuses aliases, tags, deep nesting, control characters and large files; one bad file is only that file's diagnostic; contracts read only what they declare, through adapters configuration binds, with a user-scope cost cap; drafts are published by nobody, and they and their records (the fetched inputs) are deleted after `[heinzel] retention_days` (90 by default) without following symbolic links, while receipts keep only their hashes (ADR 0021) | `hz heinzel check`, `hz heinzel prune`, `tests/unit/modules/heinzel_contracts_test.py`, `tests/unit/modules/heinzel_service_test.py`, `tests/unit/modules/heinzel_retention_test.py` |
| | The parser is fuzzed with atheris (weekly and when it changes) and checked with hypothesis properties in every test run: whatever the input, it reports diagnostics and never needs its isolation boundary | `fuzz/contract_fuzz.py` (`fuzz.yml`), `tests/unit/modules/heinzel_contracts_property_test.py` |
| Workflows | Actions pinned to full commit SHAs, read-only token by default, least privilege per job, no persisted credentials, no untrusted input in `run:` | zizmor, actionlint (`make lint`) |
| | Supply-chain posture tracked | OpenSSF Scorecard |
| Changes | `main` only changes through squash-merged pull requests with green CI (`CI OK`), linear history, no force pushes or deletions | repository ruleset |
| | Reviewer agents, including a security reviewer, on pull requests (opt-in) | `.claude/agents/`, `claude-review.yml` |
| Releases | Tags are created by the release workflow for release commits only; Publish refuses a tag that doesn't match the version | `release-tag.yml`, `publish.yml` |
| | Wheels, source distributions and the SBOM carry Sigstore build provenance attestations, attached to each release as the Sigstore bundle (`provenance.sigstore.json`) and its signed in-toto SLSA provenance (`provenance.intoto.jsonl`) | `actions/attest-build-provenance`, `publish.yml` |
| | Each release ships a CycloneDX software bill of materials of its runtime dependencies | `*.cdx.json` release asset |

Verify a release artifact:

```bash
gh attestation verify heinzel-<version>-py3-none-any.whl --repo helmut-hoffer-von-ankershoffen/heinzel
```

Plugins created from the template inherit the same hooks, checks and release workflow.

## Cryptography

Heinzelmännchen implements no cryptography of its own.

- Python's standard library: `secrets` for every token and random identifier (256-bit session and device tokens),
  `hashlib` SHA-256 for digests and for storing tokens (only their hash is kept) and `hmac.compare_digest` to compare
  them in constant time.
- The [`cryptography`](https://cryptography.io) package: Ed25519 signatures (requests to the push relay, actions from
  your phone, the channel file) and HPKE with X25519 (the text of push notices).
- HTTPS with certificate verification for network access (Python's `ssl` defaults, uv, git and the vendor CLIs). The
  local servers listen on loopback by default, without TLS.

It stores no user passwords; credentials live in the OS keychain.
