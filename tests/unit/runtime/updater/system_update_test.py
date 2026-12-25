import email.message
import errno
import io
import json
import shlex
import subprocess
import sys
import time
import urllib.error
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace

import pytest

from heinzel import HeinzelError, Progress
from heinzel.kernel import CorePin, Installation, ReleaseCache, ReleaseSource, Settings, WheelRelease
from heinzel.modules.system import _channel_file, _github, _release_index
from heinzel.modules.system._github import RateLimitedError, asset_host
from heinzel.modules.system._listed_releases import offered_release, published_version
from heinzel.modules.system._models import UpdateResult
from heinzel.modules.system._service import DEFAULT_REPOSITORY, GitHubReleases
from heinzel.modules.system.updater import _update_install
from heinzel.modules.system.updater._adapter_state import FileInstallationState
from heinzel.modules.system.updater._update import UpdateService
from heinzel.modules.system.updater._update_rules import blocking_plugins, core_line
from heinzel.services.install import _chosen_wheel
from heinzel.services.install._passed import Marker

pytestmark = pytest.mark.unit

REPO = "https://github.com/example-org/heinzel"
PLUGIN = "heinzel-acme @ git+https://github.com/example-org/heinzel-acme@v1.0.0"
PYTHON = ""


@pytest.fixture(autouse=True)
def isolated_python(tmp_path, monkeypatch):
    base = tmp_path / "base-python"
    assert base.parent.resolve() == tmp_path.resolve()
    assert not base.exists()
    assert not base.is_symlink()
    base.write_text("#!/bin/sh\nprintf 'hz 0.2.0\\n'\n")
    base.chmod(0o700)
    monkeypatch.setitem(globals(), "PYTHON", str(base))


@pytest.fixture(autouse=True)
def _isolate_desktop_installation(monkeypatch, tmp_path):
    monkeypatch.setattr(Path, "home", classmethod(lambda _cls: tmp_path))


BLOCKED = (
    "error: No solution found when resolving dependencies\n"
    "  cause: Because heinzel-acme==1.0.0 depends on heinzel<0.3 and you require heinzel==0.4.0, we can conclude "
    "that your requirements are unsatisfiable."
)


class FakeReleases(ReleaseSource):
    """A package source whose highest release is `highest` (raising it if it is an exception)."""

    def __init__(self, highest: object = "0.4.0") -> None:
        self.highest = highest
        self.asked: list[bool] = []

    def highest_version(self, timeout: float, *, prereleases: bool = False) -> str:
        self.asked.append(prereleases)
        if isinstance(self.highest, Exception):
            raise self.highest
        return str(self.highest)


class FakeUv:
    """uv and a fresh `hz`: records commands, "installs" the core's tag as the version, or fails as told."""

    def __init__(self, version: str) -> None:
        self.version = version
        self.next_version = None
        self.commands: list[list[str]] = []
        self.constraint_contents: list[str] = []
        self.failures: list[str] = []
        self.hz_starts = True
        self.plugins = {"heinzel-acme": "1.0.0"}  # what a fresh hz lists, by distribution
        self.available = {"heinzel-acme": "1.0.0"}  # what an install of the plugin's spec brings
        self.environments: list[dict[str, str] | None] = []
        self.obeys_exact = True  # it installs what an exact constraint names, and records it in the receipt
        self.prefix = Path()

    def __call__(
        self, command: list[str], environment: dict[str, str] | None = None
    ) -> subprocess.CompletedProcess[str]:
        recorded = list(command)
        exact: dict[str, str] = {}
        if "--constraints" in recorded:
            from pathlib import Path

            index = recorded.index("--constraints")
            contents = Path(recorded[index + 1]).read_text()
            self.constraint_contents.append(contents)
            del recorded[index : index + 2]
            if self.obeys_exact:
                exact = dict(line.split("==", 1) for line in contents.splitlines() if "==" in line)
        self.commands.append(recorded)
        self.environments.append(environment)
        if self.failures:
            return subprocess.CompletedProcess(command, 1, "", self.failures.pop(0))
        if command[1:3] == ["tool", "install"]:
            core = command[command.index(PYTHON) + 1]
            self.version = self.next_version or (core.rsplit("@v", 1)[-1] if "@v" in core else self.version)
            self.hz_starts = True
            plugin_specs = [command[i + 1] for i, part in enumerate(command) if part == "--with"]
            self.plugins = {
                name: exact.get(name) or (version if f"{name}=={version}" in plugin_specs else self.available[name])
                for name, version in self.plugins.items()
                if any(w.startswith(name) for w in plugin_specs)
            }
            if exact:
                self.version = exact.get("heinzel", self.version)
                self._record(exact)
        return subprocess.CompletedProcess(command, 0, "", "")

    def _record(self, exact: dict[str, str]) -> None:
        """Write the exact constraints into the receipt after its own, as uv records `--constraints`."""
        import tomlkit

        receipt = self.prefix / "uv-receipt.toml"
        document = tomlkit.parse(receipt.read_text(encoding="utf-8"))
        table = document["tool"]
        entries = table.get("constraints", tomlkit.array())
        for name, version in exact.items():
            entries.append({"name": name, "specifier": f"=={version}"})
        table["constraints"] = entries
        receipt.write_text(tomlkit.dumps(document), encoding="utf-8")

    def hz(self, *args: str) -> str:
        if not self.hz_starts:
            msg = "`hz --version` failed after the change"
            raise HeinzelError(msg)
        if args[:3] == ("system", "plugin", "list"):
            return json.dumps([{"distribution": n, "version": v} for n, v in self.plugins.items()])
        return f"hz {self.version}\nrepository {REPO}\n"


def _bind_target(target):
    prefix = target.prefix
    bin_dir = prefix.parent.parent / "entrypoints"
    bin_dir.mkdir(exist_ok=True)
    (prefix / "bin").mkdir(exist_ok=True)
    (prefix / "bin" / "hz").write_text("fixture", encoding="utf-8")
    if not (prefix / "bin" / "python").is_symlink():
        (prefix / "bin" / "python").symlink_to(PYTHON)
    shim = bin_dir / "hz"
    if not shim.exists():
        shim.symlink_to(prefix / "bin" / "hz")
    receipt = prefix / "uv-receipt.toml"
    receipt.write_text(
        receipt.read_text(encoding="utf-8") + f"entrypoints = [{{ name = 'hz', install-path = {str(shim)!r} }}]\n",
        encoding="utf-8",
    )


def installation(tmp_path, core: str, uv: FakeUv) -> Installation:
    prefix = tmp_path / "tools" / "heinzel"
    prefix.mkdir(parents=True)
    core_entry = f'{{ name = "heinzel", {core} }}' if core else '{ name = "heinzel" }'
    lines = [core_entry, f'{{ name = "heinzel-acme", git = "{REPO}-acme?rev=v1.0.0" }}']
    (prefix / "uv-receipt.toml").write_text(
        "[tool]\nrequirements = [\n" + ",\n".join(lines) + "\n]\n", encoding="utf-8"
    )
    uv.prefix = prefix
    result = Installation(Progress(), prefix=prefix, uv="uv", runner=uv)
    _bind_target(result)
    result.hz = uv.hz  # type: ignore[method-assign]
    result.installed_core_version = lambda: uv.version  # type: ignore[method-assign]
    result.rollback_identity = lambda: "b" * 64  # type: ignore[method-assign]
    result.verify_installed_requirements = lambda requirements, **kwargs: {  # type: ignore[method-assign]
        "heinzel": uv.version,
        **uv.plugins,
    }
    return result


def install_command(core: str, *plugins: str, refresh: bool = True) -> list[str]:
    command = ["uv", "tool", "install", "--reinstall", *(["--refresh"] if refresh else []), "--python", PYTHON, core]
    for plugin in plugins:
        command += ["--with", plugin]
    return command


def test_a_tag_pinned_install_moves_to_the_latest_release_keeping_plugins(tmp_path):
    uv = FakeUv("0.2.0")
    service = UpdateService(installation(tmp_path, f'git = "{REPO}?rev=v0.2.0"', uv), FakeReleases("0.4.0"))
    result = service.update(current="0.2.0")
    assert uv.commands == [install_command(f"heinzel @ git+{REPO}@v0.4.0", PLUGIN)]
    assert (result.before, result.after, result.latest, result.updated) == ("0.2.0", "0.4.0", "0.4.0", True)
    assert result.message.splitlines()[0] == "Updated hz 0.2.0 → 0.4.0"


def test_a_manual_update_never_asks_for_the_acceptance_verdict(tmp_path):
    class Unaccepted(FakeReleases):
        def accepted(self, version: str, timeout: float) -> bool:
            pytest.fail("hz system update must not wait for acceptance")

    uv = FakeUv("0.2.0")
    service = UpdateService(installation(tmp_path, f'git = "{REPO}?rev=v0.2.0"', uv), Unaccepted("0.4.0"))
    assert service.update(current="0.2.0").updated


def test_the_latest_release_installed_changes_nothing(tmp_path):
    uv = FakeUv("0.4.0")
    service = UpdateService(installation(tmp_path, f'git = "{REPO}?rev=v0.4.0"', uv), FakeReleases("0.4.0"))
    result = service.update(current="0.4.0")
    assert uv.commands == []
    assert (result.message, result.pinned_to, result.updated) == ("hz 0.4.0 is up to date (releases).", "v0.4.0", False)


def test_never_moves_back_to_a_lower_release(tmp_path):
    uv = FakeUv("0.5.0")
    service = UpdateService(installation(tmp_path, f'git = "{REPO}?rev=v0.5.0"', uv), FakeReleases("0.4.0"))
    assert service.update(current="0.5.0").message == (
        "You stay on hz 0.5.0 until Stable is newer; it has 0.4.0 now. Nothing is downgraded."
    )
    assert uv.commands == []


@pytest.mark.parametrize(("current", "prereleases"), [("0.2.0", False), ("0.5.0rc1", False)])
def test_the_stable_channel_never_moves_to_a_pre_release_even_from_one(tmp_path, current, prereleases):
    releases = FakeReleases("9.0.0")
    UpdateService(installation(tmp_path, f'git = "{REPO}?rev=v{current}"', FakeUv(current)), releases).update(
        current=current
    )
    assert releases.asked == [prereleases]


def test_an_unreachable_release_source_is_an_error_that_says_what_to_do(tmp_path):
    uv = FakeUv("0.2.0")
    service = UpdateService(installation(tmp_path, f'git = "{REPO}?rev=v0.2.0"', uv), FakeReleases(OSError("offline")))
    with pytest.raises(HeinzelError, match=r"\(offline\); hz 0.2.0 stays at v0.2.0") as raised:
        service.update(current="0.2.0")
    assert f"hz system update --source git+{REPO}@vX.Y.Z" in str(raised.value)
    assert uv.commands == []


HINT = "A release newer than this build exists: run hz system update --source git+{repo}@v{tag} to switch to releases."


@pytest.mark.parametrize(
    ("core", "pinned", "says"),
    [
        (f'git = "{REPO}?rev=feature"', "feature", (f"Pinned to feature; to get its newest commit run: "
         f"hz system update --source git+{REPO}@feature\n" + HINT.format(repo=REPO, tag="0.4.0"))),
        (f'git = "{REPO}?rev=1a2b3c4"', "1a2b3c4", (f"Pinned to commit 1a2b3c4. To update to the latest release "
         f"(0.4.0) run: hz system update --source git+{REPO}@v0.4.0")),
        ('directory = "/src/heinzel"', "/src/heinzel", ("Installed from /src/heinzel; to update, run hz system update "
         "--source with a newer build.\nA release newer than this build exists: run hz system update --source "
         "git+https://github.com/helmut-hoffer-von-ankershoffen/heinzel@v0.4.0 to switch to releases.")),
    ],
)  # fmt: skip
def test_a_branch_commit_or_local_install_is_left_alone_with_the_command_that_moves_it(tmp_path, core, pinned, says):
    uv = FakeUv("0.2.0")
    result = UpdateService(installation(tmp_path, core, uv), FakeReleases("0.4.0")).update(current="0.2.0")
    assert uv.commands == []
    assert (result.pinned_to, result.updated, result.latest, result.message) == (pinned, False, "0.4.0", says)
    assert result.next[0] in says


def test_a_pinned_install_never_suggests_an_older_release(tmp_path):
    uv = FakeUv("0.5.0.dev3")
    result = UpdateService(installation(tmp_path, f'git = "{REPO}?rev=feature"', uv), FakeReleases("0.4.0")).update(
        current="0.5.0.dev3"
    )
    assert (
        result.message
        == f"Pinned to feature; to get its newest commit run: hz system update --source git+{REPO}@feature"
    )
    assert result.next == [f"hz system update --source git+{REPO}@feature"]


def test_without_the_latest_release_a_pinned_install_suggests_no_release(tmp_path):
    uv = FakeUv("0.2.0")
    service = UpdateService(installation(tmp_path, f'git = "{REPO}?rev=feature"', uv), FakeReleases(OSError("offline")))
    result = service.update(current="0.2.0")
    assert result.latest is None
    assert "release" not in result.message
    assert result.next == [f"hz system update --source git+{REPO}@feature"]


def test_a_main_install_is_updated_in_place_keeping_plugins(tmp_path):
    uv = FakeUv("0.5.0.dev3")
    service = UpdateService(installation(tmp_path, f'git = "{REPO}?rev=main"', uv), FakeReleases("0.4.0"))
    uv.next_version = "0.5.0.dev7"  # what uv finds on main
    result = service.update(current="0.5.0.dev3", channel="main")
    assert uv.commands == [install_command(f"heinzel @ git+{REPO}@main", PLUGIN)]
    assert (result.message.splitlines()[0], result.updated, result.after, result.next) == (
        "Updated hz 0.5.0-dev.3 → 0.5.0-dev.7",
        True,
        "0.5.0.dev7",
        [],
    )


def test_a_main_install_on_the_newest_commit_is_up_to_date_without_a_release_hint_when_newer_than_the_release(tmp_path):
    uv = FakeUv("0.5.0.dev3")
    service = UpdateService(installation(tmp_path, f'git = "{REPO}?rev=main"', uv), FakeReleases("0.4.0"))
    result = service.update(current="0.5.0.dev3", channel="main")
    assert (result.message, result.updated, result.next) == ("hz 0.5.0-dev.3 is up to date (main).", False, [])


def test_a_main_install_hints_at_a_release_newer_than_the_installed_version(tmp_path):
    uv = FakeUv("0.4.0.dev3")
    service = UpdateService(installation(tmp_path, f'git = "{REPO}?rev=main"', uv), FakeReleases("0.4.0"))
    result = service.update(current="0.4.0.dev3", channel="main")
    command = f"hz system update --source git+{REPO}@v0.4.0"
    assert (
        result.message == "hz 0.4.0-dev.3 is up to date (main).\nA release newer than this build exists: "
        f"run {command} to switch to releases."
    )
    assert (result.next, result.updated) == ([command], False)


def test_a_main_install_with_an_unreachable_release_source_still_updates(tmp_path):
    uv = FakeUv("0.5.0.dev3")
    service = UpdateService(installation(tmp_path, f'git = "{REPO}?rev=main"', uv), FakeReleases(OSError("offline")))
    result = service.update(current="0.5.0.dev3", channel="main")
    assert (result.message, result.latest, result.next) == ("hz 0.5.0-dev.3 is up to date (main).", None, [])


@pytest.mark.parametrize(
    ("core", "requirement"),
    [(f'git = "{REPO}"', f"heinzel @ git+{REPO}"), ('specifier = ">=0.1"', "heinzel>=0.1")],
)
def test_a_default_branch_or_index_install_is_reinstalled_asking_again_with_its_plugins(tmp_path, core, requirement):
    uv = FakeUv("0.2.0")
    releases = FakeReleases()
    result = UpdateService(installation(tmp_path, core, uv), releases).update(current="0.2.0")
    assert releases.asked == ([] if core.startswith("git") else [False])
    assert uv.commands == [install_command(requirement, PLUGIN)]
    assert result.message.splitlines()[0] == (
        "hz 0.2.0 is up to date."
        if core.startswith("git")
        else "hz 0.2.0 stays installed. The newest stable release is 0.4.0. uv kept the existing selection."
    )


@pytest.mark.parametrize(
    ("core", "requirement", "pinned_to"),
    [("", "heinzel", None), ('specifier = "==0.2.0"', "heinzel==0.2.0", "==0.2.0")],
)
def test_unchanged_index_install_says_when_the_newest_release_could_not_be_checked(
    tmp_path, core, requirement, pinned_to
):
    uv = FakeUv("0.2.0")
    releases = FakeReleases(OSError("offline discovery"))
    service = UpdateService(installation(tmp_path, core, uv), releases)
    result = service.update(current="0.2.0")
    assert releases.asked == [False]
    assert uv.commands == [install_command(requirement, PLUGIN)]
    assert (result.after, result.latest, result.pinned_to, result.updated) == ("0.2.0", None, pinned_to, False)
    assert result.message.splitlines() == [
        "hz 0.2.0 stays installed. The newest stable release could not be checked.",
        "hz asks again with the next `hz system update`, and by itself while automatic updates are on.",
    ]
    assert [(plugin.distribution, plugin.status) for plugin in result.plugins] == [("heinzel-acme", "unchanged")]


@pytest.mark.parametrize("reset", [None, 1_796_655_515])
def test_a_rate_limited_release_check_says_github_is_rate_limiting_and_when_to_try_again(tmp_path, reset):
    uv = FakeUv("0.2.0")
    releases = FakeReleases(RateLimitedError(reset, authenticated=False))
    result = UpdateService(installation(tmp_path, "", uv), releases).update(current="0.2.0")
    when = time.strftime("%H:%M", time.localtime(reset)) if reset else "later"
    assert (result.after, result.latest) == ("0.2.0", None)
    assert result.message.splitlines()[0] == (
        "hz 0.2.0 stays installed. The newest stable release could not be checked: GitHub is rate limiting release "
        f"checks from this network until {when}. Run `hz system update` again then."
    )


def test_a_used_up_github_api_limit_still_finds_and_installs_the_newest_release_from_pypi(tmp_path, monkeypatch):
    """The anonymous REST API answers 403 with no requests left; PyPI and github.com's download URL still answer."""

    def rate_limited(*handlers):
        def refuse(request, timeout):
            headers = email.message.Message()
            headers["X-RateLimit-Remaining"] = "0"
            raise urllib.error.HTTPError(request.full_url, 403, "rate limit exceeded", headers, io.BytesIO())

        return SimpleNamespace(open=refuse)

    index = {
        "releases": {
            version: [
                {
                    "filename": f"heinzel-{version}-py3-none-any.whl",
                    "yanked": False,
                    "digests": {"sha256": "a" * 64},
                    "upload_time_iso_8601": "2026-12-16T07:17:25Z",
                }
            ]
            for version in ("0.2.0", "0.4.0", "0.5.0rc1")
        }
    }
    monkeypatch.setattr(_github.urllib.request, "build_opener", rate_limited)
    # `urlopen` keeps the opener it builds for the whole process: start without one, and drop this fake afterwards.
    monkeypatch.setattr(_github.urllib.request, "_opener", None)
    monkeypatch.setattr(_release_index, "_get", lambda url, etag, timeout: (200, None, json.dumps(index).encode()))
    tag_page = f"https://github.com/{DEFAULT_REPOSITORY}/releases/tag/v0.4.0"  # Latest: never held for acceptance
    monkeypatch.setattr(
        _github,
        "_head",
        lambda url, timeout: (
            302,
            tag_page if url.endswith("/latest") else "https://release-assets.githubusercontent.com/w",
        ),
    )
    _github._CONDITIONAL.clear()
    uv = FakeUv("0.2.0")
    releases = GitHubReleases(DEFAULT_REPOSITORY, cache_dir=tmp_path / "cache")
    result = UpdateService(installation(tmp_path, f'git = "{REPO}?rev=v0.2.0"', uv), releases).update(current="0.2.0")
    assert (result.after, result.latest, result.updated) == ("0.4.0", "0.4.0", True)


def test_a_later_release_check_does_not_repeat_an_earlier_rate_limit(tmp_path):
    uv = FakeUv("0.2.0")
    releases = FakeReleases(RateLimitedError(None, authenticated=False))
    service = UpdateService(installation(tmp_path, "", uv), releases)
    service.update(current="0.2.0")
    releases.highest = OSError("offline discovery")
    result = service.update(current="0.2.0")
    assert result.message.splitlines()[0] == "hz 0.2.0 stays installed. The newest stable release could not be checked."


def test_unchanged_index_install_is_up_to_date_when_the_latest_release_is_confirmed(tmp_path):
    uv = FakeUv("0.2.0")
    releases = FakeReleases("0.2.0")
    result = UpdateService(installation(tmp_path, "", uv), releases).update(current="0.2.0")
    assert releases.asked == [False]
    assert (result.after, result.latest, result.updated) == ("0.2.0", "0.2.0", False)
    assert result.message == "hz 0.2.0 is up to date."


def test_an_unchanged_explicit_index_source_does_not_try_release_discovery(tmp_path):
    uv = FakeUv("0.2.0")
    releases = FakeReleases(OSError("offline discovery"))
    service = UpdateService(installation(tmp_path, "", uv), releases)
    result = service.update("heinzel==0.2.0", current="0.2.0")
    assert releases.asked == []
    assert uv.commands == [install_command("heinzel==0.2.0", PLUGIN)]
    assert result.message == "Reinstalled hz 0.2.0 from heinzel==0.2.0"


def test_an_upgrade_that_brings_a_newer_version_says_so(tmp_path):
    uv = FakeUv("0.2.0")
    service = UpdateService(installation(tmp_path, f'git = "{REPO}"', uv), FakeReleases())
    uv.next_version = "0.3.0"  # what uv finds on the default branch
    assert service.update(current="0.2.0").message.splitlines()[0] == "Updated hz 0.2.0 → 0.3.0"


def test_source_reinstalls_from_there_keeping_plugins(tmp_path):
    uv = FakeUv("0.4.0")
    service = UpdateService(installation(tmp_path, f'git = "{REPO}?rev=main"', uv), FakeReleases())
    wheel = tmp_path / "heinzel-0.4.0-py3-none-any.whl"
    wheel.touch()
    result = service.update(str(wheel), current="0.4.0")
    assert uv.commands == [install_command(f"heinzel @ {wheel.as_uri()}", PLUGIN)]
    assert (result.message.splitlines()[0], result.updated) == (f"Reinstalled hz 0.4.0 from {wheel}", True)


def test_a_plugin_that_does_not_allow_the_release_is_kept_and_hz_updates(tmp_path):
    uv = FakeUv("0.2.0")
    uv.failures = [BLOCKED]
    uv.available = {"heinzel-acme": "1.0.0"}
    service = UpdateService(installation(tmp_path, f'git = "{REPO}?rev=v0.2.0"', uv), FakeReleases("0.4.0"))
    result = service.update(current="0.2.0")
    core = f"heinzel @ git+{REPO}@v0.4.0"
    assert uv.commands == [install_command(core, PLUGIN), install_command(core, PLUGIN)]
    assert (result.after, result.updated) == ("0.4.0", True)
    [acme] = result.plugins
    assert (acme.distribution, acme.status, acme.disabled, acme.before, acme.after) == (
        "heinzel-acme", "failed", False, "1.0.0", "1.0.0",
    )  # fmt: skip
    assert "depends on heinzel<0.3" in str(acme.reason)
    assert "stays at 1.0.0" in str(acme.reason)
    assert "Plugin heinzel-acme: failed." in result.message


def test_a_plugin_that_cannot_be_kept_either_is_taken_out_with_the_command_that_brings_it_back(tmp_path):
    uv = FakeUv("0.2.0")
    uv.failures = [BLOCKED, BLOCKED]
    service = UpdateService(installation(tmp_path, f'git = "{REPO}?rev=v0.2.0"', uv), FakeReleases("0.4.0"))
    result = service.update(current="0.2.0")
    assert uv.commands[-1] == install_command(f"heinzel @ git+{REPO}@v0.4.0")
    assert (result.after, result.updated) == ("0.4.0", True)
    [acme] = result.plugins
    assert (acme.status, acme.disabled, acme.after) == ("failed", True, None)
    assert acme.next == [f"hz system plugin add {shlex.quote(PLUGIN)} --confirm"]


def test_an_index_plugin_is_kept_at_its_version_when_the_newer_one_blocks(tmp_path):
    uv = FakeUv("0.2.0")
    uv.plugins, uv.available = {"heinzel-acme": "1.0.0"}, {"heinzel-acme": "2.0.0"}
    uv.failures = [BLOCKED]
    target = installation(tmp_path, f'git = "{REPO}?rev=v0.2.0"', uv)
    (target.prefix / "uv-receipt.toml").write_text(
        f'[tool]\nrequirements = [{{ name = "heinzel", git = "{REPO}?rev=v0.2.0" }},'
        ' { name = "heinzel-acme", specifier = ">=1" }]\n',
        encoding="utf-8",
    )
    _bind_target(target)
    result = UpdateService(target, FakeReleases("0.4.0")).update(current="0.2.0")
    assert uv.commands[-1][-1] == "heinzel-acme==1.0.0"
    assert (result.plugins[0].status, result.plugins[0].after) == ("failed", "1.0.0")


def test_a_plugin_follows_a_newer_version_in_the_same_run_as_hz(tmp_path):
    uv = FakeUv("0.2.0")
    uv.available = {"heinzel-acme": "1.2.0"}
    result = UpdateService(installation(tmp_path, f'git = "{REPO}?rev=v0.2.0"', uv), FakeReleases("0.4.0")).update(
        current="0.2.0"
    )
    assert len(uv.commands) == 1  # one resolver step for hz and its plugins
    assert [(p.status, p.before, p.after) for p in result.plugins] == [("upgraded", "1.0.0", "1.2.0")]
    assert "Plugin heinzel-acme: upgraded 1.0.0 → 1.2.0." in result.message


def test_plugin_revision_stays_independent_of_the_core_release(tmp_path):
    uv = FakeUv("0.2.0")
    target = installation(tmp_path, f'git = "{REPO}?rev=v0.2.0"', uv)
    (target.prefix / "uv-receipt.toml").write_text(
        f'[tool]\nrequirements = [{{ name = "heinzel", git = "{REPO}?rev=v0.2.0" }},'
        f' {{ name = "heinzel-clock", git = "{REPO}?subdirectory=plugins%2Fheinzel-clock&rev=v0.2.0" }}]\n',
        encoding="utf-8",
    )
    _bind_target(target)
    UpdateService(target, FakeReleases("0.4.0")).update(current="0.2.0")
    assert uv.commands[0][-1] == f"heinzel-clock @ git+{REPO}@v0.2.0#subdirectory=plugins/heinzel-clock"


@pytest.fixture
def gh_helper_environment(monkeypatch):
    original_environment = _update_install.subprocess_environment

    def environment():
        return original_environment() | {
            "GIT_CONFIG_COUNT": "1",
            "GIT_CONFIG_KEY_0": "color.ui",
            "GIT_CONFIG_VALUE_0": "never",
        }

    # Supply the preceding slot only to fake-uv update calls. Real Git keeps the host's configuration.
    monkeypatch.setattr(_update_install, "subprocess_environment", environment)
    monkeypatch.setattr("shutil.which", lambda name, **_: "/fixture/gh" if name == "gh" else None)
    return {
        "GIT_CONFIG_COUNT": "2",
        "GIT_CONFIG_KEY_1": "credential.https://github.com.helper",
        "GIT_CONFIG_VALUE_1": "!/fixture/gh auth git-credential",
    }


def test_a_private_git_plugin_is_fetched_with_the_gh_login(tmp_path, gh_helper_environment):
    uv = FakeUv("0.2.0")
    UpdateService(installation(tmp_path, f'git = "{REPO}?rev=v0.2.0"', uv), FakeReleases("0.4.0")).update(
        current="0.2.0"
    )
    environment = uv.environments[0]
    assert {key: value for key, value in environment.items() if key.startswith("GIT_CONFIG_")} == gh_helper_environment


def test_a_floating_plugin_is_asked_again_when_hz_is_up_to_date(tmp_path):
    uv = FakeUv("0.4.0")
    uv.available = {"heinzel-acme": "1.1.0"}
    target = installation(tmp_path, f'git = "{REPO}?rev=v0.4.0"', uv)
    (target.prefix / "uv-receipt.toml").write_text(
        f'[tool]\nrequirements = [{{ name = "heinzel", git = "{REPO}?rev=v0.4.0" }},'
        f' {{ name = "heinzel-acme", git = "{REPO}-acme?rev=main" }}]\n',
        encoding="utf-8",
    )
    _bind_target(target)
    result = UpdateService(target, FakeReleases("0.4.0")).update(current="0.4.0")
    assert uv.commands == [install_command(f"heinzel @ git+{REPO}@v0.4.0", f"heinzel-acme @ git+{REPO}-acme@main")]
    assert (result.updated, result.plugins[0].status) == (True, "upgraded")


def test_a_floating_plugin_that_fails_never_touches_an_up_to_date_hz(tmp_path):
    uv = FakeUv("0.4.0")
    uv.failures = [BLOCKED, BLOCKED]
    target = installation(tmp_path, f'git = "{REPO}?rev=v0.4.0"', uv)
    (target.prefix / "uv-receipt.toml").write_text(
        f'[tool]\nrequirements = [{{ name = "heinzel", git = "{REPO}?rev=v0.4.0" }},'
        ' { name = "heinzel-acme", specifier = ">=1" }]\n',
        encoding="utf-8",
    )
    _bind_target(target)
    result = UpdateService(target, FakeReleases("0.4.0")).update(current="0.4.0")
    assert (result.updated, result.after, result.plugins[0].status) == (False, "0.4.0", "failed")


def test_hz_that_cannot_be_installed_even_without_plugins_is_an_error_that_does_not_ask_to_remove_plugins(tmp_path):
    uv = FakeUv("0.2.0")
    uv.failures = [BLOCKED] * 3
    service = UpdateService(installation(tmp_path, f'git = "{REPO}?rev=v0.2.0"', uv), FakeReleases("0.4.0"))
    with pytest.raises(HeinzelError) as raised:
        service.update(current="0.2.0")
    assert "Could not update hz 0.2.0 to v0.4.0." in str(raised.value)
    assert "hz 0.2.0 is still installed, with every plugin." in str(raised.value)
    assert "plugin remove" not in str(raised.value)
    assert BLOCKED.splitlines()[0] in str(raised.value)


def test_a_failure_that_is_no_conflict_leaves_the_plugins_alone(tmp_path):
    uv = FakeUv("0.2.0")
    uv.failures = ["fatal: could not read Username for 'https://github.com'"]
    service = UpdateService(installation(tmp_path, f'git = "{REPO}?rev=v0.2.0"', uv), FakeReleases("0.4.0"))
    with pytest.raises(HeinzelError, match="could not read Username"):
        service.update(current="0.2.0")
    assert len(uv.commands) == 1


def test_a_branch_pinned_hz_is_not_moved_by_refreshing_its_plugins(tmp_path):
    uv = FakeUv("0.2.0")
    target = installation(tmp_path, f'git = "{REPO}?rev=feature"', uv)
    (target.prefix / "uv-receipt.toml").write_text(
        f'[tool]\nrequirements = [{{ name = "heinzel", git = "{REPO}?rev=feature" }},'
        ' { name = "heinzel-acme", specifier = ">=1" }]\n',
        encoding="utf-8",
    )
    _bind_target(target)
    UpdateService(target, FakeReleases("0.4.0")).update(current="0.2.0")
    assert uv.commands == []


def test_a_git_plugin_is_kept_at_the_commit_it_has(tmp_path):
    uv = FakeUv("0.2.0")
    uv.failures = [BLOCKED]
    target = installation(tmp_path, f'git = "{REPO}?rev=v0.2.0"', uv)
    (target.prefix / "uv-receipt.toml").write_text(
        f'[tool]\nrequirements = [{{ name = "heinzel", git = "{REPO}?rev=v0.2.0" }},'
        f' {{ name = "heinzel-acme", git = "{REPO}-acme?rev=main" }}]\n',
        encoding="utf-8",
    )
    _bind_target(target)
    uv.hz = (
        lambda *args: (  # type: ignore[method-assign]
            json.dumps([{"distribution": "heinzel-acme", "version": "1.0.0", "revision": "abc1234"}])
            if args[:3] == ("system", "plugin", "list")
            else f"hz {uv.version}\n"
        )
    )
    target.hz = uv.hz  # type: ignore[method-assign]
    UpdateService(target, FakeReleases("0.4.0")).update(current="0.2.0")
    assert uv.commands[-1][-1] == f"heinzel-acme @ git+{REPO}-acme@abc1234"


def test_a_broken_environment_after_a_failure_is_restored(tmp_path):
    uv = FakeUv("0.2.0")
    uv.failures, uv.hz_starts = ["network down"], False
    service = UpdateService(installation(tmp_path, f'git = "{REPO}?rev=v0.2.0"', uv), FakeReleases("0.4.0"))
    with pytest.raises(HeinzelError, match=r"Could not update hz 0\.2\.0 to v0\.4\.0\.\nhz 0\.2\.0 was restored"):
        service.update(current="0.2.0")
    assert uv.commands[-1] == install_command(f"heinzel @ git+{REPO}@v0.2.0", PLUGIN, refresh=False)


def test_when_restoring_fails_too_the_error_gives_the_command(tmp_path):
    uv = FakeUv("0.2.0")
    uv.failures, uv.hz_starts = ["network down", "still down"], False
    service = UpdateService(installation(tmp_path, f'git = "{REPO}?rev=v0.2.0"', uv), FakeReleases("0.4.0"))
    with pytest.raises(HeinzelError, match="hz may not start; restore it with: UV_TOOL_DIR=") as raised:
        service.update(current="0.2.0")
    assert "UV_TOOL_BIN_DIR=" in str(raised.value)
    assert "uv tool install --reinstall" in str(raised.value)


def test_outside_a_uv_tool_environment_update_refuses(tmp_path):
    service = UpdateService(Installation(Progress(), prefix=tmp_path, uv="uv"), FakeReleases())
    with pytest.raises(HeinzelError, match="wasn't installed with `uv tool install`"):
        service.update()


def test_blocking_plugins_are_the_ones_uv_names():
    plugins = [PLUGIN, "heinzel-acme-extra @ file:///src/extra", "heinzel-other==1.0", "not a requirement !"]
    assert blocking_plugins(plugins, BLOCKED) == ["heinzel-acme"]
    assert blocking_plugins(plugins, "heinzel-other==1.0 depends on heinzel<0.3; heinzel-acme-extra too") == [
        "heinzel-acme-extra",
        "heinzel-other",
    ]


def test_a_new_hz_that_does_not_start_is_restored(tmp_path):
    uv = FakeUv("0.2.0")
    target = installation(tmp_path, f'git = "{REPO}?rev=v0.2.0"', uv)

    def install_breaking_hz(command, environment=None):
        result = uv(command, environment)
        uv.hz_starts = len(uv.commands) > 1  # the update breaks hz, the restore mends it
        return result

    target._runner = install_breaking_hz
    with pytest.raises(HeinzelError, match=r"uv installed v0\.4\.0, but hz doesn't start\.\nhz .* was restored"):
        UpdateService(target, FakeReleases("0.4.0")).update(current="0.2.0")
    assert uv.commands[-1] == install_command(f"heinzel @ git+{REPO}@v0.2.0", PLUGIN, refresh=False)


def test_two_blocking_plugins_are_both_named():
    uv_output = "heinzel-acme==1.0.0 and heinzel-zeta==2.0 depend on heinzel<0.3"
    assert blocking_plugins(["heinzel-zeta==2.0", PLUGIN], uv_output) == ["heinzel-zeta", "heinzel-acme"]


def test_channel_release_moves_a_main_install_to_the_newest_release_and_stays_there(tmp_path):
    uv = FakeUv("0.3.0.dev1")
    service = UpdateService(installation(tmp_path, f'git = "{REPO}?rev=main"', uv), FakeReleases("0.4.0"))
    result = service.update(current="0.3.0.dev1")
    assert uv.commands == [install_command(f"heinzel @ git+{REPO}@v0.4.0", PLUGIN)]
    assert result.message.splitlines()[0] == "Updated hz 0.3.0-dev.1 → 0.4.0"


def test_a_main_install_ahead_of_the_latest_release_stays_and_says_when_it_moves(tmp_path):
    uv = FakeUv("0.5.0.dev3")
    service = UpdateService(installation(tmp_path, f'git = "{REPO}?rev=main"', uv), FakeReleases("0.4.0"))
    result = service.update(current="0.5.0.dev3")
    assert uv.commands == []
    assert result.message == (
        "hz 0.5.0.dev3 (main) is ahead of the latest release, 0.4.0; it moves to releases with the next release.\n"
        "To stay on main: hz system update --channel main"
    )


def test_channel_main_moves_a_release_install_to_main(tmp_path):
    uv = FakeUv("0.4.0")
    service = UpdateService(installation(tmp_path, f'git = "{REPO}?rev=v0.4.0"', uv), FakeReleases("0.4.0"))
    service.update(current="0.4.0", channel="main")
    assert uv.commands == [install_command(f"heinzel @ git+{REPO}@main", PLUGIN)]


def test_channel_release_on_a_release_install_is_the_plain_update(tmp_path):
    uv = FakeUv("0.4.0")
    service = UpdateService(installation(tmp_path, f'git = "{REPO}?rev=v0.4.0"', uv), FakeReleases("0.4.0"))
    assert service.update(current="0.4.0", channel="release").message == "hz 0.4.0 is up to date (releases)."


def test_failed_update_restores_with_scoped_target_after_receipt_and_shim_are_removed(tmp_path):
    class DestructiveFakeUv(FakeUv):
        def __call__(self, command, environment=None):
            if not self.commands:
                (target.prefix / "uv-receipt.toml").unlink()
                (target.prefix.parent.parent / "entrypoints" / "hz").unlink()
                self.hz_starts = False
            else:
                (target.prefix / "uv-receipt.toml").write_text(receipt)
                (target.prefix.parent.parent / "entrypoints" / "hz").symlink_to(target.prefix / "bin" / "hz")
            return super().__call__(command, environment)

    uv = DestructiveFakeUv("0.2.0")
    uv.failures = ["network down"]
    target = installation(tmp_path, f'git = "{REPO}?rev=v0.2.0"', uv)
    receipt = (target.prefix / "uv-receipt.toml").read_text()
    service = UpdateService(target, FakeReleases("0.4.0"))
    with pytest.raises(HeinzelError, match="was restored, with every plugin"):
        service.update(current="0.2.0")
    assert len(uv.commands) == 2
    assert all(env["UV_TOOL_DIR"] == str(target.prefix.parent) for env in uv.environments)
    assert all(env["UV_TOOL_BIN_DIR"] == str(target.prefix.parent.parent / "entrypoints") for env in uv.environments)
    (target.prefix / "uv-receipt.toml").unlink()
    with pytest.raises(HeinzelError, match="Cannot verify the running uv tool"):
        target.attempt(target.tool_install_command("heinzel", []), "later unrelated operation")


@pytest.mark.parametrize("identical", [False, True])
@pytest.mark.parametrize("plugin_refresh", [False, True])
def test_failed_update_probes_only_an_identical_restored_generation(tmp_path, identical, plugin_refresh):
    class ChangedFakeUv(FakeUv):
        def __call__(self, command, environment=None):
            (target.prefix / "bin/hz").write_text("changed" if not self.commands or not identical else "fixture")
            return super().__call__(command, environment)

    current = "0.4.0" if plugin_refresh else "0.2.0"
    uv = ChangedFakeUv(current)
    uv.failures = ["network down"]
    target = installation(tmp_path, f'git = "{REPO}?rev=v{current}"', uv)
    if plugin_refresh:
        (target.prefix / "uv-receipt.toml").write_text(
            f'[tool]\nrequirements = [{{ name = "heinzel", git = "{REPO}?rev=v{current}" }},'
            ' { name = "heinzel-acme", specifier = ">=1" }]\n'
        )
        _bind_target(target)
    probes = []

    def probe(*args):
        if uv.commands and args == ("--version",):
            probes.append(args)
        return uv.hz(*args)

    target.hz = probe  # type: ignore[method-assign]
    expected = "was restored" if identical else "restore it with"
    service = UpdateService(target, FakeReleases("0.4.0"))
    if plugin_refresh:
        assert expected in service.update(current=current).message
    else:
        with pytest.raises(HeinzelError, match=expected):
            service.update(current=current)
    assert len(uv.commands) == 2
    assert len(probes) == (1 if identical else 0)


def test_failed_plugin_refresh_restores_removed_tool_in_same_scope(tmp_path):
    class DestructiveFakeUv(FakeUv):
        def __call__(self, command, environment=None):
            if not self.commands:
                (target.prefix / "uv-receipt.toml").unlink()
                (target.prefix.parent.parent / "entrypoints" / "hz").unlink()
                self.hz_starts = False
            else:
                (target.prefix / "uv-receipt.toml").write_text(receipt)
                (target.prefix.parent.parent / "entrypoints" / "hz").symlink_to(target.prefix / "bin" / "hz")
            return super().__call__(command, environment)

    uv = DestructiveFakeUv("0.4.0")
    uv.failures = ["network down"]
    target = installation(tmp_path, f'git = "{REPO}?rev=v0.4.0"', uv)
    (target.prefix / "uv-receipt.toml").write_text(
        f'[tool]\nrequirements = [{{ name = "heinzel", git = "{REPO}?rev=v0.4.0" }},'
        ' { name = "heinzel-acme", specifier = ">=1" }]\n',
        encoding="utf-8",
    )
    _bind_target(target)
    receipt = (target.prefix / "uv-receipt.toml").read_text()
    result = UpdateService(target, FakeReleases("0.4.0")).update(current="0.4.0")
    assert len(uv.commands) == 2
    assert "was restored, with every plugin" in result.message
    assert result.plugins[0].status == "failed"


@pytest.mark.parametrize("plugin_refresh", [False, True])
def test_private_git_recovery_reuses_original_helper_environment(
    tmp_path, monkeypatch, plugin_refresh, gh_helper_environment
):
    monkeypatch.setenv("HZ_CREDENTIAL_EXAMPLE_TOKEN", "fictional-token")
    uv = FakeUv("0.4.0" if plugin_refresh else "0.2.0")
    uv.failures, uv.hz_starts = ["network down"], False
    current = "0.4.0" if plugin_refresh else "0.2.0"
    target = installation(tmp_path, f'git = "{REPO}?rev=v{current}"', uv)
    if plugin_refresh:
        (target.prefix / "uv-receipt.toml").write_text(
            f'[tool]\nrequirements = [{{ name = "heinzel", git = "{REPO}?rev=v{current}" }},'
            ' { name = "heinzel-acme", specifier = ">=1" }]\n',
            encoding="utf-8",
        )
        _bind_target(target)
    service = UpdateService(target, FakeReleases("0.4.0"))
    if plugin_refresh:
        assert "was restored" in service.update(current=current).message
    else:
        with pytest.raises(HeinzelError, match="was restored") as raised:
            service.update(current=current)
        assert "fictional-token" not in str(raised.value)
    assert len(uv.environments) == 2
    first, restore = uv.environments
    assert first == restore
    assert {key: value for key, value in first.items() if key.startswith("GIT_CONFIG_")} == gh_helper_environment
    assert "HZ_CREDENTIAL_EXAMPLE_TOKEN" not in first


def test_conflict_after_owned_shim_goes_dangling_restores_without_retrying_install(tmp_path):
    class DestructiveFakeUv(FakeUv):
        def __call__(self, command, environment=None):
            if not self.commands:
                (target.prefix / "bin" / "hz").unlink()
                self.hz_starts = False
            else:
                (target.prefix / "bin" / "hz").write_text("fixture")
            return super().__call__(command, environment)

    uv = DestructiveFakeUv("0.2.0")
    uv.failures = [BLOCKED]
    target = installation(tmp_path, f'git = "{REPO}?rev=v0.2.0"', uv)
    service = UpdateService(target, FakeReleases("0.4.0"))
    with pytest.raises(HeinzelError, match="was restored, with every plugin"):
        service.update(current="0.2.0")
    assert len(uv.commands) == 2
    assert uv.commands[1] == install_command(f"heinzel @ git+{REPO}@v0.2.0", PLUGIN, refresh=False)


def test_removed_interpreter_after_failed_update_still_triggers_restore(tmp_path, monkeypatch):
    class DestructiveFakeUv(FakeUv):
        def __call__(self, command, environment=None):
            if not self.commands:
                assert executable.resolve().is_relative_to(tmp_path.resolve())
                assert not executable.samefile(shared_interpreter)
                assert not executable.samefile(shared_base_interpreter)
                executable.unlink()
            else:
                executable.symlink_to(PYTHON)
            return super().__call__(command, environment)

    uv = DestructiveFakeUv("0.2.0")
    uv.failures = ["fixture collision"]
    target = installation(tmp_path, f'git = "{REPO}?rev=v0.2.0"', uv)
    executable = target.prefix / "bin" / "python"
    shared_interpreter = sys.executable
    shared_base_interpreter = sys._base_executable
    assert executable.resolve().is_relative_to(tmp_path.resolve())
    assert not executable.samefile(shared_interpreter)
    assert not executable.samefile(shared_base_interpreter)
    executable.write_text("#!/bin/sh\nprintf 'hz 0.2.0\\n'\n", encoding="utf-8")
    executable.chmod(0o700)
    monkeypatch.setattr(sys, "executable", str(executable))
    target.hz = Installation.hz.__get__(target)  # type: ignore[method-assign]
    service = UpdateService(target, FakeReleases("0.4.0"))
    with pytest.raises(HeinzelError, match="was restored, with every plugin"):
        service.update(current="0.2.0")
    assert len(uv.commands) == 2
    assert executable.is_file()
    assert uv.commands[1] == install_command(f"heinzel @ git+{REPO}@v0.2.0", PLUGIN, refresh=False)


@pytest.mark.parametrize("wrong", ["version", "plugin_source"])
def test_successful_update_rejects_wrong_metadata_before_starting_target(tmp_path, wrong):
    from heinzel.kernel.install._installed_metadata import inspect_requirements

    uv = FakeUv("0.2.0")
    target = installation(tmp_path, f'git = "{REPO}?rev=v0.2.0"', uv)
    site = target.prefix / "lib/python3.14/site-packages"
    site.mkdir(parents=True)
    for name, version, url, revision in [
        ("heinzel", "0.3.0" if wrong == "version" else "0.4.0", REPO, "v0.4.0"),
        ("heinzel-acme", "1.0.0", REPO + ("-other" if wrong == "plugin_source" else "-acme"), "v1.0.0"),
    ]:
        info = site / f"{name}-{version}.dist-info"
        info.mkdir()
        (info / "METADATA").write_text(f"Metadata-Version: 2.1\nName: {name}\nVersion: {version}\n")
        (info / "direct_url.json").write_text(
            json.dumps({"url": url, "vcs_info": {"vcs": "git", "requested_revision": revision, "commit_id": "a" * 40}})
        )
    target.verify_installed_requirements = lambda requirements, **kwargs: inspect_requirements(  # type: ignore[method-assign]
        target.prefix,
        requirements,
        kwargs.get("expected_version"),
        forbidden=kwargs.get("forbidden", ()),
        constraints=kwargs.get("constraints", ()),
    )
    calls = []

    def probe(*args):
        if uv.commands:
            calls.append(args)
        return uv.hz(*args)

    target.hz = probe  # type: ignore[method-assign]
    with pytest.raises(HeinzelError, match="metadata does not match"):
        UpdateService(target, FakeReleases("0.4.0")).update(current="0.2.0")
    assert len(uv.commands) == 1
    assert calls == []


def test_successful_fallback_refuses_a_dropped_plugin_still_installed(tmp_path):
    from heinzel.kernel.install._installed_metadata import inspect_requirements

    uv = FakeUv("0.2.0")
    uv.failures = [BLOCKED, BLOCKED]
    target = installation(tmp_path, f'git = "{REPO}?rev=v0.2.0"', uv)
    site = target.prefix / "lib/python3.14/site-packages"
    for name, direct in [
        ("heinzel", {"url": REPO, "vcs_info": {"vcs": "git", "requested_revision": "v0.4.0", "commit_id": "a" * 40}}),
        ("heinzel-acme", None),
    ]:
        info = site / f"{name}-0.4.0.dist-info"
        info.mkdir(parents=True)
        (info / "METADATA").write_text(f"Metadata-Version: 2.1\nName: {name}\nVersion: 0.4.0\n")
        if direct is not None:
            (info / "direct_url.json").write_text(json.dumps(direct))
    target.verify_installed_requirements = lambda requirements, **kwargs: inspect_requirements(  # type: ignore[method-assign]
        target.prefix,
        requirements,
        kwargs.get("expected_version"),
        forbidden=kwargs.get("forbidden", ()),
        constraints=kwargs.get("constraints", ()),
    )
    probes = []

    def probe(*args):
        if uv.commands:
            probes.append(args)
        return uv.hz(*args)

    target.hz = probe  # type: ignore[method-assign]
    with pytest.raises(HeinzelError, match="metadata does not match"):
        UpdateService(target, FakeReleases("0.4.0")).update(current="0.2.0")
    assert len(uv.commands) == 3
    assert probes == []


def test_failed_update_with_missing_original_generation_never_probes_recovery(tmp_path, monkeypatch):
    uv = FakeUv("0.2.0")
    uv.failures = ["network down"]
    target = installation(tmp_path, f'git = "{REPO}?rev=v0.2.0"', uv)
    calls = []

    def unavailable():
        msg = "generation unavailable"
        raise HeinzelError(msg)

    def probe(*args):
        if uv.commands:
            calls.append(args)
        return uv.hz(*args)

    monkeypatch.setattr(target, "startup_fingerprint", unavailable)
    target.hz = probe  # type: ignore[method-assign]
    with pytest.raises(HeinzelError, match="restore it with"):
        UpdateService(target, FakeReleases("0.4.0")).update(current="0.2.0")
    assert len(uv.commands) == 2
    assert calls == []


class FakeMutationLifecycle:
    def __init__(self, events, *, checkpoint_matched, active=True):
        self.events = events
        self.checkpoint_matched = checkpoint_matched
        self.active = active
        self.pending = False
        self.complete = False
        self.requested = False
        self.aborted = False

    def mutation(self, checkpoint, rollback_identity):
        from contextlib import contextmanager

        @contextmanager
        def guard():
            self.events.append("enter")
            self.pending = True
            assert checkpoint() is self.checkpoint_matched
            self.original_identity = rollback_identity()
            self.rollback_identity = rollback_identity
            yield self
            if self.aborted:
                return
            if not self.complete or not self.requested:
                msg = "mutation is uncertain"
                raise HeinzelError(msg)
            self.pending = False
            self.events.append("exit")

        return guard()

    def capture(self):
        from heinzel.kernel import DaemonHandoverPlan

        self.events.append("capture")
        return DaemonHandoverPlan(self.active, "darwin", "unit" if self.active else None)

    def record_added(self, constraints, options):
        self.added = (constraints, options)

    def verified_complete(self, expected):
        assert expected == "a" * 64
        self.events.append("verified")
        self.complete = True

    def abort_unchanged(self):
        if self.rollback_identity() != self.original_identity:
            msg = "installation identity changed"
            raise HeinzelError(msg)
        self.pending = False
        self.aborted = True
        self.events.append("abort")

    def request(self, plan):
        from heinzel.kernel import DaemonHandoverRequest

        self.events.append("request")
        self.requested = True
        return DaemonHandoverRequest(requested=plan.active, reason="fake manager")

    def finish_without_handover(self):
        self.events.append("left")
        self.aborted = True
        self.pending = False

    def finish_unproven(self, plan, *, restart):
        from heinzel.kernel import DaemonHandoverRequest

        self.events.append("unproven")
        self.aborted = True
        self.pending = False
        return DaemonHandoverRequest(requested=restart and plan.active, reason="fake manager")


def test_core_update_holds_lifecycle_from_before_uv_through_checkpoint_and_handover(tmp_path):
    events = []

    class TrackingUv(FakeUv):
        def __call__(self, command, environment=None):
            events.append("uv")
            return super().__call__(command, environment)

    uv = TrackingUv("0.2.0")
    target = installation(tmp_path, f'git = "{REPO}?rev=v0.2.0"', uv)
    target.startup_fingerprint = lambda: events.append("fingerprint") or "a" * 64  # type: ignore[method-assign]
    target.startup_state_matches = lambda: True  # type: ignore[method-assign]
    target.record_startup_state = lambda *, expected: events.append("checkpoint")  # type: ignore[method-assign]
    target.verify_installed_requirements = lambda requirements, **kwargs: (  # type: ignore[method-assign]
        events.append("metadata") or {"heinzel": "0.4.0", **uv.plugins}
    )
    lifecycle = FakeMutationLifecycle(events, checkpoint_matched=True)
    result = UpdateService(target, FakeReleases("0.4.0"), lifecycle=lifecycle).update(current="0.2.0")
    assert events.index("capture") < events.index("uv") < events.index("metadata") < events.index("checkpoint")
    assert events.index("checkpoint") < events.index("verified") < events.index("request") < events.index("exit")
    assert not lifecycle.pending
    # The handover was requested but no tick has reported yet: said once, on the daemon's own line, never claimed.
    assert [(head.head, head.status) for head in result.heads] == [("daemon", "pending")]
    assert "Daemon: pending. The daemon was asked to restart" in result.message


def plugin_refresh(tmp_path, events, *, newer: str | None):
    """A tool at hz 0.4.0 whose plugin follows the index, with `newer` the plugin's release there (none: no change)."""

    class TrackingUv(FakeUv):
        def __call__(self, command, environment=None):
            events.append("uv")
            return super().__call__(command, environment)

    uv = TrackingUv("0.4.0")
    if newer is not None:
        uv.available = {"heinzel-acme": newer}
    target = installation(tmp_path, f'git = "{REPO}?rev=v0.4.0"', uv)
    (target.prefix / "uv-receipt.toml").write_text(
        f'[tool]\nrequirements = [{{ name = "heinzel", git = "{REPO}?rev=v0.4.0" }},'
        ' { name = "heinzel-acme", specifier = ">=1" }]\n'
    )
    _bind_target(target)
    target.startup_fingerprint = lambda: events.append("fingerprint") or "a" * 64  # type: ignore[method-assign]
    target.startup_state_matches = lambda: False  # type: ignore[method-assign]
    target.record_startup_state = lambda *, expected: events.append("checkpoint")  # type: ignore[method-assign]
    target.verify_installed_requirements = lambda requirements, **kwargs: (  # type: ignore[method-assign]
        events.append("metadata") or {"heinzel": "0.4.0", **uv.plugins}
    )
    return target


def test_plugin_only_refresh_keeps_plain_sdk_unseeded_and_hands_over(tmp_path):
    events = []
    target = plugin_refresh(tmp_path, events, newer="1.2.0")
    lifecycle = FakeMutationLifecycle(events, checkpoint_matched=False)
    result = UpdateService(target, FakeReleases("0.4.0"), lifecycle=lifecycle).update(current="0.4.0")
    assert result.updated
    assert events.index("capture") < events.index("uv") < events.index("metadata") < events.index("request")
    assert "checkpoint" not in events
    assert not lifecycle.pending


def test_a_plugin_refresh_that_changes_nothing_does_not_hand_the_daemon_over(tmp_path):
    events = []
    target = plugin_refresh(tmp_path, events, newer=None)
    lifecycle = FakeMutationLifecycle(events, checkpoint_matched=False)
    result = UpdateService(target, FakeReleases("0.4.0"), lifecycle=lifecycle).update(current="0.4.0")
    assert not result.updated
    assert "abort" in events
    assert "request" not in events
    assert not lifecycle.pending
    assert "handover" not in result.message
    assert [(head.head, head.status) for head in result.heads] == [("daemon", "not-installed")]


def test_no_daemon_finishes_a_change_without_restarting_it_and_names_the_command(tmp_path):
    events = []
    target = plugin_refresh(tmp_path, events, newer="1.2.0")
    lifecycle = FakeMutationLifecycle(events, checkpoint_matched=False)
    result = UpdateService(target, FakeReleases("0.4.0"), lifecycle=lifecycle).update(current="0.4.0", daemon=False)
    assert "request" not in events
    assert "left" in events
    assert not lifecycle.pending
    [head] = result.heads
    assert (head.status, head.restarted) == ("pending", False)
    assert "still runs the old version: `hz system daemon restart`" in head.detail


def test_a_daemon_on_older_code_is_restarted_even_when_nothing_changed(tmp_path):
    events = []
    target = plugin_refresh(tmp_path, events, newer=None)
    lifecycle = FakeMutationLifecycle(events, checkpoint_matched=False)
    status = SimpleNamespace(installed=True, version="0.3.0", installed_version="0.4.0", version_mismatch=True)
    attestation = SimpleNamespace(status=lambda: status)
    service = UpdateService(target, FakeReleases("0.4.0"), lifecycle=lifecycle, daemon=attestation)
    result = service.update(current="0.4.0")
    assert not result.updated
    assert events.count("request") == 1  # once, by the stale daemon check, not by the plugin refresh
    [head] = result.heads
    assert head.head == "daemon"
    assert head.before == "0.3.0"


def test_a_daemon_that_runs_the_installed_code_is_left_alone_when_nothing_changed(tmp_path):
    events = []
    target = plugin_refresh(tmp_path, events, newer=None)
    lifecycle = FakeMutationLifecycle(events, checkpoint_matched=False)
    status = SimpleNamespace(installed=True, version="0.4.0", installed_version="0.4.0", version_mismatch=False)
    service = UpdateService(
        target, FakeReleases("0.4.0"), lifecycle=lifecycle, daemon=SimpleNamespace(status=lambda: status)
    )
    result = service.update(current="0.4.0")
    assert "request" not in events
    [head] = result.heads
    assert (head.status, head.restarted, head.version) == ("verified", False, "0.4.0")


def test_failed_unchanged_update_clears_its_pending_token(tmp_path):
    uv = FakeUv("0.2.0")
    uv.failures = ["network down"]
    target = installation(tmp_path, f'git = "{REPO}?rev=v0.2.0"', uv)
    target.startup_fingerprint = lambda: "a" * 64  # type: ignore[method-assign]
    target.startup_state_matches = lambda: False  # type: ignore[method-assign]
    lifecycle = FakeMutationLifecycle([], checkpoint_matched=False)
    with pytest.raises(HeinzelError, match="Could not update"):
        UpdateService(target, FakeReleases("0.4.0"), lifecycle=lifecycle).update(current="0.2.0")
    assert not lifecycle.pending
    assert lifecycle.aborted
    assert not lifecycle.requested


def test_required_lifecycle_unavailable_does_not_start_uv(tmp_path):
    uv = FakeUv("0.2.0")
    target = installation(tmp_path, f'git = "{REPO}?rev=v0.2.0"', uv)
    service = UpdateService(target, FakeReleases("0.4.0"), require_lifecycle=True)
    with pytest.raises(HeinzelError, match="lifecycle boundary is unavailable"):
        service.update(current="0.2.0")
    assert not uv.commands


def test_plugin_inventory_mismatch_leaves_mutation_pending(tmp_path):
    events = []
    uv = FakeUv("0.2.0")
    target = installation(tmp_path, f'git = "{REPO}?rev=v0.2.0"', uv)
    target.startup_fingerprint = lambda: "a" * 64  # type: ignore[method-assign]
    target.startup_state_matches = lambda: False  # type: ignore[method-assign]
    target.verify_installed_requirements = lambda requirements, **kwargs: {  # type: ignore[method-assign]
        "heinzel": "0.4.0",
        "heinzel-acme": "9.0.0",
    }
    lifecycle = FakeMutationLifecycle(events, checkpoint_matched=False)
    with pytest.raises(HeinzelError, match="plugin inventory does not match"):
        UpdateService(target, FakeReleases("0.4.0"), lifecycle=lifecycle).update(current="0.2.0")
    assert lifecycle.pending
    assert not lifecycle.requested


def test_builtin_update_factory_uses_registered_lifecycle(make_kernel, tmp_path):
    from heinzel.kernel import DaemonInstallationLifecycle

    events = []
    uv = FakeUv("0.2.0")
    target = installation(tmp_path, f'git = "{REPO}?rev=v0.2.0"', uv)
    target.startup_fingerprint = lambda: "a" * 64  # type: ignore[method-assign]
    target.startup_state_matches = lambda: False  # type: ignore[method-assign]
    lifecycle = FakeMutationLifecycle(events, checkpoint_matched=False)
    kernel = make_kernel(builtins=True)
    kernel.bind(Installation, target)
    kernel.bind(ReleaseSource, FakeReleases("0.4.0"))
    kernel.bind(DaemonInstallationLifecycle, lifecycle)
    kernel.resolve(UpdateService).update(current="0.2.0")
    assert events == ["enter", "capture", "verified", "request", "exit"]
    assert not lifecycle.pending


def test_stale_selection_after_another_update_is_rejected_without_uv_or_plugin_loss(tmp_path):
    events = []
    uv = FakeUv("0.2.0")
    target = installation(tmp_path, f'git = "{REPO}?rev=v0.2.0"', uv)
    target.startup_fingerprint = lambda: "a" * 64  # type: ignore[method-assign]
    target.startup_state_matches = lambda: False  # type: ignore[method-assign]

    class OtherWriter(FakeMutationLifecycle):
        def mutation(self, checkpoint, rollback_identity):
            (target.prefix / "uv-receipt.toml").write_text(
                f'[tool]\nrequirements = [{{ name = "heinzel", git = "{REPO}?rev=v0.2.0" }},'
                f' {{ name = "heinzel-acme", git = "{REPO}-acme?rev=v1.0.0" }},'
                ' { name = "heinzel-new", specifier = ">=1" }]\n'
            )
            _bind_target(target)
            return super().mutation(checkpoint, rollback_identity)

    lifecycle = OtherWriter(events, checkpoint_matched=False)
    with pytest.raises(HeinzelError, match="requirements changed"):
        UpdateService(target, FakeReleases("0.4.0"), lifecycle=lifecycle).update(current="0.2.0")
    assert not uv.commands
    assert "heinzel-new" in (target.prefix / "uv-receipt.toml").read_text()
    assert lifecycle.aborted
    assert not lifecycle.pending


def test_failed_uv_with_changed_identity_stays_pending(tmp_path):
    uv = FakeUv("0.2.0")
    uv.failures = ["network down"]
    target = installation(tmp_path, f'git = "{REPO}?rev=v0.2.0"', uv)
    target.startup_fingerprint = lambda: "a" * 64  # type: ignore[method-assign]
    target.startup_state_matches = lambda: False  # type: ignore[method-assign]
    target.rollback_identity = lambda: ("b" if not uv.commands else "c") * 64  # type: ignore[method-assign]
    lifecycle = FakeMutationLifecycle([], checkpoint_matched=False)
    with pytest.raises(HeinzelError, match="Could not update"):
        UpdateService(target, FakeReleases("0.4.0"), lifecycle=lifecycle).update(current="0.2.0")
    assert lifecycle.pending
    assert not lifecycle.aborted


def test_stale_running_process_cannot_automatically_downgrade_newer_installed_core(tmp_path):
    from heinzel.kernel.install._installed_metadata import inspect_requirements

    uv = FakeUv("0.9.9")
    target = installation(tmp_path, f'git = "{REPO}?rev=v0.9.9"', uv)
    target.startup_fingerprint = lambda: "a" * 64  # type: ignore[method-assign]
    target.installed_core_version = Installation.installed_core_version.__get__(target)  # type: ignore[method-assign]
    target.verify_installed_requirements = lambda requirements, **kwargs: inspect_requirements(  # type: ignore[method-assign]
        target.prefix, requirements, kwargs.get("expected_version")
    )
    info = target.prefix / "lib/python3.14/site-packages/heinzel-0.9.9.dist-info"
    info.mkdir(parents=True)
    (info / "METADATA").write_text("Metadata-Version: 2.1\nName: heinzel\nVersion: 0.9.9\n")
    (info / "direct_url.json").write_text(
        json.dumps({"url": REPO, "vcs_info": {"vcs": "git", "requested_revision": "v0.9.9", "commit_id": "a" * 40}})
    )
    releases = FakeReleases("0.9.8")
    lifecycle = FakeMutationLifecycle([], checkpoint_matched=False)
    with pytest.raises(HeinzelError, match=r"running hz 0\.9\.7.*installation is hz 0\.9\.9.*reload"):
        UpdateService(target, releases, lifecycle=lifecycle).update(current="0.9.7")
    assert not releases.asked
    assert not uv.commands
    assert not lifecycle.pending


def test_same_receipt_new_generation_is_rejected_under_lifecycle_lock(tmp_path):
    uv = FakeUv("0.2.0")
    target = installation(tmp_path, f'git = "{REPO}?rev=v0.2.0"', uv)
    generation = ["a" * 64]
    target.startup_fingerprint = lambda: generation[0]  # type: ignore[method-assign]
    target.startup_state_matches = lambda: False  # type: ignore[method-assign]

    class OtherWriter(FakeMutationLifecycle):
        def mutation(self, checkpoint, rollback_identity):
            generation[0] = "b" * 64  # same receipt and version, different installed bytes
            return super().mutation(checkpoint, rollback_identity)

    lifecycle = OtherWriter([], checkpoint_matched=False)
    with pytest.raises(HeinzelError, match="installation changed since this update was prepared"):
        UpdateService(target, FakeReleases("0.4.0"), lifecycle=lifecycle).update(current="0.2.0")
    assert not uv.commands
    assert lifecycle.aborted
    assert not lifecycle.pending


def test_explicit_source_can_intentionally_move_to_older_release(tmp_path):
    uv = FakeUv("0.9.9")
    target = installation(tmp_path, f'git = "{REPO}?rev=v0.9.9"', uv)
    target.startup_fingerprint = lambda: "a" * 64  # type: ignore[method-assign]
    target.startup_state_matches = lambda: False  # type: ignore[method-assign]
    lifecycle = FakeMutationLifecycle([], checkpoint_matched=False)
    result = UpdateService(target, FakeReleases("0.9.8"), lifecycle=lifecycle).update(
        source=f"git+{REPO}@v0.9.8", current="0.9.7"
    )
    assert result.before == "0.9.7"
    assert result.after == "0.9.8"
    assert "this process is running hz 0.9.7" in result.message
    assert uv.commands


def test_current_installed_release_is_not_moved_back_to_older_latest(tmp_path):
    uv = FakeUv("0.9.9")
    target = installation(tmp_path, f'git = "{REPO}?rev=v0.9.9"', uv)
    target.startup_fingerprint = lambda: "a" * 64  # type: ignore[method-assign]
    lifecycle = FakeMutationLifecycle([], checkpoint_matched=False)
    result = UpdateService(target, FakeReleases("0.9.8"), lifecycle=lifecycle).update(current="0.9.9")
    assert not result.updated
    assert result.before == "0.9.9"
    assert result.after == "0.9.9"
    assert not uv.commands


def test_index_floor_preserves_original_requirement_and_constraints_through_plugin_fallback(tmp_path):
    uv = FakeUv("0.9.9")
    uv.failures = [BLOCKED]
    target = installation(tmp_path, 'specifier = ">=0.1,<2", extras = ["web"]', uv)
    receipt = target.prefix / "uv-receipt.toml"
    receipt.write_text(receipt.read_text() + 'constraints = [{ name = "other", specifier = "<3" }]\n')
    target.startup_fingerprint = lambda: "a" * 64  # type: ignore[method-assign]
    target.startup_state_matches = lambda: False  # type: ignore[method-assign]
    lifecycle = FakeMutationLifecycle([], checkpoint_matched=False)
    UpdateService(target, FakeReleases("1.0.0"), lifecycle=lifecycle).update(current="0.9.9")
    assert len(uv.commands) == 2
    assert all("heinzel[web]<2,>=0.1" in command for command in uv.commands)
    assert uv.constraint_contents == ["other<3\nheinzel>=0.9.9\n"] * 2
    assert not lifecycle.pending


def test_update_validates_both_plugin_alternatives_without_treating_them_as_one_selection(tmp_path, monkeypatch):
    uv = FakeUv("0.9.9")
    target = installation(tmp_path, 'specifier = ">=0.1,<2"', uv)
    target.startup_fingerprint = lambda: "a" * 64  # type: ignore[method-assign]
    target.startup_state_matches = lambda: False  # type: ignore[method-assign]
    lifecycle = FakeMutationLifecycle([], checkpoint_matched=False)
    validate = target.validate_install_constraints
    checked = []

    def capture(requirements, constraints):
        checked.append((requirements, constraints))
        validate(requirements, constraints)

    monkeypatch.setattr(target, "validate_install_constraints", capture)
    UpdateService(target, FakeReleases("1.0.0"), lifecycle=lifecycle).update(current="0.9.9")
    assert len(checked) == 3
    assert all(len(requirements) == 1 and constraints == ("heinzel>=0.9.9",) for requirements, constraints in checked)
    assert checked[0][0][0] == "heinzel<2,>=0.1"
    assert all("heinzel-acme @ git+" in entry[0][0] for entry in checked[1:])
    assert len(uv.commands) == 1
    assert not lifecycle.pending


def test_incompatible_keep_alternative_refuses_before_uv(tmp_path):
    uv = FakeUv("0.9.9")
    target = installation(tmp_path, 'specifier = ">=0.1,<2"', uv)
    receipt = target.prefix / "uv-receipt.toml"
    receipt.write_text(
        receipt.read_text().replace(
            f'{{ name = "heinzel-acme", git = "{REPO}-acme?rev=v1.0.0" }}',
            '{ name = "heinzel-acme", specifier = ">=1.5" }',
        )
        + 'constraints = [{name="heinzel-acme", specifier=">=1.5"}]\n'
    )
    target.startup_fingerprint = lambda: "a" * 64  # type: ignore[method-assign]
    target.startup_state_matches = lambda: False  # type: ignore[method-assign]
    lifecycle = FakeMutationLifecycle([], checkpoint_matched=False)
    with pytest.raises(HeinzelError, match="conflict with existing constraints"):
        UpdateService(target, FakeReleases("1.0.0"), lifecycle=lifecycle).update(current="0.9.9")
    assert not uv.commands
    assert lifecycle.aborted
    assert not lifecycle.pending


@pytest.mark.parametrize("extra", ['{ name = "HEINZEL_ACME", specifier = "==1.0.0" }', '{ name = "heinzel" }'])
def test_duplicate_selected_plugin_or_core_refuses_before_uv_and_aborts_unchanged(tmp_path, extra):
    uv = FakeUv("0.9.9")
    target = installation(tmp_path, 'specifier = ">=0.1,<2"', uv)
    receipt = target.prefix / "uv-receipt.toml"
    receipt.write_text(receipt.read_text().replace("\n]\n", f",\n{extra}\n]\n"))
    original = receipt.read_bytes()
    target.startup_fingerprint = lambda: "a" * 64  # type: ignore[method-assign]
    target.startup_state_matches = lambda: False  # type: ignore[method-assign]
    lifecycle = FakeMutationLifecycle([], checkpoint_matched=False)
    with pytest.raises(HeinzelError, match="same distribution more than once"):
        UpdateService(target, FakeReleases("1.0.0"), lifecycle=lifecycle).update(current="0.9.9")
    assert not uv.commands
    assert receipt.read_bytes() == original
    assert lifecycle.aborted
    assert not lifecycle.pending


def test_floating_git_downgrade_is_refused_before_starting_changed_runtime(tmp_path):
    uv = FakeUv("0.9.9")
    uv.next_version = "0.9.8"
    target = installation(tmp_path, f'git = "{REPO}"', uv)
    target.startup_fingerprint = lambda: "a" * 64  # type: ignore[method-assign]
    target.startup_state_matches = lambda: False  # type: ignore[method-assign]
    lifecycle = FakeMutationLifecycle([], checkpoint_matched=False)
    post_mutation_calls = []

    def runtime(*args):
        if uv.commands:
            post_mutation_calls.append(args)
        return uv.hz(*args)

    target.hz = runtime  # type: ignore[method-assign]
    with pytest.raises(HeinzelError, match="older than the installed core"):
        UpdateService(target, FakeReleases("1.0.0"), lifecycle=lifecycle).update(current="0.9.9")
    assert uv.commands
    assert post_mutation_calls == []
    assert lifecycle.pending
    assert not lifecycle.requested


def test_explicit_older_index_source_has_no_automatic_floor(tmp_path):
    uv = FakeUv("0.9.9")
    uv.next_version = "0.9.8"
    target = installation(tmp_path, 'specifier = ">=0.1"', uv)
    target.startup_fingerprint = lambda: "a" * 64  # type: ignore[method-assign]
    target.startup_state_matches = lambda: False  # type: ignore[method-assign]
    lifecycle = FakeMutationLifecycle([], checkpoint_matched=False)
    result = UpdateService(target, FakeReleases("1.0.0"), lifecycle=lifecycle).update(
        source="heinzel==0.9.8", current="0.9.9"
    )
    assert result.after == "0.9.8"
    assert not uv.constraint_contents
    assert not lifecycle.pending


def test_index_resolver_downgrade_is_rejected_before_any_new_runtime_code(tmp_path):
    uv = FakeUv("0.9.9")
    uv.next_version = "0.9.8"  # adversarial fake ignores the resolver constraint
    target = installation(tmp_path, 'specifier = ">=0.1"', uv)
    target.startup_fingerprint = lambda: "a" * 64  # type: ignore[method-assign]
    target.startup_state_matches = lambda: False  # type: ignore[method-assign]
    lifecycle = FakeMutationLifecycle([], checkpoint_matched=False)
    post_mutation_calls = []

    def runtime(*args):
        if uv.commands:
            post_mutation_calls.append(args)
        return uv.hz(*args)

    target.hz = runtime  # type: ignore[method-assign]
    with pytest.raises(HeinzelError, match="older than the installed core"):
        UpdateService(target, FakeReleases("1.0.0"), lifecycle=lifecycle).update(current="0.9.9")
    assert uv.constraint_contents == ["heinzel>=0.9.9\n"]
    assert not post_mutation_calls
    assert lifecycle.pending
    assert not lifecycle.requested


def test_exact_index_pin_keeps_its_requirement_without_added_floor(tmp_path):
    uv = FakeUv("0.9.9")
    target = installation(tmp_path, 'specifier = "==0.9.9"', uv)
    target.startup_fingerprint = lambda: "a" * 64  # type: ignore[method-assign]
    target.startup_state_matches = lambda: False  # type: ignore[method-assign]
    lifecycle = FakeMutationLifecycle([], checkpoint_matched=False)
    UpdateService(target, FakeReleases("1.0.0"), lifecycle=lifecycle).update(current="0.9.9")
    assert "heinzel==0.9.9" in uv.commands[0]
    assert not uv.constraint_contents


def test_an_update_without_a_plan_keeps_its_floor_and_holds_nothing_exactly(tmp_path):
    uv = FakeUv("0.9.48")
    target = installation(tmp_path, "", uv)
    UpdateService(target, FakeReleases("0.9.48")).update(current="0.9.48")
    assert uv.constraint_contents == ["heinzel>=0.9.48\n"]
    assert "constraints" not in (target.prefix / "uv-receipt.toml").read_text(encoding="utf-8")


class PreferredReleaseUv(FakeUv):
    """A resolver that keeps the current version unless given a minimum it can satisfy."""

    def __init__(self, version: str, *, accept: bool) -> None:
        super().__init__(version)
        self.accept = accept

    def __call__(
        self, command: list[str], environment: dict[str, str] | None = None
    ) -> subprocess.CompletedProcess[str]:
        if "--upgrade-package" in command and self.accept:
            self.next_version = command[command.index("--upgrade-package") + 1].split(">=", 1)[1]
        return super().__call__(command, environment)


def test_unpinned_index_update_prefers_verified_latest_without_replacing_the_requirement(tmp_path):
    uv = PreferredReleaseUv("0.9.48", accept=True)
    target = installation(tmp_path, "", uv)
    service = UpdateService(target, FakeReleases("0.9.49"))
    plan = service.plan(current="0.9.48")
    result = service.update(current="0.9.48", agreed=plan)
    assert (plan.latest, result.latest, result.after, result.updated, result.pinned_to) == (
        "0.9.49",
        "0.9.49",
        "0.9.49",
        True,
        None,
    )
    assert uv.commands == [[*install_command("heinzel", PLUGIN), "--upgrade-package", "heinzel>=0.9.49"]]
    # The agreed plan holds hz exactly at the release it named, instead of a floor (yvl7); the receipt keeps neither.
    assert uv.constraint_contents == ["heinzel==0.9.49\n"]
    assert "constraints" not in (target.prefix / "uv-receipt.toml").read_text(encoding="utf-8")


def test_preferred_release_conflict_does_not_force_plugin_changes(tmp_path):
    uv = PreferredReleaseUv("0.9.48", accept=False)
    uv.failures = [BLOCKED]
    service = UpdateService(installation(tmp_path, "", uv), FakeReleases("0.9.49"))
    result = service.update(current="0.9.48")
    assert uv.commands == [
        [*install_command("heinzel", PLUGIN), "--upgrade-package", "heinzel>=0.9.49"],
        install_command("heinzel", PLUGIN),
    ]
    assert result.latest == "0.9.49"
    assert result.after == "0.9.48"
    assert not result.updated
    assert "up to date" not in result.message
    assert "newest stable release is 0.9.49" in result.message


def test_bare_index_requirement_retains_existing_core_cap(tmp_path):
    uv = PreferredReleaseUv("0.9.48", accept=True)
    target = installation(tmp_path, "", uv)
    receipt = target.prefix / "uv-receipt.toml"
    receipt.write_text(receipt.read_text() + 'constraints = [{ name = "heinzel", specifier = "<0.9.49" }]\n')
    result = UpdateService(target, FakeReleases("0.9.49")).update(current="0.9.48")
    assert uv.commands == [install_command("heinzel", PLUGIN)]
    assert uv.constraint_contents == ["heinzel<0.9.49\nheinzel>=0.9.48\n"]
    assert result.after == "0.9.48"
    assert not result.updated


def test_uv_success_below_preferred_minimum_refuses_before_runtime(tmp_path):
    uv = PreferredReleaseUv("0.9.48", accept=False)
    target = installation(tmp_path, "", uv)
    original_hz = target.hz

    def runtime(*args):
        assert not uv.commands, "the newly installed runtime must not start"
        return original_hz(*args)

    target.hz = runtime  # type: ignore[method-assign]
    service = UpdateService(target, FakeReleases("0.9.49"))
    with pytest.raises(HeinzelError, match=r"below the requested release 0\.9\.49"):
        service.update(current="0.9.48")


def test_unsupported_prior_index_constraint_fails_before_uv_and_clears_unchanged_token(tmp_path):
    uv = FakeUv("0.9.9")
    target = installation(tmp_path, 'specifier = ">=0.1"', uv)
    receipt = target.prefix / "uv-receipt.toml"
    receipt.write_text(receipt.read_text() + 'constraints = [{ name = "other", mystery = "unknown" }]\n')
    target.startup_fingerprint = lambda: "a" * 64  # type: ignore[method-assign]
    target.startup_state_matches = lambda: False  # type: ignore[method-assign]
    lifecycle = FakeMutationLifecycle([], checkpoint_matched=False)
    with pytest.raises(HeinzelError, match="constraints cannot be safely preserved"):
        UpdateService(target, FakeReleases("1.0.0"), lifecycle=lifecycle).update(current="0.9.9")
    assert not uv.commands
    assert lifecycle.aborted
    assert not lifecycle.pending


def test_explicit_source_preserves_existing_user_constraints_without_adding_floor(tmp_path):
    uv = FakeUv("0.9.9")
    uv.next_version = "0.9.8"
    target = installation(tmp_path, 'specifier = ">=0.1"', uv)
    receipt = target.prefix / "uv-receipt.toml"
    receipt.write_text(receipt.read_text() + 'constraints = [{ name = "other", specifier = "<3" }]\n')
    target.startup_fingerprint = lambda: "a" * 64  # type: ignore[method-assign]
    target.startup_state_matches = lambda: False  # type: ignore[method-assign]
    lifecycle = FakeMutationLifecycle([], checkpoint_matched=False)
    result = UpdateService(target, FakeReleases("1.0.0"), lifecycle=lifecycle).update(
        source="heinzel==0.9.8", current="0.9.9"
    )
    assert result.after == "0.9.8"
    assert uv.constraint_contents == ["other<3\n"]


def test_explicit_source_conflicting_with_prior_floor_reports_manual_choice(tmp_path):
    uv = FakeUv("0.9.9")
    uv.failures = [BLOCKED, BLOCKED, BLOCKED]
    target = installation(tmp_path, 'specifier = ">=0.1"', uv)
    receipt = target.prefix / "uv-receipt.toml"
    receipt.write_text(receipt.read_text() + 'constraints = [{ name = "heinzel", specifier = ">=0.9.9" }]\n')
    target.startup_fingerprint = lambda: "a" * 64  # type: ignore[method-assign]
    target.startup_state_matches = lambda: False  # type: ignore[method-assign]
    lifecycle = FakeMutationLifecycle([], checkpoint_matched=False)
    with pytest.raises(HeinzelError, match=r"Inspect existing constraints.*explicit uv command"):
        UpdateService(target, FakeReleases("1.0.0"), lifecycle=lifecycle).update(
            source="heinzel==0.9.8", current="0.9.9"
        )
    assert not uv.commands
    assert not uv.constraint_contents
    assert not lifecycle.pending


def test_initial_version_rejects_generation_change_during_inspection(tmp_path):
    uv = FakeUv("0.9.7")
    target = installation(tmp_path, 'specifier = ">=0.9.0"', uv)
    target.installed_core_version = Installation.installed_core_version.__get__(target)  # type: ignore[method-assign]
    info = target.prefix / "lib/python3.14/site-packages/heinzel-0.9.7.dist-info"
    info.mkdir(parents=True)
    (info / "METADATA").write_text("Metadata-Version: 2.1\nName: heinzel\nVersion: 0.9.7\n")
    (info / "direct_url.json").write_text(json.dumps({"url": "file:///tmp/heinzel.whl", "archive_info": {}}))
    fingerprints = iter(["a" * 64, "b" * 64])
    target.startup_fingerprint = lambda: next(fingerprints)  # type: ignore[method-assign]
    with pytest.raises(HeinzelError, match="changed during version inspection"):
        target.installed_core_version()
    assert not uv.commands


@pytest.mark.parametrize("wrong", ["none", "source", "hash"])
def test_index_update_uses_pre_uv_direct_constraint_before_runtime(tmp_path, wrong):
    from heinzel.kernel.install._installed_metadata import inspect_requirements

    uv = FakeUv("0.9.6")
    uv.next_version = "0.9.7"
    target = installation(tmp_path, 'specifier = ">=0.9"', uv)
    target.startup_fingerprint = lambda: "a" * 64  # type: ignore[method-assign]
    receipt = target.prefix / "uv-receipt.toml"
    wheel = (tmp_path / "heinzel-0.9.7-py3-none-any.whl").as_uri()
    digest = "a" * 64
    receipt.write_text(receipt.read_text() + f'constraints = [{{name="heinzel", url="{wheel}#sha256={digest}"}}]\n')
    site = target.prefix / "lib/python3.14/site-packages"
    for name, version, direct in [
        (
            "heinzel",
            "0.9.7",
            {
                "url": wheel + (".different" if wrong == "source" else ""),
                "archive_info": {"hashes": {"sha256": "b" * 64 if wrong == "hash" else digest}},
            },
        ),
        (
            "heinzel-acme",
            "1.0.0",
            {"url": REPO + "-acme", "vcs_info": {"vcs": "git", "requested_revision": "v1.0.0", "commit_id": "a" * 40}},
        ),
    ]:
        info = site / f"{name}-{version}.dist-info"
        info.mkdir(parents=True)
        (info / "METADATA").write_text(f"Metadata-Version: 2.1\nName: {name}\nVersion: {version}\n")
        (info / "direct_url.json").write_text(json.dumps(direct))
    target.verify_installed_requirements = lambda requirements, **kwargs: inspect_requirements(  # type: ignore[method-assign]
        target.prefix,
        requirements,
        kwargs.get("expected_version"),
        forbidden=kwargs.get("forbidden", ()),
        constraints=kwargs.get("constraints", ()),
    )
    probes = []

    def runtime(*args):
        if uv.commands:
            probes.append(args)
        return uv.hz(*args)

    target.hz = runtime  # type: ignore[method-assign]
    if wrong == "none":
        original_receipt = receipt.read_text()

        def changed_receipt_after_uv(command, environment):
            result = uv(command, environment)
            receipt.write_text(original_receipt.replace(wheel, wheel + ".different"))
            return result

        target._runner = changed_receipt_after_uv
        result = UpdateService(target, FakeReleases("1.0.0")).update(current="0.9.6")
        assert result.after == "0.9.7"
        assert probes
    else:
        with pytest.raises(HeinzelError, match="metadata does not match"):
            UpdateService(target, FakeReleases("1.0.0")).update(current="0.9.6")
        assert probes == []
    assert len(uv.commands) == 1
    assert wheel in uv.constraint_contents[0]


def test_conflicting_direct_source_is_refused_before_uv(tmp_path):
    uv = FakeUv("0.9.6")
    target = installation(tmp_path, 'specifier = ">=0.9"', uv)
    receipt = target.prefix / "uv-receipt.toml"
    wheel = tmp_path / "heinzel-0.9.7-py3-none-any.whl"
    other = tmp_path / "heinzel-0.9.8-py3-none-any.whl"
    other.touch()
    receipt.write_text(receipt.read_text() + f'constraints = [{{name="heinzel", url="{wheel.as_uri()}"}}]\n')
    with pytest.raises(HeinzelError, match="conflict with existing constraints"):
        UpdateService(target, FakeReleases("1.0.0")).update(source=str(other), current="0.9.6")
    assert not uv.commands


DEV_WHEEL = (
    "https://github.com/helmut-hoffer-von-ankershoffen/heinzel/releases/download/"
    "v0.5.0rc1/heinzel-0.5.0rc1-py3-none-any.whl"
)
BUILD_WHEEL = (
    "https://github.com/helmut-hoffer-von-ankershoffen/heinzel/releases/download/"
    "v0.5.0.dev7/heinzel-0.5.0.dev7-py3-none-any.whl"
)


class FakeChannels(FakeReleases):
    """Stable and Dev as separate answers, recording whether Dev was ever asked."""

    def __init__(self, highest="0.4.0", dev="0.5.0rc1"):
        super().__init__(highest)
        self.dev = dev
        self.dev_asked = 0

    def dev_release(self, timeout):
        self.dev_asked += 1
        return WheelRelease(self.dev, DEV_WHEEL, "a" * 64)

    beta_release = dev_release

    def accepted_wheel(self, version, timeout):
        return "a" * 64  # it passed its tests: `dev_offers_what_passed_test.py` has what did not


def _dev_pin():
    return CorePin("url", f"heinzel @ {DEV_WHEEL}", DEV_WHEEL)


def _channels(pin, releases):
    """A service seeing `pin`, whose install step is recorded instead of run."""
    service = object.__new__(UpdateService)
    service._progress = Progress()
    service._installation = SimpleNamespace(
        core_pin=lambda: pin, requirements=lambda: [pin.requirement], plugin_pins=list
    )
    service._releases = releases
    service._clock, service._home = time.monotonic, None
    service._daemon = service._lifecycle = service._web = service._state = None
    service._running = lambda: False
    service._found = lambda: None
    service._automatic_generation = lambda _current: None
    service._with_plugins = lambda result, *_a: result
    service.installs = []

    def record(core, *_args, **kwargs):
        service.installs.append((core, kwargs.get("channel")))
        return UpdateResult(
            before="0", after="0", latest=None, pinned_to=None, updated=False, message="installed", next=[]
        )

    service._install = record
    return service


@pytest.mark.parametrize(
    "pin",
    [CorePin("index", "heinzel"), CorePin("release", f"heinzel @ git+{REPO}@v0.3.0", "v0.3.0", git=REPO)],
)
@pytest.mark.parametrize("channel", ["stable", "release"])
def test_the_default_channel_never_asks_for_or_installs_dev(pin, channel):
    releases = FakeChannels()
    service = _channels(pin, releases)
    service.update(current="0.3.0", channel=channel)
    assert releases.dev_asked == 0
    assert all("dev" not in core for core, _ in service.installs)


def test_stable_to_dev_installs_the_digest_bound_wheel():
    service = _channels(CorePin("index", "heinzel"), FakeChannels())
    assert service.update(current="0.4.0", channel="dev").message == "installed"
    assert service.installs == [(f"heinzel @ {DEV_WHEEL}#sha256={'a' * 64}", "dev")]


def test_dev_never_moves_back_to_an_older_dev():
    service = _channels(_dev_pin(), FakeChannels(dev="0.5.0rc1"))
    result = service.update(current="0.5.0rc2", channel="dev")
    assert service.installs == []
    assert result.updated is False


def test_dev_to_stable_stays_until_stable_catches_up():
    releases = FakeChannels(highest="0.4.0")
    service = _channels(_dev_pin(), releases)
    result = service.update(current="0.5.0rc1", channel="stable")
    assert service.installs == []
    assert result.after == "0.5.0rc1"
    assert "until Stable is newer" in result.message
    assert "Nothing is downgraded" in result.message
    assert releases.asked == [False]


@pytest.mark.parametrize("stable", ["0.5.0", "0.5.1"])
@pytest.mark.parametrize(
    "pin",
    [
        CorePin("url", f"heinzel @ {DEV_WHEEL}", DEV_WHEEL),
        CorePin("url", f"heinzel @ {BUILD_WHEEL}", BUILD_WHEEL),
    ],
)
def test_dev_to_stable_moves_once_stable_is_as_new(stable, pin):
    service = _channels(pin, FakeChannels(highest=stable))
    assert service.update(current="0.5.0rc1", channel="stable").message == "installed"
    assert service.installs == [(f"heinzel>={stable}", "stable")]


def test_someone_elses_wheel_stays_pinned_on_dev():
    other = CorePin("url", "heinzel @ https://example.org/heinzel.whl", "https://example.org/heinzel.whl")
    releases = FakeChannels()
    service = _channels(other, releases)
    service._pinned = lambda *_a: UpdateResult(
        before="0.4.0", after="0.4.0", latest=None, pinned_to=None, updated=False, message="pinned", next=[]
    )
    assert service.update(current="0.4.0", channel="dev").message == "pinned"
    assert releases.dev_asked == 0


@pytest.mark.parametrize(
    ("selected", "target", "current", "says"),
    [
        ("stable", "dev", "0.4.0", "moves hz 0.4.0 to Dev 0.5.0rc1"),
        ("dev", "stable", "0.5.0rc1", "until Stable is newer"),
        ("dev", "stable", "0.4.0", "hz 0.4.0 stays: it is the newest release on stable."),
        ("stable", "stable", "0.4.0", "Nothing changes"),
        ("release", "stable", "0.4.0", "Nothing changes"),
    ],
)
def test_the_statement_says_what_switching_changes_first(selected, target, current, says):
    statement = _channels(CorePin("index", "heinzel"), FakeChannels()).channel_statement(selected, target, current)
    assert says in statement
    if selected not in {target, "release"}:
        assert "Nothing is installed until you run hz system update" in statement
        assert "settings, plugins and data stay" in statement


def test_the_summary_says_where_the_next_update_goes():
    service = _channels(CorePin("index", "heinzel"), FakeChannels())
    assert service.channel_summary("dev", "0.4.0").startswith("You are on Dev. The next update moves hz 0.4.0 to Dev")
    assert service.channel_summary("release", "0.3.0").startswith(
        "You are on stable. The next update moves hz 0.3.0 to"
    )


class _Unreachable(FakeChannels):
    def dev_release(self, timeout):
        msg = "GitHub could not be reached"
        raise OSError(msg)


@pytest.mark.parametrize(
    ("releases", "today"),
    [
        (FakeChannels(dev="0.5.0rc1"), ("0.5.0rc1", True)),
        # No candidate is newer than stable: Dev takes stable's release today.
        (FakeChannels(dev="0.4.0"), ("0.4.0", False)),
        (_Unreachable(), (None, False)),
    ],
)
def test_dev_today_names_the_release_dev_takes_and_whether_it_is_a_candidate(releases, today):
    assert _channels(CorePin("index", "heinzel"), releases).dev_today() == today


@pytest.mark.parametrize(
    ("releases", "nothing"),
    [(FakeChannels(dev="0.4.0"), True), (FakeChannels(dev="0.5.0"), False), (_Unreachable(), False)],
)
def test_beta_without_a_release_of_its_own_says_so(releases, nothing):
    service = _channels(CorePin("index", "heinzel"), releases)
    assert service.nothing_on_beta() is nothing
    if not isinstance(releases, _Unreachable):
        said = "because nothing is on Beta right now" in service.channel_statement("stable", "beta", "0.3.0")
        assert said is nothing


def test_dev_today_is_kept_a_while_per_repository_and_not_knowing_is_not_kept(monkeypatch):
    from heinzel.modules.system.updater import _update_channels

    monkeypatch.setattr(_update_channels, "_today", {})
    clock = [1000.0]
    releases = FakeChannels(dev="0.5.0rc1")
    releases.repository = "owner/name"
    service = _channels(CorePin("index", "heinzel"), releases)
    service._clock = lambda: clock[0]
    assert service.dev_today() == ("0.5.0rc1", True)
    releases.dev = "0.5.0rc2"
    assert service.dev_today() == ("0.5.0rc1", True)  # one GitHub request for many reads
    assert releases.dev_asked == 1
    clock[0] += _update_channels.TODAY_SECONDS
    assert service.dev_today() == ("0.5.0rc2", True)
    unreachable = _Unreachable()
    unreachable.repository = "owner/other"
    failing = _channels(CorePin("index", "heinzel"), unreachable)
    assert failing.dev_today() == (None, False)
    assert "owner/other" not in _update_channels._today


@pytest.mark.parametrize(("version", "candidate"), [("0.9.98rc1", True), ("0.9.97", False), ("not a version", False)])
def test_a_release_candidate_is_told_from_a_final_release(version, candidate):
    assert UpdateService.is_candidate(version) is candidate


@pytest.mark.parametrize("cached", ["0.5.0rc1", "0.5.0.dev7", "0.5.0a1"])
@pytest.mark.parametrize("channel", ["stable", "dev"])
def test_a_cached_pre_release_is_only_news_on_dev(tmp_path, channel, cached):
    cache = ReleaseCache(tmp_path)
    cache.remember(cached)
    assert cache.newer_than("0.4.0", channel) == (cached if channel == "dev" else None)


def test_the_old_release_setting_still_means_stable():
    assert Settings(update_channel="release").update_channel == "stable"
    assert Settings().update_channel == "stable"


@pytest.mark.parametrize(
    "release",
    [
        {"tag_name": "nightly-v0.9.10.dev7", "prerelease": True},
        {"tag_name": "nightly-channel", "prerelease": True},
        {"tag_name": "v0.9.10", "prerelease": True},  # held for acceptance
    ],
)
@pytest.mark.parametrize("prereleases", [False, True])
def test_dev_and_held_releases_are_never_a_stable_version(release, prereleases):
    assert published_version({"draft": False, **release}, prereleases=prereleases) is None


def _release(tag, *, prerelease=False, draft=False, wheel=True, digest=None):
    version = tag.removeprefix("v")
    name = f"heinzel-{version}-py3-none-any.whl"
    url = f"https://github.com/helmut-hoffer-von-ankershoffen/heinzel/releases/download/{tag}/{name}"
    assets = [{"name": name, "browser_download_url": url, "digest": digest or "sha256:" + "b" * 64}] if wheel else []
    return {"tag_name": tag, "draft": draft, "prerelease": prerelease, "assets": assets}


def test_dev_follows_the_newest_release_candidate():
    dev = offered_release(
        [_release("v0.5.0"), _release("v0.5.1rc2", prerelease=True), _release("v0.5.1rc1", prerelease=True)]
    )
    assert dev == WheelRelease(
        "0.5.1rc2",
        "https://github.com/helmut-hoffer-von-ankershoffen/heinzel/releases/download/v0.5.1rc2/heinzel-0.5.1rc2-py3-none-any.whl",
        "b" * 64,
    )


def test_dev_never_falls_behind_a_newer_stable():
    assert offered_release([_release("v0.5.1rc3", prerelease=True), _release("v0.5.1")]).version == "0.5.1"


@pytest.mark.parametrize(
    "skipped",
    [
        _release("v0.6.0", prerelease=True),  # a final version still held for acceptance
        _release("v0.6.0rc1", draft=True),
        _release("nightly-v0.6.0.dev7", prerelease=True),
        _release("nightly-channel", prerelease=True),
    ],
)
def test_dev_skips_drafts_held_and_old_dev_releases(skipped):
    assert offered_release([skipped, _release("v0.5.0")]).version == "0.5.0"


@pytest.mark.parametrize(
    "broken",
    [
        _release("v0.6.0rc1", prerelease=True, wheel=False),
        _release("v0.6.0rc1", prerelease=True, digest="sha256:short"),
        _release("v0.6.0rc1", prerelease=True, digest="b" * 64),
        {
            **_release("v0.6.0rc1", prerelease=True),
            "assets": [
                {
                    "name": "heinzel-0.6.0rc1-py3-none-any.whl",
                    "browser_download_url": "https://example.org/heinzel-0.6.0rc1-py3-none-any.whl",
                    "digest": "sha256:" + "b" * 64,
                }
            ],
        },
    ],
)
def test_dev_refuses_a_release_without_its_own_wheel_and_digest(broken):
    with pytest.raises(ValueError, match="no wheel with a digest"):
        offered_release([broken, _release("v0.5.0")])


@pytest.mark.parametrize(
    ("wheel", "dev"),
    [(DEV_WHEEL, True), (BUILD_WHEEL, True), ("https://example.org/heinzel-0.5.0rc1-py3-none-any.whl", False)],
)
def test_only_a_release_wheel_is_a_dev_pin(wheel, dev):
    assert CorePin("url", f"heinzel @ {wheel}", wheel).is_release_wheel is dev


def test_the_release_check_on_dev_reports_the_newest_candidate(monkeypatch):
    asked = []
    monkeypatch.setattr(_github, "latest_release_url", lambda *_a: asked.append("stable") or "")
    monkeypatch.setattr(_github, "get_json", lambda *_a: [_release("v0.5.0"), _release("v0.5.1rc1", prerelease=True)])
    releases = GitHubReleases("helmut-hoffer-von-ankershoffen/heinzel", "dev")
    monkeypatch.setattr(releases, "marker", lambda *_a: Marker(accepted=True, sha256="b" * 64))
    assert releases.latest(1) == ("0.5.1rc1", None)
    assert asked == []


def test_dev_with_nothing_published_says_so():
    with pytest.raises(ValueError, match="no published release"):
        offered_release([_release("nightly-v0.6.0.dev7", prerelease=True)])


def test_dev_knows_when_its_release_was_published_and_unknown_stays_unknown():
    published = {**_release("v0.5.1rc1", prerelease=True), "published_at": "2026-12-15T10:00:00Z"}
    assert offered_release([published]).published_at == datetime(2026, 12, 15, 10, tzinfo=UTC)
    for at in (None, "yesterday"):
        assert offered_release([{**published, "published_at": at}]).published_at is None


def test_dev_asks_one_release_again_by_its_tag_with_the_same_checks(monkeypatch):
    asked = []
    answer = {**_release("v0.5.1rc1", prerelease=True), "published_at": "2026-12-15T10:00:00Z"}
    monkeypatch.setattr(_github, "get_json", lambda url, *_a: asked.append(url) or answer)
    releases = GitHubReleases("helmut-hoffer-von-ankershoffen/heinzel", "dev")
    assert releases.release_wheel("0.5.1rc1", 1).sha256 == "b" * 64
    assert asked == [f"{_github.GITHUB_API}/repos/helmut-hoffer-von-ankershoffen/heinzel/releases/tags/v0.5.1rc1"]
    with pytest.raises(ValueError, match=r"when asked for 0\.5\.1rc2"):
        releases.release_wheel("0.5.1rc2", 1)
    answer = {**answer, "draft": True}  # withdrawn
    with pytest.raises(ValueError, match="no published release"):
        releases.release_wheel("0.5.1rc1", 1)
    answer = [answer]
    with pytest.raises(TypeError):
        releases.release_wheel("0.5.1rc1", 1)


@pytest.mark.parametrize(
    ("url", "allowed"),
    [
        ("https://github.com/o/r/releases/download/t/a", True),
        ("https://release-assets.githubusercontent.com/x", True),
        ("http://github.com/o/r", False),
        ("https://github.com.example.org/x", False),
        ("https://example.org/x", False),
    ],
)
def test_the_dev_pointer_is_read_only_from_github_over_https(url, allowed):
    assert asset_host(url) is allowed


def test_update_forwards_explicit_and_checkpoint_wheel_hashes_without_changing_receipt_policy(tmp_path, monkeypatch):
    import hashlib

    uv = FakeUv("0.9.6")
    target = installation(tmp_path, 'specifier = ">=0.9"', uv)
    receipt = target.prefix / "uv-receipt.toml"
    core = tmp_path / "heinzel-0.9.6-py3-none-any.whl"
    plugin = tmp_path / "heinzel_acme-1.0.0-py3-none-any.whl"
    core.write_bytes(b"selected core")
    plugin.write_bytes(b"unchanged plugin")
    core_source = f"heinzel @ {core.as_uri()}#sha256={hashlib.sha256(core.read_bytes()).hexdigest()}"
    plugin_source = f"heinzel-acme @ {plugin.as_uri()}#sha256={hashlib.sha256(plugin.read_bytes()).hexdigest()}"
    receipt.write_text(
        receipt.read_text() + f'constraints = [{{name="heinzel", path={str(core)!r}, extras=["openai"]}}, '
        f'{{name="heinzel-acme", path={str(plugin)!r}}}, {{name="ordinary", specifier="<3"}}]\n'
    )
    original = receipt.read_bytes()
    captured_names = []

    def preserved(names):
        captured_names.append(names)
        return (plugin_source,)

    monkeypatch.setattr(target, "preserved_tool_wheel_constraints", preserved)
    service = UpdateService(target, FakeReleases())
    with service._install_constraints(
        core_source,
        "0.9.6",
        [core_source, "heinzel-acme", "heinzel-acme==1.0.0", "ordinary<3"],
        enabled=False,
        scope=None,
    ) as (path, captured, _held):
        expected = (core_source.replace("heinzel @", "heinzel[openai] @"), plugin_source, "ordinary<3")
        assert captured == expected
        assert path.read_text() == "\n".join(expected) + "\n"
    assert captured_names == [["heinzel-acme"]]
    assert receipt.read_bytes() == original
    assert not uv.commands


def test_update_never_obtains_preserved_hash_authority_without_a_valid_checkpoint(tmp_path, monkeypatch):
    from heinzel.kernel.install import _installation

    uv = FakeUv("0.9.6")
    target = installation(tmp_path, 'specifier = ">=0.9"', uv)
    receipt = target.prefix / "uv-receipt.toml"
    wheel = tmp_path / "heinzel_acme-1.0.0-py3-none-any.whl"
    receipt.write_text(receipt.read_text() + f'constraints = [{{name="heinzel-acme", path={str(wheel)!r}}}]\n')
    original = receipt.read_bytes()
    monkeypatch.setattr(
        _installation._installed_metadata,
        "preserved_wheel_constraints",
        lambda *_: pytest.fail("Unverified metadata is not hash authority"),
    )
    service = UpdateService(target, FakeReleases())
    with service._install_constraints("heinzel", "0.9.6", ["heinzel", "heinzel-acme"], enabled=True, scope=None) as (
        path,
        captured,
        _held,
    ):
        assert captured == (f"heinzel-acme @ {wheel.as_uri()}", "heinzel>=0.9.6")
        assert path.read_text() == "\n".join(captured) + "\n"
    assert receipt.read_bytes() == original
    assert not uv.commands


@pytest.mark.parametrize("wrong", ["path", "hash"])
def test_update_hash_forwarding_refuses_a_conflict_before_uv(tmp_path, wrong):
    import hashlib

    uv = FakeUv("0.9.6")
    target = installation(tmp_path, 'specifier = ">=0.9"', uv)
    receipt = target.prefix / "uv-receipt.toml"
    wheel = tmp_path / "heinzel-0.9.6-py3-none-any.whl"
    wheel.write_bytes(b"selected core")
    receipt.write_text(receipt.read_text() + f'constraints = [{{name="heinzel", path={str(wheel)!r}}}]\n')
    original = receipt.read_bytes()
    digest = hashlib.sha256(wheel.read_bytes()).hexdigest()
    selected = tmp_path / "other/heinzel-0.9.6-py3-none-any.whl" if wrong == "path" else wheel
    source = f"heinzel @ {selected.as_uri()}#sha256={digest if wrong == 'path' else 'b' * 64}"
    service = UpdateService(target, FakeReleases())
    with (
        pytest.raises(HeinzelError, match="conflict with existing constraints"),
        service._install_constraints(source, "0.9.6", [source], enabled=False, scope=None),
    ):
        pytest.fail("Conflicting source must not reach UV")
    assert receipt.read_bytes() == original
    assert not uv.commands


# After the update: every installed head runs the installed code -------------------------------------------------------


class HandingOverLifecycle(FakeMutationLifecycle):
    """A daemon whose handover tick reports `version` after `ticks` looks, or never (`version=None`)."""

    def __init__(self, events, *, version, ticks=2):
        super().__init__(events, checkpoint_matched=True)
        self.version, self.ticks, self.looks = version, ticks, 0

    def request(self, plan):
        from heinzel.kernel import DaemonHandoverRequest

        super().request(plan)
        return DaemonHandoverRequest(requested=True, reason="fake manager", request_id="c" * 64)

    def observation(self, request_id):
        from heinzel.kernel import DaemonHandoverObservation

        assert request_id == "c" * 64
        assert not self.pending, "a head is asked only after the mutation completed"
        self.looks += 1
        if self.version is None or self.looks < self.ticks:
            return None
        return DaemonHandoverObservation(request_id, self.version, "d" * 64, (), "now", "old", "new")


class FakeClock:
    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds


def _heads_target(tmp_path, events):
    uv = FakeUv("0.2.0")
    target = installation(tmp_path, f'git = "{REPO}?rev=v0.2.0"', uv)
    target.startup_fingerprint = lambda: "a" * 64  # type: ignore[method-assign]
    target.startup_state_matches = lambda: True  # type: ignore[method-assign]
    target.record_startup_state = lambda *, expected: events.append("checkpoint")  # type: ignore[method-assign]
    target.verify_installed_requirements = lambda requirements, **kwargs: {"heinzel": "0.4.0", **uv.plugins}  # type: ignore[method-assign]
    return target


def _web(events, outcome):
    from heinzel.kernel import HeadRefresh, WebHeadRefresh

    def refresh(version):
        events.append(f"web {version}")
        if isinstance(outcome, Exception):
            raise outcome
        return HeadRefresh(head="web", status=outcome, version=version if outcome == "verified" else "0.2.0")

    return WebHeadRefresh(refresh=refresh)


def test_after_an_update_the_daemon_and_the_web_server_are_verified_on_the_new_version(tmp_path):
    events: list[str] = []
    lifecycle = HandingOverLifecycle(events, version="0.4.0")
    clock = FakeClock()
    service = UpdateService(
        _heads_target(tmp_path, events),
        FakeReleases("0.4.0"),
        lifecycle=lifecycle,
        web=_web(events, "verified"),
        clock=clock,
        sleep=clock.sleep,
        home=tmp_path,
    )
    result = service.update(current="0.2.0")
    assert result.after == "0.4.0"
    assert [(head.head, head.status, head.version) for head in result.heads] == [
        ("daemon", "verified", "0.4.0"),
        ("web", "verified", "0.4.0"),
    ]
    assert events.index("exit") < events.index("web 0.4.0")  # no head restarts while the mutation is pending
    assert "fresh service tick is pending" not in result.message
    assert "Daemon: verified" in result.message
    assert "Web server: verified" in result.message
    assert "Not everything runs the new version" not in result.message


def test_a_head_that_does_not_report_the_new_version_is_never_claimed(tmp_path):
    events: list[str] = []
    clock = FakeClock()
    service = UpdateService(
        _heads_target(tmp_path, events),
        FakeReleases("0.4.0"),
        lifecycle=HandingOverLifecycle(events, version=None),
        web=_web(events, "failed"),
        clock=clock,
        sleep=clock.sleep,
        home=tmp_path,
    )
    result = service.update(current="0.2.0")
    assert result.updated
    assert [(head.head, head.status) for head in result.heads] == [("daemon", "pending"), ("web", "failed")]
    assert clock.now == pytest.approx(90.0)  # bounded: the daemon's first tick may run long jobs first
    assert "hz system daemon status" in result.message
    assert "Not everything runs the new version yet" in result.message


def test_a_daemon_that_restarts_into_another_version_fails_and_a_raising_web_head_is_reported(tmp_path):
    events: list[str] = []
    clock = FakeClock()
    service = UpdateService(
        _heads_target(tmp_path, events),
        FakeReleases("0.4.0"),
        lifecycle=HandingOverLifecycle(events, version="0.2.0"),
        web=_web(events, HeinzelError("socket gone")),
        clock=clock,
        sleep=clock.sleep,
        home=tmp_path,
    )
    result = service.update(current="0.2.0")
    daemon, web_head = result.heads
    assert (daemon.status, daemon.version) == ("failed", "0.2.0")
    assert web_head.status == "failed"
    assert "socket gone" in web_head.detail
    assert "hz ui restart" in result.message


def test_nothing_is_restarted_when_the_update_changed_nothing(tmp_path):
    events: list[str] = []
    uv = FakeUv("0.4.0")
    target = installation(tmp_path, f'git = "{REPO}?rev=v0.4.0"', uv)
    service = UpdateService(target, FakeReleases("0.4.0"), web=_web(events, "verified"), home=tmp_path)
    result = service.update(current="0.4.0")
    assert not result.updated
    assert result.heads == []
    assert events == []


def test_a_daemon_that_was_running_but_not_asked_to_restart_is_pending_not_hidden(tmp_path):
    events: list[str] = []

    class Unchanged(HandingOverLifecycle):
        def request(self, plan):
            from heinzel.kernel import DaemonHandoverRequest

            FakeMutationLifecycle.request(self, plan)
            return DaemonHandoverRequest(
                requested=False, reason="The service state changed; no handover was requested."
            )

    clock = FakeClock()
    service = UpdateService(
        _heads_target(tmp_path, events),
        FakeReleases("0.4.0"),
        lifecycle=Unchanged(events, version="0.4.0"),
        clock=clock,
        sleep=clock.sleep,
        home=tmp_path,
    )
    [daemon] = service.update(current="0.2.0").heads
    assert daemon.status == "pending"
    assert "hz system daemon restart" in daemon.detail


def test_a_daemon_that_was_not_running_is_nothing_to_restart(tmp_path):
    events: list[str] = []
    lifecycle = HandingOverLifecycle(events, version="0.4.0")
    lifecycle.active = False
    lifecycle.request = lambda plan: FakeMutationLifecycle.request(lifecycle, plan)  # type: ignore[method-assign]
    service = UpdateService(_heads_target(tmp_path, events), FakeReleases("0.4.0"), lifecycle=lifecycle, home=tmp_path)
    result = service.update(current="0.2.0")
    assert [(head.head, head.status) for head in result.heads] == [("daemon", "not-installed")]
    assert "Not everything" not in result.message


ADDON = "heinzel-acme-addon @ git+https://github.com/example-org/heinzel-acme-addon@v1.0.0"


def test_a_plugin_that_needs_a_plugin_taken_out_is_taken_out_with_it(tmp_path):
    """uv would install the dropped plugin again as the other's dependency, and the update would refuse its result."""
    uv = FakeUv("0.2.0")
    uv.failures = [BLOCKED, BLOCKED]
    uv.plugins = {"heinzel-acme": "1.0.0", "heinzel-acme-addon": "1.0.0"}
    uv.available = {"heinzel-acme": "1.0.0", "heinzel-acme-addon": "1.0.0"}
    target = installation(tmp_path, f'git = "{REPO}?rev=v0.2.0"', uv)
    lines = [
        f'{{ name = "heinzel", git = "{REPO}?rev=v0.2.0" }}',
        f'{{ name = "heinzel-acme", git = "{REPO}-acme?rev=v1.0.0" }}',
        f'{{ name = "heinzel-acme-addon", git = "{REPO}-acme-addon?rev=v1.0.0" }}',
    ]
    receipt = target.prefix / "uv-receipt.toml"
    entrypoints = receipt.read_text(encoding="utf-8").split("entrypoints = ", 1)[1]
    receipt.write_text(
        "[tool]\nrequirements = [\n" + ",\n".join(lines) + "\n]\nentrypoints = " + entrypoints, encoding="utf-8"
    )
    site = target.prefix / "lib/python3.14/site-packages"
    for name, requires in [("heinzel-acme", "heinzel<0.3"), ("heinzel-acme-addon", "heinzel-acme>=1")]:
        info = site / f"{name}-1.0.0.dist-info"
        info.mkdir(parents=True)
        (info / "METADATA").write_text(
            f"Metadata-Version: 2.1\nName: {name}\nVersion: 1.0.0\nRequires-Dist: {requires}\n"
            "Requires-Dist: pytest; extra == 'test'\n"
        )
    result = UpdateService(target, FakeReleases("0.4.0")).update(current="0.2.0")
    assert uv.commands[-1] == install_command(f"heinzel @ git+{REPO}@v0.4.0")  # neither goes back in
    acme, addon = result.plugins
    assert (acme.distribution, acme.status, acme.disabled) == ("heinzel-acme", "failed", True)
    assert (addon.distribution, addon.status, addon.disabled) == ("heinzel-acme-addon", "failed", True)
    assert "It needs heinzel-acme, which was taken out" in str(addon.reason)
    assert "does not allow the new hz, so" not in str(addon.reason)  # that is the plugin it needs
    assert "Once the plugin it needs is back" in str(addon.reason)
    assert addon.next == [f"hz system plugin add {shlex.quote(ADDON)} --confirm"]


def test_the_plugin_dependency_graph_follows_requirements_through_plugins_and_ignores_extras():
    from types import SimpleNamespace

    from heinzel.modules.system.plugin._sources import dependents, required_by

    def dist(name, *requires):
        return SimpleNamespace(metadata={"Name": name}, requires=list(requires))

    graph = required_by(
        [
            dist("Heinzel_Clock", "heinzel>=1"),
            dist("heinzel-alarm", "heinzel-clock>=1"),
            dist("heinzel-snooze", "heinzel-alarm", "heinzel-extra; extra == 'docs'", "not a requirement !"),
            dist("heinzel-other", "heinzel-here; python_version >= '3'"),
        ]
    )  # type: ignore[list-item]
    assert dependents("heinzel-clock", graph) == {"heinzel-alarm", "heinzel-snooze"}
    assert dependents("heinzel-alarm", graph) == {"heinzel-snooze"}
    assert dependents("heinzel-extra", graph) == set()
    assert dependents("heinzel-other", graph) == set()
    assert dependents("heinzel-here", graph) == {"heinzel-other"}  # a marker that holds here counts


def test_dropping_a_plugin_drops_everything_that_needs_it_through_others_too():
    from heinzel.modules.system.updater._update_install import _drop_dependents

    modes = {"heinzel-clock": "drop", "heinzel-alarm": "keep", "heinzel-snooze": "new", "heinzel-other": "new"}
    reasons = {"heinzel-clock": "blocked."}
    graph = {"heinzel-clock": {"heinzel-alarm"}, "heinzel-alarm": {"heinzel-snooze"}, "heinzel": {"heinzel-other"}}
    _drop_dependents(modes, reasons, graph)  # type: ignore[arg-type]
    assert modes == {"heinzel-clock": "drop", "heinzel-alarm": "drop", "heinzel-snooze": "drop", "heinzel-other": "new"}
    assert reasons["heinzel-snooze"] == "It needs heinzel-clock, which was taken out: blocked."


class RecordingProgress(Progress):
    """A head that shows progress: keeps every `phase` event, in order."""

    def __init__(self) -> None:
        self.events: list[dict[str, object]] = []

    def emitter(self):
        def emit(kind, data):
            if kind == "phase":
                self.events.append(dict(data))

        return emit


def final_steps(progress: RecordingProgress) -> dict[str, tuple[object, object]]:
    """The last state and detail of each step, in the order the plan announced them."""
    steps: dict[str, tuple[object, object]] = {}
    for event in progress.events:
        steps[str(event["id"])] = (event["state"], event.get("detail"))
    return steps


def test_an_update_tells_each_step_and_each_plugin_as_it_ends(tmp_path):
    uv = FakeUv("0.2.0")
    uv.available = {"heinzel-acme": "1.2.0"}
    progress = RecordingProgress()
    service = UpdateService(
        installation(tmp_path, f'git = "{REPO}?rev=v0.2.0"', uv), FakeReleases("0.4.0"), progress=progress
    )
    service.update(current="0.2.0")
    assert [e["state"] for e in progress.events[:2]] == ["pending"] * 2  # the plan comes first: every row pending
    assert [e["id"] for e in progress.events[:2]] == ["check", "plugin:heinzel-acme"]
    assert all(e.get("checklist") is True for e in progress.events)  # a terminal draws them as one checklist
    assert final_steps(progress) == {
        "check": ("done", "0.2.0 → 0.4.0"),
        "plugin:heinzel-acme": ("done", "Updated 1.0.0 → 1.2.0"),
    }
    running = [e["id"] for e in progress.events if e["state"] == "running"]
    assert running == ["check"]


def test_a_held_back_plugin_is_a_warning_step_and_hz_still_updates(tmp_path):
    uv = FakeUv("0.2.0")
    uv.failures = [BLOCKED]
    progress = RecordingProgress()
    service = UpdateService(
        installation(tmp_path, f'git = "{REPO}?rev=v0.2.0"', uv), FakeReleases("0.4.0"), progress=progress
    )
    service.update(current="0.2.0")
    state, detail = final_steps(progress)["plugin:heinzel-acme"]
    assert (state, detail) == ("warn", "Held back at 1.0.0: it does not allow the new hz yet")


def test_an_up_to_date_hz_skips_installing_and_restarting(tmp_path):
    uv = FakeUv("0.4.0")
    progress = RecordingProgress()
    service = UpdateService(
        installation(tmp_path, f'git = "{REPO}?rev=v0.4.0"', uv), FakeReleases("0.4.0"), progress=progress
    )
    service.update(current="0.4.0")
    steps = final_steps(progress)
    assert steps["check"] == ("done", "newest release")
    assert steps["plugin:heinzel-acme"][0] == "skipped"  # unchanged plugins are one row in the result, none live


def test_a_failed_update_marks_the_step_that_failed(tmp_path):
    uv = FakeUv("0.2.0")
    progress = RecordingProgress()
    service = UpdateService(
        installation(tmp_path, f'git = "{REPO}?rev=v0.2.0"', uv), FakeReleases(OSError("offline")), progress=progress
    )
    with pytest.raises(HeinzelError):
        service.update(current="0.2.0")
    steps = final_steps(progress)
    assert steps["check"][0] == "failed"
    assert steps["plugin:heinzel-acme"] == ("pending", None)


def _step_events(caplog):
    return [
        (r.getMessage(), r.step, getattr(r, "outcome", None), getattr(r, "plugin", None), getattr(r, "version", None))
        for r in caplog.records
        if r.name == "heinzel.operation" and r.operation == "system.update"
    ]


def test_each_update_step_logs_a_start_and_an_outcome_with_fields(tmp_path, caplog):
    uv = FakeUv("0.2.0")
    uv.available = {"heinzel-acme": "1.2.0"}
    caplog.set_level("INFO", logger="heinzel.operation")
    UpdateService(installation(tmp_path, f'git = "{REPO}?rev=v0.2.0"', uv), FakeReleases("0.4.0")).update(
        current="0.2.0"
    )
    events = _step_events(caplog)
    for step in ("check", "plugin:heinzel-acme"):
        assert [e[0] for e in events if e[1] == step] == ["operation.step.start", "operation.step.outcome"]
    plugin = next(e for e in events if e[1] == "plugin:heinzel-acme" and e[2])
    assert plugin[2:] == ("done", "heinzel-acme", "1.2.0")
    outcomes = [r for r in caplog.records if r.getMessage() == "operation.step.outcome"]
    assert all(isinstance(r.duration_ms, int) and r.duration_ms >= 0 for r in outcomes)
    assert {(r.event, r.phase) for r in caplog.records if r.name == "heinzel.operation"} == {
        ("operation.step.start", "start"),
        ("operation.step.outcome", "end"),
    }


def test_a_failed_update_step_logs_its_failure_with_the_reason(tmp_path, caplog):
    uv = FakeUv("0.2.0")
    caplog.set_level("INFO", logger="heinzel.operation")
    service = UpdateService(installation(tmp_path, f'git = "{REPO}?rev=v0.2.0"', uv), FakeReleases(OSError("offline")))
    with pytest.raises(HeinzelError):
        service.update(current="0.2.0")
    [failed] = [r for r in caplog.records if getattr(r, "outcome", None) == "failed"]
    assert (failed.step, failed.levelname) == ("check", "WARNING")
    assert "offline" in failed.detail


def _unloaded_daemon(version="0.2.0"):
    """The company notebook's daemon: installed, not loaded, its last heartbeat from older code."""
    return SimpleNamespace(
        installed=True, loaded=False, version=version, installed_version=version, version_mismatch=True
    )


def test_an_update_loads_an_installed_daemon_its_manager_does_not_run_and_verifies_the_version(tmp_path):
    events: list[str] = []
    status = _unloaded_daemon()

    def restart():
        events.append("daemon restart")
        status.loaded, status.version = True, "0.4.0"
        return 0, "Restarted"

    clock = FakeClock()
    service = UpdateService(
        _heads_target(tmp_path, events),
        FakeReleases("0.4.0"),
        lifecycle=FakeMutationLifecycle(events, checkpoint_matched=True, active=False),
        daemon=SimpleNamespace(status=lambda: status),
        daemon_restart=restart,
        clock=clock,
        sleep=clock.sleep,
        home=tmp_path,
    )
    result = service.update(current="0.2.0")
    [head] = [head for head in result.heads if head.head == "daemon"]
    assert (head.status, head.version, head.before, head.restarted) == ("verified", "0.4.0", "0.2.0", True)
    assert events.count("daemon restart") == 1
    assert events.index("exit") < events.index("daemon restart")  # loaded after the installation completed


def test_an_update_names_why_an_unloaded_daemon_could_not_be_loaded(tmp_path):
    events: list[str] = []
    clock = FakeClock()
    service = UpdateService(
        _heads_target(tmp_path, events),
        FakeReleases("0.4.0"),
        lifecycle=FakeMutationLifecycle(events, checkpoint_matched=True, active=False),
        daemon=SimpleNamespace(status=_unloaded_daemon),
        daemon_restart=lambda: (1, "Can't restart:\nlaunchd accepted the daemon's bootstrap but does not list it"),
        clock=clock,
        sleep=clock.sleep,
        home=tmp_path,
    )
    result = service.update(current="0.2.0")
    [head] = [head for head in result.heads if head.head == "daemon"]
    assert head.status == "failed"
    assert "does not list it" in head.detail
    assert not head.restarted


def test_an_update_leaves_a_loaded_daemon_to_its_handover(tmp_path):
    events: list[str] = []
    status = SimpleNamespace(
        installed=True, loaded=True, version="0.2.0", installed_version="0.2.0", version_mismatch=False
    )
    clock = FakeClock()
    service = UpdateService(
        _heads_target(tmp_path, events),
        FakeReleases("0.4.0"),
        lifecycle=HandingOverLifecycle(events, version="0.4.0"),
        daemon=SimpleNamespace(status=lambda: status),
        daemon_restart=lambda: pytest.fail("a loaded daemon is handed over, never reloaded"),
        clock=clock,
        sleep=clock.sleep,
        home=tmp_path,
    )
    [head] = [head for head in service.update(current="0.2.0").heads if head.head == "daemon"]
    assert head.status == "verified"


def test_an_update_first_finishes_an_interrupted_web_launcher_change(tmp_path):
    from heinzel.kernel import WebHeadRefresh

    events: list[str] = []
    web = _web(events, "verified")
    clock = FakeClock()
    service = UpdateService(
        _heads_target(tmp_path, events),
        FakeReleases("0.4.0"),
        lifecycle=HandingOverLifecycle(events, version="0.4.0"),
        web=WebHeadRefresh(refresh=web.refresh, recover=lambda: events.append("web launcher recovered")),
        clock=clock,
        sleep=clock.sleep,
        home=tmp_path,
    )
    assert service.update(current="0.2.0").updated
    assert events[0] == "web launcher recovered"  # before the installation changes anything


def test_an_update_refuses_with_the_launcher_command_when_the_change_cannot_finish(tmp_path):
    from heinzel.kernel import WebHeadRefresh

    events: list[str] = []

    def recover():
        msg = "The web launcher transition is incomplete (fixture); Retry `hz ui install --port 8737`."
        raise HeinzelError(msg)

    clock = FakeClock()
    service = UpdateService(
        _heads_target(tmp_path, events),
        FakeReleases("0.4.0"),
        lifecycle=HandingOverLifecycle(events, version="0.4.0"),
        web=WebHeadRefresh(refresh=_web(events, "verified").refresh, recover=recover),
        clock=clock,
        sleep=clock.sleep,
        home=tmp_path,
    )
    with pytest.raises(HeinzelError, match=r"hz ui install --port 8737"):
        service.update(current="0.2.0")
    assert events == []  # nothing was installed or restarted


def test_stable_to_dev_reads_the_release_wheel_before_uv_runs_and_a_wrong_one_installs_nothing(tmp_path):
    uv = FakeUv("0.4.0")
    uv.next_version = "0.5.0rc1"
    service = UpdateService(installation(tmp_path, "", uv), FakeChannels())
    read: list[tuple[str, str, int]] = []
    service._read_release_wheel = lambda version, digest: read.append((version, digest, len(uv.commands)))
    assert service.update(current="0.4.0", channel="dev").after == "0.5.0rc1"
    assert read == [("0.5.0rc1", "a" * 64, 0)]  # uv checks no digest of a wheel URL: hz reads it first
    assert uv.commands[0][uv.commands[0].index(PYTHON) + 1] == f"heinzel @ {DEV_WHEEL}#sha256={'a' * 64}"

    def wrong(version: str, digest: str) -> None:
        msg = f"The release wheel of hz {version} is not the file its digest names; nothing was installed."
        raise HeinzelError(msg)

    uv.commands.clear()
    uv.version, uv.next_version = "0.4.0", "0.5.0rc1"
    service._read_release_wheel = wrong
    with pytest.raises(HeinzelError, match="not the file its digest names"):
        service.update(current="0.4.0", channel="dev")
    assert uv.commands == []


@pytest.mark.parametrize(
    ("channel", "installed", "newest", "installs"),
    [
        ("beta", "0.9.99", "0.9.100", "Beta 0.9.100"),
        ("beta", "0.9.98", "0.9.99", "Beta 0.9.99"),  # Stable is newer than every candidate
        ("beta", "0.9.100.dev31", "0.9.100", "Beta 0.9.100"),  # Dev to Beta, once Beta is newer
        ("dev", "0.9.100", "0.9.101.dev3", "Dev 0.9.101-dev.3"),
        ("dev", "0.9.99rc27", "0.9.99rc28", "Dev 0.9.99rc28"),
        ("beta", "0.9.101.dev3", "0.9.100", "You stay on hz 0.9.101-dev.3 until Beta is newer; it has 0.9.100 now."),
        ("dev", "0.9.101.dev3", "0.9.101.dev2", "hz 0.9.101-dev.3 stays: it is newer than the newest release on Dev"),
        ("beta", "0.9.100", "0.9.100", "hz 0.9.100 stays: it is the newest release on Beta."),
    ],
)
def test_beta_and_dev_install_only_a_newer_release_and_say_why_they_wait(channel, installed, newest, installs):
    service = _channels(_dev_pin(), FakeChannels(dev=newest))
    result = service.update(current=installed, channel=channel)
    if installs.startswith(("hz ", "You stay")):
        assert service.installs == []
        assert installs in result.message
        assert service.waits(channel, installed) is (newest != installed)
    else:
        assert service.installs == [(f"heinzel @ {DEV_WHEEL}#sha256={'a' * 64}", channel)]
        assert installs in service.channel_summary(channel, installed)


def test_leaving_dev_for_stable_waits_and_says_so():
    service = _channels(_dev_pin(), FakeChannels(highest="0.9.99"))
    result = service.update(current="0.9.100.dev31", channel="stable")
    assert service.installs == []
    assert "You stay on hz 0.9.100-dev.31 until Stable is newer; it has 0.9.99 now." in result.message
    assert "Nothing is downgraded" in result.message


@pytest.mark.parametrize(
    ("source", "noted"),
    [
        (f"heinzel @ {DEV_WHEEL}#sha256={'a' * 64}", True),
        (DEV_WHEEL, True),
        (f"heinzel@{DEV_WHEEL}#sha256={'a' * 64}", True),
        (f"heinzel[all]@ {DEV_WHEEL}", True),
        ("https://example.invalid/hz.whl", False),
    ],
)
def test_a_release_wheel_named_with_source_is_noted_before_it_installs(tmp_path, source, noted):
    service = _channels(CorePin("index", "heinzel"), FakeChannels())
    service._state = FileInstallationState(tmp_path)
    service.update(source, current="0.4.0")
    pin = CorePin("url", source, DEV_WHEEL)
    assert (tmp_path / _chosen_wheel.NOTE).exists() is noted
    assert not _chosen_wheel.follows(tmp_path, pin, "stable")
    assert _chosen_wheel.follows(tmp_path, pin, "dev") is not noted


@pytest.mark.parametrize("ending", [HeinzelError, KeyboardInterrupt])
def test_a_second_choice_that_fails_leaves_the_first_one_a_pin(tmp_path, monkeypatch, ending):
    """The note then named only the wheel that never was installed, and hz moved on from the one a person had chosen."""
    first, second = DEV_WHEEL, DEV_WHEEL.replace("0.5.0", "0.6.0")
    assert first != second
    service = _channels(CorePin("index", "heinzel"), FakeChannels())
    service._state = FileInstallationState(tmp_path)
    service.update(first, current="0.4.0")

    def fails(*_args, **_kwargs):
        raise ending

    monkeypatch.setattr(service, "_install", fails)
    with pytest.raises(ending):
        service._update(second, "0.5.0", "dev")  # after the look for an interrupted update, which needs a real tool
    for channel in ("stable", "beta", "dev"):
        assert not _chosen_wheel.follows(tmp_path, CorePin("url", first, first), channel)
    _chosen_wheel.note_own(tmp_path, first)  # hz itself takes it later: no choice any more
    assert _chosen_wheel.follows(tmp_path, CorePin("url", first, first), "dev")


def test_a_choice_that_cannot_be_noted_installs_nothing(tmp_path):
    (tmp_path / "real").mkdir()
    (tmp_path / "link").symlink_to(tmp_path / "real")
    service = _channels(CorePin("index", "heinzel"), FakeChannels())
    service._state = FileInstallationState(tmp_path / "link")
    with pytest.raises((HeinzelError, OSError)):
        service.update(DEV_WHEEL, current="0.4.0")
    assert service.installs == []


def test_a_wheel_hz_takes_on_beta_is_noted_as_its_own(tmp_path):
    service = _channels(CorePin("index", "heinzel"), FakeChannels(dev="0.5.0"))
    service._state = FileInstallationState(tmp_path)
    service.update(current="0.4.0", channel="beta")
    assert _chosen_wheel.follows(tmp_path, _dev_pin(), "stable")


class Rows(Progress):
    def __init__(self):
        self.rows = []

    def emitter(self):
        return lambda _kind, data: self.rows.append((data["id"], data["state"], data.get("detail", "")))


NEXT_WHEEL = DEV_WHEEL.replace("0.5.0", "0.6.0")


class NextOnDev(FakeChannels):
    """Dev has a newer release than the installed one."""

    def dev_release(self, timeout):
        return WheelRelease("0.6.0", NEXT_WHEEL, "a" * 64)


GOOD_NOTE = json.dumps({"chosen": DEV_WHEEL, "own": [], "before": []}).encode()
DAMAGED_NOTES = {
    "text": b"damaged",
    "half": GOOD_NOTE[:40],
    "one byte in the address": GOOD_NOTE.replace(b"heinzel-0", b"heinzel-\xff"),
    "random bytes": bytes(range(256)),
    "zeros": bytes(300),
    "too large": b"[" * 20_000,
}


@pytest.fixture
def chosen(tmp_path):
    """An hz whose release a person chose, with a newer one on Dev; its update starts as `hz system update` does."""
    service = _channels(_dev_pin(), NextOnDev())
    service._state = FileInstallationState(tmp_path)
    service._progress = Rows()
    service.prepare = lambda *_: None  # looks for an interrupted update, which needs a real tool
    _chosen_wheel.note_chosen(tmp_path, DEV_WHEEL)
    assert json.loads((tmp_path / _chosen_wheel.NOTE).read_bytes()) == json.loads(GOOD_NOTE)
    return service


def said(service):
    return [detail for id_, _, detail in service._progress.rows if id_.startswith("again:")]


def reads(monkeypatch, note, *fail):
    """Fail the n-th reads of the note, as without free file handles; how many there were."""
    real, count = Path.read_bytes, []

    def read(self):
        if self == note:
            count.append(self)
            if len(count) in fail:
                raise OSError(errno.EMFILE, "Too many open files")
        return real(self)

    monkeypatch.setattr(Path, "read_bytes", read)
    return count


@pytest.mark.parametrize("damage", DAMAGED_NOTES.values(), ids=DAMAGED_NOTES)
@pytest.mark.parametrize(("channel", "current"), [("dev", "0.5.0"), ("dev", "0.6.0"), ("stable", "0.5.0")])
def test_an_update_by_hand_ends_every_damage_of_the_note(chosen, tmp_path, damage, channel, current):
    """One byte that is no text ended every form of the update with a UnicodeDecodeError, and it was the way out."""
    note = tmp_path / _chosen_wheel.NOTE
    note.write_bytes(damage)
    assert not _chosen_wheel.follows(tmp_path, _dev_pin(), channel)
    chosen.update(current=current, channel=channel)
    follows = "Dev" if channel == "dev" else "Stable"
    [row] = said(chosen)
    assert row.startswith(f"Your earlier choice can't be read; hz {current} may be one. This update follows {follows}")
    assert _chosen_wheel.follows(tmp_path, _dev_pin(), channel)
    assert [copy.read_bytes() for copy in note.parent.glob(f"{note.name}.damaged-*")] == [damage]
    chosen._progress.rows.clear()
    chosen.update(current=current, channel=channel)
    assert said(chosen) == []


@pytest.mark.parametrize("damage", DAMAGED_NOTES.values(), ids=DAMAGED_NOTES)
def test_naming_the_release_again_keeps_it_after_every_damage(chosen, tmp_path, damage):
    (tmp_path / _chosen_wheel.NOTE).write_bytes(damage)
    chosen.update(DEV_WHEEL, current="0.5.0")
    assert _chosen_wheel.unsure(tmp_path, _dev_pin()) is None
    assert not _chosen_wheel.follows(tmp_path, _dev_pin(), "dev")


def test_an_update_by_hand_says_which_choice_it_replaces_before_it_does(chosen, tmp_path, monkeypatch):
    before, record = [], chosen._install

    def install(*args, **kwargs):
        before.extend(said(chosen))
        return record(*args, **kwargs)

    monkeypatch.setattr(chosen, "_install", install)
    chosen.update(current="0.5.0", channel="dev")
    [row] = before
    assert row.startswith("You chose hz 0.5.0 yourself. This update replaces it if Dev has a newer one")
    assert _chosen_wheel.follows(tmp_path, CorePin("url", f"heinzel @ {NEXT_WHEEL}", NEXT_WHEEL), "stable")


@pytest.mark.parametrize("fail", [(2,), (2, 3), (3,), (2, 3, 4, 5)])
def test_a_note_that_cannot_be_read_for_a_moment_costs_no_choice(chosen, tmp_path, monkeypatch, fail):
    """With nothing newer the good note was set aside then, and hz replaced the chosen release by itself later."""
    note = tmp_path / _chosen_wheel.NOTE
    reads(monkeypatch, note, *fail)
    chosen.update(current="0.6.0", channel="dev")
    assert chosen.installs == []
    monkeypatch.undo()
    assert json.loads(note.read_bytes()) == json.loads(GOOD_NOTE)
    for channel in ("stable", "beta", "dev"):
        assert not _chosen_wheel.follows(tmp_path, _dev_pin(), channel)


def test_an_update_by_hand_is_refused_while_the_note_cannot_be_read(chosen, tmp_path, monkeypatch):
    note = tmp_path / _chosen_wheel.NOTE
    reads(monkeypatch, note, 1)
    with pytest.raises(HeinzelError, match=r"\(no free file handles\); nothing was changed\. Try again"):
        chosen.update(current="0.5.0", channel="dev")
    assert (chosen.installs, said(chosen)) == ([], [])
    assert not _chosen_wheel.follows(tmp_path, _dev_pin(), "dev")


def test_only_an_update_by_hand_takes_todays_signed_list_as_a_new_start(tmp_path, monkeypatch):
    """Whatever the channel, and also when the plan already asked: the note is what a person starts again."""
    asked = []

    class List:
        problem = "damaged"

        def __init__(self, repository, cache):
            assert (repository, cache) == ("owner/name", tmp_path)

        def read(self, _timeout):
            asked.append(_channel_file._BY_HAND.get())
            List.problem = None

    monkeypatch.setattr(_channel_file, "ChannelFile", List)
    releases = FakeChannels()
    releases.repository, releases.cache_dir = "owner/name", tmp_path
    service = _channels(CorePin("index", "heinzel"), releases)
    service._progress = Rows()
    service.update(current="0.4.0", channel="stable")
    service.update(current="0.4.0", channel="stable")
    assert asked == ["start"]
    assert [id_ for id_, *_ in service._progress.rows if id_.startswith("again:")] == ["again:signed-list"]


def test_an_update_by_hand_that_fails_leaves_the_choice(chosen, tmp_path, monkeypatch):
    (tmp_path / _chosen_wheel.NOTE).write_text("damaged")

    def fails(*_args, **_kwargs):
        msg = "no"
        raise HeinzelError(msg)

    monkeypatch.setattr(chosen, "_install", fails)
    with pytest.raises(HeinzelError):
        chosen.update(current="0.5.0", channel="dev")
    assert _chosen_wheel.unsure(tmp_path, _dev_pin())


@pytest.mark.parametrize("channel", ["beta", "dev"])
def test_a_refused_channel_file_keeps_the_version_and_every_place_says_why(channel):
    from heinzel.services.install._channels import ChannelFileError

    class Refused(FakeChannels):
        def dev_release(self, timeout):
            reason = "it expired 2026-12-29 12:00 UTC"
            raise ChannelFileError(reason)

        beta_release = dev_release

    service = _channels(_dev_pin(), Refused())
    with pytest.raises(HeinzelError, match=r"it expired 2026-12-29 12:00 UTC.*hz 0\.9\.100 stays as it is"):
        service.update(current="0.9.100", channel=channel)
    assert service.installs == []
    assert "it expired 2026-12-29 12:00 UTC" in service.channel_summary(channel, "0.9.100")
    assert service._asked_latest("0.9.100", channel) is None
    line = core_line("0.9.100", None, channel, service._lookup_failure)
    assert line.startswith("hz 0.9.100 stays: the signed list of new releases can't be used: it expired 2026-12-29")
