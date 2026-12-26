"""Prove on one clean Mac that Stable moves to a candidate by hz's own updater, and back again. Stdlib only.

  stable_update.py --version X.Y.Z --stable X.Y.Z --commit SHA --wheel-sha256 DIGEST --output FILE

It runs on a macOS VM or hosted runner that is thrown away afterwards, in the real home of its user: the background
service and the Mac app cannot be made private, so on any other computer it refuses before it touches anything.

1. **Stable**: installs the published app of Stable, its background service and the Mac app, then what a person has:
   an extra plugin, a default plugin switched off, a setting and a bookmark.
2. **There**: chooses the channel Beta and runs `hz system update`, nothing else. The candidate has to come by itself.
3. **Back**: hz never downgrades in place. The way back is what a person can do: take off the app and hz (the data
   stays), then install exactly the app of Stable again.
4. **From Electron**, while Stable's release still has the Electron app for the Mac: Stable's hz installs that one, and
   the same `hz system update` has to put the native app in its place (ADR 0147).

After each step it proves the version of the command line, the background service as its live process reports it, the
Mac app as its bundle says, and the plugin; and that the settings and the bookmark are still there. After step 2 the
installed files are also compared with the candidate's wheel, byte by byte. The first failure ends the run.

`stable-update.json`, which `scripts/release_promote.py` reads, says `updated` and `returned` only for what was proven.
"""

import argparse
import hashlib
import http
import json
import os
import plistlib
import re
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
import zipfile
from pathlib import Path

CORE = "https://github.com/helmut-hoffer-von-ankershoffen/heinzel/releases/download"
APPS = "https://github.com/helmut-hoffer-von-ankershoffen/heinzel-plugins/releases/download"
SERVICE = "io.github.helmut-hoffer-von-ankershoffen.heinzel.daemon"
APPLICATION = Path("/Applications/Heinzelmaennchen.app")
NATIVE, ELECTRON = "team.heinzel.apple", "org.heinzelmaennchen.desktop"
"""The bundle ids of the two Mac apps, as in src/heinzel/services/core/_desktop_app.py (a unit test keeps them equal)."""
VM_RUNNER = re.compile(r"ghr-(mini|mini-pro|air)-\d+-\d{8}-\d{6}")
"""The owner's one-job VMs, as in scripts/release_signing_policy.py (a unit test keeps them equal)."""
VERSION = re.compile(r"(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)", re.ASCII)
PLUGIN = "heinzel-clock"
"""The plugin whose version is proven: part of every standard app."""
EXTRA, SWITCHED_OFF = "heinzel-example", "heinzel-resource"
SETTING, VALUE = "clock.zones", '["Europe/Berlin","Asia/Tokyo"]'
BOOKMARK = "https://example.com/kept-by-the-update"
KEPT_VARIABLES = ("HOME", "LANG", "LOGNAME", "PATH", "SHELL", "TMPDIR", "USER")
MAX_DOWNLOAD = 128 * 1024 * 1024
COMMAND_SECONDS, INSTALL_SECONDS, SERVICE_SECONDS, POLL_SECONDS = 180, 900, 600, 10


class NotProvenError(Exception):
    """The run ends here: the message says what was expected and what was found."""


def check(condition, message):
    """Go on only while `condition` holds.

    Raises:
        NotProvenError: It does not.
    """
    if not condition:
        raise NotProvenError(message)


def number(version):
    """A plain version as numbers, to compare."""
    match = VERSION.fullmatch(version)
    check(match, f"{version!r} is no plain version X.Y.Z")
    return tuple(int(part) for part in match.groups())


class Mac:
    """The computer; the unit tests replace it."""

    def __init__(self, environ=None):
        environ = os.environ if environ is None else environ
        self.environ = environ
        # hz sees what a person's shell has: no token, no setting of the workflow's tools.
        self.clean = {name: environ[name] for name in KEPT_VARIABLES if name in environ}
        self.home = Path(environ.get("HOME", "/"))

    def refusal(self):
        """Why this computer must not be used; "" for a clean one that is thrown away afterwards."""
        env = self.environ
        hosted = env.get("RUNNER_ENVIRONMENT") == "github-hosted"
        own = (
            env.get("RUNNER_ENVIRONMENT") == "self-hosted"
            and VM_RUNNER.fullmatch(env.get("RUNNER_NAME", ""))
            and env.get("HEINZEL_VM_RUNNER") == "ephemeral-jit"
        )
        if sys.platform != "darwin" or env.get("GITHUB_ACTIONS") != "true" or not (hosted or own):
            return "this proof runs only on a macOS runner that is destroyed after the job"
        unit = self.home / f"Library/LaunchAgents/{SERVICE}.plist"
        for path in (self.home / ".local/share/uv/tools/heinzel", self.home / ".local/bin/hz", APPLICATION, unit):
            if os.path.lexists(path):
                return f"this Mac is not clean: {path} exists"
        return ""

    def run(self, *command, seconds=COMMAND_SECONDS, token=False):
        """One command as the person would run it; its output.

        `token` lends the job's read-only token to the one command that checks the Mac app's origin with `gh`.
        """
        env = dict(self.clean)
        if token and self.environ.get("GH_TOKEN"):
            env["GH_TOKEN"] = self.environ["GH_TOKEN"]
        print("$", *command, flush=True)
        try:
            done = subprocess.run(command, env=env, capture_output=True, text=True, check=False, timeout=seconds)
        except subprocess.TimeoutExpired as error:
            message = f"`{' '.join(command)}` took longer than {seconds} s"
            raise NotProvenError(message) from error
        print(done.stdout[-4000:], done.stderr[-4000:], sep="", flush=True)
        check(done.returncode == 0, f"`{' '.join(command)}` ended {done.returncode}: {done.stderr.strip()[-600:]}")
        return done.stdout

    def hz(self, *arguments, seconds=COMMAND_SECONDS):
        """One `hz` operation; its JSON answer."""
        out = self.run(str(self.home / ".local/bin/hz"), *arguments, "--json", seconds=seconds)
        try:
            return json.loads(out)
        except ValueError as error:
            message = f"`hz {' '.join(arguments)}` answered no JSON"
            raise NotProvenError(message) from error

    def app(self, *arguments):
        """One `hz app` command."""
        return self.run(str(self.home / ".local/bin/hz"), "app", *arguments, seconds=INSTALL_SECONDS, token=True)

    def download(self, url):
        """The bytes of one public release file."""
        check(url.startswith((CORE, APPS)), f"{url} is no release file")
        with urllib.request.urlopen(url, timeout=120) as answer:
            data = answer.read(MAX_DOWNLOAD + 1)
        check(len(data) <= MAX_DOWNLOAD, f"{url} is too large")
        return data

    def published(self, url):
        """Whether a release has this file."""
        check(url.startswith((CORE, APPS)), f"{url} is no release file")
        try:
            with urllib.request.urlopen(urllib.request.Request(url, method="HEAD"), timeout=120):
                return True
        except urllib.error.HTTPError as error:
            if error.code == http.HTTPStatus.NOT_FOUND:
                return False
            raise

    def app_version(self):
        """The version in the installed bundle, None without an app."""
        return self.bundle().get("CFBundleShortVersionString")

    def app_id(self):
        """The id of the installed bundle, None without an app."""
        return self.bundle().get("CFBundleIdentifier")

    def bundle(self):
        """What the installed app says about itself; nothing without an app."""
        try:
            with (APPLICATION / "Contents/Info.plist").open("rb") as stream:
                return plistlib.load(stream)
        except FileNotFoundError:
            return {}

    def alive(self, pid):
        """Whether the process runs."""
        try:
            os.kill(pid, 0)
        except OSError:
            return False
        return True

    def service_loaded(self):
        """Whether launchd knows hz's background service."""
        return SERVICE in self.run("/bin/launchctl", "list")

    def differing(self, wheel):
        """The files of `wheel` that are not installed with exactly its bytes."""
        packages = list((self.home / ".local/share/uv/tools/heinzel/lib").glob("python*/site-packages"))
        check(len(packages) == 1, "hz is not installed in one Python environment")
        with tempfile.TemporaryFile() as stream:
            stream.write(wheel)
            with zipfile.ZipFile(stream) as archive:
                names = [n for n in archive.namelist() if not n.endswith(("/", "/RECORD")) and ".data/" not in n]
                check(names, "the wheel is empty")
                return [n for n in names if not same(packages[0] / n, archive.read(n))]

    def installed(self):
        """Whether any part of hz is still installed."""
        return any(os.path.lexists(self.home / part) for part in (".local/bin/hz", ".local/share/uv/tools/heinzel"))

    def wait(self, seconds):
        """Let time pass."""
        time.sleep(seconds)


def same(path, content):
    """Whether the file holds exactly these bytes."""
    try:
        return path.read_bytes() == content
    except OSError:
        return False


# ------------------------------------------------------------------------------------------------ what is proven
def service_version(mac, version):
    """The background service's own process reports `version`; it gets some minutes to start again."""
    state = {}
    for _ in range(SERVICE_SECONDS // POLL_SECONDS):
        state = mac.hz("system", "daemon", "status")
        live = state.get("supervisor") or {}
        if state.get("loaded") and state.get("owned") and live.get("version") == version and mac.alive(live["pid"]):
            return live["version"]
        mac.wait(POLL_SECONDS)
    found = (state.get("supervisor") or {}).get("version")
    message = f"the background service runs {found}, not {version} (loaded: {state.get('loaded')})"
    raise NotProvenError(message)


def versions(mac, version, plugin, *, exact):
    """Command line, service, Mac app and plugin are at `version`; the plugin at `plugin` or, unless `exact`, above."""
    info = mac.hz("system", "info")
    check(info["version"] == version, f"the command line is {info['version']}, not {version}")
    check(not info["plugin_errors"], f"plugins do not load: {', '.join(info['plugin_errors'])}")
    found = {item["distribution"]: item["version"] for item in mac.hz("system", "plugin", "list")}
    here = found.get(PLUGIN)
    fits = here is not None and (here == plugin if exact else number(here) >= number(plugin))
    check(fits, f"{PLUGIN} is {here}, not {plugin}{'' if exact else ' or newer'}")
    service = service_version(mac, version)
    app = mac.app_version()
    check(app == version, f"the Mac app is {app}, not {version}")
    return {"cli": info["version"], "service": service, "app": app, "plugin": f"{PLUGIN} {here}"}


def data(mac):
    """What the person made: the setting, the plugin switched off, the extra plugin and the bookmark."""
    plugins = {item["distribution"]: item.get("enabled") for item in mac.hz("system", "plugin", "list")}
    marks = [mark["url"] for mark in mac.hz("system", "bookmark", "list")["bookmarks"]]
    return {
        "setting": mac.hz("system", "config", "get", SETTING)["value"],
        "switched_off": plugins.get(SWITCHED_OFF) is False,
        "extra_plugin": EXTRA in plugins,
        "bookmark": BOOKMARK in marks,
    }


def app_plugin(mac, version, wheel=None):
    """The plugin's version in the published app of `version`, whose core must be `wheel` when it is given."""
    profile = json.loads(mac.download(f"{APPS}/app-v{version}/standard.json"))
    parts = {item["name"]: item for item in profile["artifacts"]}
    check(profile["core_version"] == version and {PLUGIN, "heinzel"} <= set(parts), f"app-v{version} is incomplete")
    check(wheel is None or parts["heinzel"]["sha256"] == wheel, f"app-v{version} was composed with another wheel")
    return parts[PLUGIN]["version"]


def install(mac, version):
    """Install exactly the published app of `version`, as hz's own advice words it, with its service and Mac app."""
    profile = f"{APPS}/app-v{version}/standard.json"
    command = ("uvx", "--from", f"heinzel=={version}", "hz-install", "--no-tools", "--profile", profile)
    mac.run(*command, seconds=INSTALL_SECONDS)
    mac.hz("system", "daemon", "install")
    mac.app("install", "--yes")


# ------------------------------------------------------------------------------------------------ the steps
def start_on_stable(mac, stable):
    """Step 1: Stable as a person has it."""
    plugin = app_plugin(mac, stable)
    install(mac, stable)
    mac.hz("system", "plugin", "add", EXTRA, "--confirm", seconds=INSTALL_SECONDS)
    mac.hz("system", "plugin", "disable", SWITCHED_OFF)
    mac.hz("system", "config", "set", SETTING, VALUE)
    mac.hz("system", "bookmark", "add", BOOKMARK)
    mac.hz("system", "daemon", "restart")
    mine = data(mac)
    check(all(mine.values()), f"the person's data was not written: {mine}")
    return versions(mac, stable, plugin, exact=True), mine, plugin


def go_to_candidate(mac, args, mine):
    """Step 2: the updater finds the candidate on Beta and installs it, its service and its Mac app."""
    plugin = app_plugin(mac, args.version, args.wheel_sha256)
    wheel = mac.download(f"{CORE}/v{args.version}/heinzel-{args.version}-py3-none-any.whl")
    check(hashlib.sha256(wheel).hexdigest() == args.wheel_sha256, "the published wheel is not the candidate's")
    update(mac, args)
    different = mac.differing(wheel)
    check(not different, f"{len(different)} installed files differ from the candidate's wheel: {different[:3]}")
    found = versions(mac, args.version, plugin, exact=False)
    after = data(mac)
    check(after == mine, f"the update changed the person's data: {after}")
    return found


def update(mac, args):
    """Choose Beta and let the updater find the candidate; the Mac app is the native one afterwards."""
    chosen = mac.hz("system", "channel", "--to", "beta", "--yes")
    check(chosen["channel"] == "beta", f"hz {args.stable} did not choose Beta: {chosen.get('statement')}")
    result = mac.hz("system", "update", seconds=INSTALL_SECONDS)
    moved = result["updated"] is True and (result["before"], result["after"]) == (args.stable, args.version)
    check(moved, f"the updater went from {result['before']} to {result['after']}: {result['message']}")
    check(mac.app_id() == NATIVE, f"the Mac app is {mac.app_id()}, not the native one")


def replace_electron(mac, args):
    """Step 4: Stable with the Electron app, then the same update; hz must put the native app in its place."""
    mac.app("install", "--yes", "--flavor", "electron")
    before = (mac.app_id(), mac.app_version())
    check(before == (ELECTRON, args.stable), f"hz {args.stable} installed {before}, not its Electron app")
    update(mac, args)
    return versions(mac, args.version, app_plugin(mac, args.version, args.wheel_sha256), exact=False)


def go_back(mac, args, mine, plugin):
    """Step 3: take hz off, keep the data, install exactly Stable again."""
    mac.hz("system", "channel", "--to", "stable", "--yes")
    mac.app("uninstall")
    mac.hz("system", "uninstall", "--yes", seconds=INSTALL_SECONDS)
    check(not mac.installed(), "hz is still installed after its uninstall")
    check(not mac.service_loaded(), "the background service is still loaded after the uninstall")
    check(mac.app_version() is None, "the Mac app is still there after its uninstall")
    install(mac, args.stable)
    found = versions(mac, args.stable, plugin, exact=True)
    after = data(mac)
    check(after == mine, f"the way back changed the person's data: {after}")
    return found


def prove(mac, args):
    """The result file: what was proven, and where it ended."""
    result = {
        "schema": 1,
        "project": "heinzel",
        "version": args.version,
        "commit": args.commit,
        "wheel_sha256": args.wheel_sha256,
        "from": args.stable,
        "updated": False,
        "returned": False,
        "run_id": int(mac.environ.get("GITHUB_RUN_ID", "0")),
        "way_back": "hz system uninstall keeps the data, then hz-install with the exact app of Stable",
        "versions": {},
    }
    step = "check this Mac"
    try:
        refusal = mac.refusal()
        check(not refusal, refusal)
        check(number(args.version) > number(args.stable), "the candidate is not newer than Stable")
        step = f"install Stable {args.stable}"
        result["versions"]["stable"], mine, plugin = start_on_stable(mac, args.stable)
        step = f"update to {args.version}"
        result["versions"]["candidate"] = go_to_candidate(mac, args, mine)
        result["updated"] = True
        step = f"go back to {args.stable}"
        result["versions"]["back"] = go_back(mac, args, mine, plugin)
        result["returned"] = True
        step = f"update to {args.version} from the Electron app"
        if mac.published(f"{CORE}/v{args.stable}/desktop-artifact-manifest.json"):
            result["versions"]["from_electron"] = replace_electron(mac, args)
    except (NotProvenError, OSError, KeyError, TypeError, ValueError) as error:
        result["failed"] = {"step": step, "why": f"{type(error).__name__}: {error}"[:900]}
    return result


def summary(result):
    """The result in Markdown for the run's page."""
    lines = [f"## Stable update {result['from']} to {result['version']} and back", ""]
    lines += ["| | Command line | Service | Mac app | Plugin |", "|---|---|---|---|---|"]
    rows = [("stable", "Stable"), ("candidate", "Candidate"), ("back", "Back on Stable")]
    if "from_electron" in result["versions"]:
        rows.append(("from_electron", "Candidate, from the Electron app"))
    for name, title in rows:
        found = result["versions"].get(name)
        cells = [found[part] for part in ("cli", "service", "app", "plugin")] if found else ["not proven"] * 4
        lines.append(f"| {title} | {' | '.join(cells)} |")
    if failed := result.get("failed"):
        lines += ["", f'**Stopped** at "{failed['step']}": {failed['why']}']
    return "\n".join(lines) + "\n"


def main(argv=None, mac=None):
    """The command line."""
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--version", required=True)
    parser.add_argument("--stable", required=True)
    parser.add_argument("--commit", required=True)
    parser.add_argument("--wheel-sha256", required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)
    result = prove(mac or Mac(), args)
    args.output.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    text = summary(result)
    print(text)
    if page := os.environ.get("GITHUB_STEP_SUMMARY"):
        with Path(page).open("a", encoding="utf-8") as stream:
            stream.write(text)
    return 0 if result["updated"] and result["returned"] and "failed" not in result else 1


if __name__ == "__main__":
    sys.exit(main())
