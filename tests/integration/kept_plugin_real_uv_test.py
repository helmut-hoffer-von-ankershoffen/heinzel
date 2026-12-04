"""An update around a plugin whose repository can no longer be read, against real uv.

`heinzel-example` was installed from a git repository that was readable only then: the repository is gone afterwards and
uv's cache is emptied, so nothing but the installed files can keep it. A local `file://` repository stands in for
GitHub and the probe says what GitHub would; the stand-in `hz` and the other plugin are local wheels. Nothing reaches
an index or the real tool folders.
"""

import json
import os
import shutil
import signal
import subprocess
import sys
import tomllib
import warnings
from datetime import UTC, datetime, timedelta
from importlib.metadata import distributions
from pathlib import Path
from types import SimpleNamespace

import pytest
from packaging.requirements import Requirement
from packaging.utils import canonicalize_name

from heinzel import HeinzelError, Progress, Settings
from heinzel.kernel import Installation, Kernel, ReleaseSource
from heinzel.kernel._install_source import installed_from
from heinzel.kernel.install._installation import _run
from heinzel.modules.system._render import render_kept
from heinzel.modules.system.daemon import DaemonService, DaemonSettings
from heinzel.modules.system.daemon._mutation_scope import MutationScope
from heinzel.modules.system.plugin._probe import classify
from heinzel.modules.system.plugin._service import PluginService, _PackageMutation
from heinzel.modules.system.updater._adapter_state import FileInstallationState
from heinzel.modules.system.updater._announced import Announcement, ToolSnapshot, environment_versions
from heinzel.modules.system.updater._unreadable import tidy
from heinzel.modules.system.updater._update import UpdateService
from heinzel.testing import scaled
from tests._git import git
from tests.fixtures.daemon_manager import RecordedManager
from tests.integration.auto_update_real_uv_test import needs_uv, original_python, release, wheel  # noqa: F401

pytestmark = [pytest.mark.integration, pytest.mark.real_system, pytest.mark.timeout(90)]

REASON = classify("fatal: could not read Username for 'https://github.com': terminal prompts disabled")


def repository(folder, requires="heinzel>=1", name="heinzel-example"):
    """A git repository holding the plugin `name` 1.0.0, and its commit."""
    module = name.replace("-", "_")
    package = folder / module
    package.mkdir(parents=True)
    (package / "__init__.py").write_text('VERSION = "1.0.0"\n')
    (folder / "pyproject.toml").write_text(
        f'[project]\nname = "{name}"\nversion = "1.0.0"\n'
        f'dependencies = ["{requires}"]\n'
        '[build-system]\nrequires = []\nbuild-backend = "backend"\nbackend-path = ["."]\n'
    )
    shutil.copy(folder.parent / "backend.py", folder / "backend.py")
    git(folder, "init", "--quiet", "--initial-branch=main")
    git(folder, "add", "-A")
    git(folder, "commit", "--quiet", "-m", f"feat: {name}")
    return git(folder, "rev-parse", "HEAD").stdout.strip()


BACKEND = """
import base64, hashlib, tomllib, zipfile, pathlib
def build_wheel(wheel_directory, config_settings=None, metadata_directory=None):
    project = tomllib.loads(pathlib.Path("pyproject.toml").read_text())["project"]
    name, version = project["name"].replace("-", "_"), project["version"]
    info = f"{name}-{version}.dist-info"
    requires = "".join(f"Requires-Dist: {item}\\n" for item in project["dependencies"])
    files = {
        f"{name}/__init__.py": pathlib.Path(name, "__init__.py").read_text(),
        f"{info}/METADATA": f"Metadata-Version: 2.1\\nName: {project['name']}\\nVersion: {version}\\n{requires}",
        f"{info}/WHEEL": "Wheel-Version: 1.0\\nRoot-Is-Purelib: true\\nTag: py3-none-any\\n",
    }
    record = [
        f"{path},sha256={base64.urlsafe_b64encode(hashlib.sha256(text.encode()).digest()).rstrip(b'=').decode()},"
        f"{len(text.encode())}"
        for path, text in files.items()
    ]
    files[f"{info}/RECORD"] = "\\n".join([*record, f"{info}/RECORD,,"]) + "\\n"
    filename = f"{name}-{version}-py3-none-any.whl"
    with zipfile.ZipFile(pathlib.Path(wheel_directory, filename), "w") as archive:
        for path, text in files.items():
            archive.writestr(path, text)
    return filename
"""


class Newest(ReleaseSource):
    version = "2.0.0"

    def latest_version(self, timeout):
        return self.version

    def highest_version(self, timeout, *, prereleases=False):
        return self.version


def sources(receipt):
    """Each requirement of a receipt: what it names, whatever else an update records beside them."""
    return tomllib.loads(receipt.read_text())["tool"]["requirements"]


def named(receipt, name="heinzel-example"):
    """What the receipt installs `name` from."""
    return next(entry for entry in sources(receipt) if entry["name"] == name)


def others(entries):
    return [entry for entry in entries if entry["name"] != "heinzel-example"]


class Case:
    def __init__(  # noqa: PLR0913 - what the case is made of
        self, tmp_path, monkeypatch, python, *, ref, requires, second=False
    ):
        self.tmp = tmp_path
        self.wheels = tmp_path / "wheels"
        self.wheels.mkdir()
        release(self.wheels, "1.0.0")
        (tmp_path / "backend.py").write_text(BACKEND)
        self.source = tmp_path / "example"
        self.commit = repository(self.source, requires)
        for variable, folder in [("UV_TOOL_DIR", "tools"), ("UV_TOOL_BIN_DIR", "bin"), ("UV_CACHE_DIR", "cache")]:
            monkeypatch.setenv(variable, str(tmp_path / folder))
        monkeypatch.setenv("UV_NO_CONFIG", "1")
        monkeypatch.delenv("UV_EXCLUDE_NEWER", raising=False)
        offline = ["--no-index", "--find-links", str(self.wheels)]

        def runner(command, environment=None):
            result = _run([*command, *offline] if command[1:3] == ["tool", "install"] else command, environment)
            receipt = tmp_path / "tools" / "heinzel" / "uv-receipt.toml"
            if receipt.is_file():
                text = receipt.read_text()
                for line in ("no-index = true\n", f'find-links = ["{self.wheels.as_uri()}"]\n'):
                    text = text.replace(line, "")
                receipt.write_text(text)
            return result

        spec = f"heinzel-example @ git+{self.source.as_uri()}@{self.commit if ref == 'commit' else 'main'}"
        command = ["uv", "tool", "install", "--python", python, "heinzel", "--with", "heinzel-clock", "--with", spec]
        if second:
            repository(tmp_path / "other", name="heinzel-other")
            command += ["--with", f"heinzel-other @ git+{(tmp_path / 'other').as_uri()}@main"]
        first = runner(command)
        assert first.returncode == 0, first.stderr
        self.receipt = tmp_path / "tools" / "heinzel" / "uv-receipt.toml"
        self.receipt.write_text(self.receipt.read_text().replace("\n[tool.options]\n", "\n").rstrip("\n") + "\n")
        self.prefix = (tmp_path / "tools" / "heinzel").resolve()
        self.installation = Installation(Progress(), prefix=self.prefix, uv=shutil.which("uv"), runner=runner)
        self.installation.record_startup_state(expected=self.installation.startup_fingerprint())
        release(self.wheels, "2.0.0")
        # The repository goes private and uv's cache is gone: only the installed files are left.
        self.source.rename(tmp_path / "gone")
        if second:
            (tmp_path / "other").rename(tmp_path / "gone-other")
        shutil.rmtree(tmp_path / "cache")
        self.asked: list[str] = []
        self.refusal: str | None = REASON
        self.entry = named(self.receipt)
        self.identity = self.installed()

    def installed(self):
        """The plugin's version, its code and where a person is told it came from."""
        site = next(self.prefix.glob("lib/python*/site-packages"))
        [example] = [d for d in distributions(path=[str(site)]) if d.name == "heinzel-example"]
        return example.version, (site / "heinzel_example" / "__init__.py").read_text(), installed_from(example)

    def held(self):
        """Whether the receipt installs the plugin from a wheel of its own files."""
        entry = named(self.receipt)
        return "kept-wheels" in entry.get("path", "")

    def back(self):
        """The repository can be read again."""
        (self.tmp / "gone").rename(self.source)
        self.refusal = None

    def installs_cleanly(self):
        """Every installed file is owned by one distribution that lists it: nothing orphaned or left behind."""
        site = next(self.prefix.glob("lib/python*/site-packages"))
        found = list(distributions(path=[str(site)]))
        names = [d.name for d in found]
        assert len(names) == len(set(names)), names
        assert sorted(d.name for d in site.glob("*.dist-info")) == sorted(Path(str(d._path)).name for d in found)
        for distribution in found:
            assert distribution.files, f"{distribution.name} has no RECORD"
            missing = [str(f) for f in distribution.files if f.suffix != ".pyc" and not f.locate().exists()]
            assert not missing, (distribution.name, missing)

    def service(self, releases=None, **options):
        def probe(url):
            self.asked.append(url)
            return self.refusal

        return UpdateService(
            self.installation,
            releases,  # type: ignore[arg-type] - None: no release source is asked
            home=self.tmp / "home",
            state=FileInstallationState(self.tmp / "state"),
            probe=probe,
            **options,
        )

    def announced(self):
        later = datetime.now(UTC) + timedelta(days=1)
        return Announcement("2.0.0", {"heinzel-clock": "2.0.0"}, exclude_newer=later, exclude_newer_core=later)

    def automatic(self, service):
        return service.apply_announced(
            self.announced(), current="1.0.0", folder=self.tmp / "state" / "auto", trial=lambda _version: True
        )

    def versions(self):
        found = environment_versions(self.prefix)
        return found["heinzel"], found["heinzel-clock"], found["heinzel-example"]


@pytest.fixture
def case(tmp_path, monkeypatch, original_python, request):  # noqa: F811
    options = {"ref": "commit", "requires": "heinzel>=1", **getattr(request, "param", {})}
    return Case(tmp_path, monkeypatch, original_python, **options)


def test_without_a_choice_the_automatic_update_names_the_plugin_and_changes_nothing(case):
    before = case.receipt.read_bytes()
    result = case.automatic(case.service())
    assert (result.updated, result.refused, result.restored) == (False, False, False)
    assert "heinzel-example" in result.message
    assert REASON in result.message
    assert "hz system keep heinzel-example" in result.message
    assert case.receipt.read_bytes() == before
    assert case.versions() == ("1.0.0", "1.0.0", "1.0.0")


BOTH_REFS = pytest.mark.parametrize(
    "case", [{"ref": "commit"}, {"ref": "main"}], indirect=True, ids=["commit", "branch"]
)


@BOTH_REFS
def test_a_kept_plugin_lets_automatic_updates_move_the_rest_without_its_repository(case):
    kept = case.service().keep("heinzel-example")  # at once: from its own files
    assert [(p.distribution, p.version) for p in kept.kept] == [("heinzel-example", "1.0.0")]
    assert case.held()
    assert case.asked == []
    result = case.automatic(case.service())  # a later process: the choice is remembered
    assert result.updated, result.message
    assert case.versions() == ("2.0.0", "2.0.0", "1.0.0")
    assert case.asked == []  # never asked
    assert case.installed() == case.identity
    case.installs_cleanly()
    with pytest.raises(HeinzelError, match="stays as installed"):  # still unreadable: it stays kept
        case.service().keep("heinzel-example", undo=True)
    assert case.held()
    case.back()
    assert case.service().keep("heinzel-example", undo=True).kept == []
    assert named(case.receipt) == case.entry  # the original requirement, as uv had it
    assert case.versions() == ("2.0.0", "2.0.0", "1.0.0")
    assert case.installed() == case.identity
    case.installs_cleanly()
    assert list((case.tmp / "state" / "kept-wheels").rglob("*.whl")) == []


def updated_by_hand(case, monkeypatch, *, skip=(), source=None, service=None):
    """`hz system update` as a person runs it; the installed `hz` is a stand-in, so its answers come from metadata."""

    def hz(*args):
        found = environment_versions(case.prefix)
        if args == ("--version",):
            return f"hz {found['heinzel']}"
        return json.dumps([{"distribution": n, "version": v} for n, v in found.items() if n.startswith("heinzel-")])

    monkeypatch.setattr(case.installation, "hz", hz)
    service = service or case.service(Newest())
    return service.update(source, current=case.versions()[0], daemon=False, skip=skip)


def test_an_update_by_hand_stops_and_says_how_to_skip(case, monkeypatch):
    before = case.receipt.read_bytes()
    with pytest.raises(HeinzelError, match="--skip heinzel-example") as caught:
        updated_by_hand(case, monkeypatch)
    assert REASON in str(caught.value)
    assert case.receipt.read_bytes() == before
    assert case.versions() == ("1.0.0", "1.0.0", "1.0.0")


@BOTH_REFS
def test_skip_updates_the_rest_once_and_keeps_the_installed_plugin(case, monkeypatch):
    result = updated_by_hand(case, monkeypatch, skip=["heinzel-example"])
    assert case.versions() == ("2.0.0", "2.0.0", "1.0.0")
    states = {p.distribution: p.status for p in result.plugins}
    assert states == {"heinzel-clock": "upgraded", "heinzel-example": "skipped"}
    assert case.installed() == case.identity
    case.installs_cleanly()
    [listed] = case.service().keep(None).kept
    assert (listed.distribution, listed.once) == ("heinzel-example", True)
    again = updated_by_hand(case, monkeypatch)  # still unreadable: it stays, and the result says so
    assert "until its repository can be read" in next(
        p.reason for p in again.plugins if p.distribution == "heinzel-example"
    )
    assert case.held()
    case.back()
    updated_by_hand(case, monkeypatch)
    assert not case.held()
    assert named(case.receipt)["git"].startswith(case.source.as_uri())
    assert case.installed() == case.identity
    case.installs_cleanly()


OLD_CORE_ONLY = pytest.mark.parametrize("case", [{"requires": "heinzel>=1,<2"}], indirect=True, ids=["old-core-only"])
WAYS_OUT = (
    "hz system keep heinzel-example --undo",
    "hz system plugin remove heinzel-example",
    "No plugin was removed",
)


def assert_refused(case, said, before):
    assert all(way in said for way in WAYS_OUT), said
    assert "heinzel-example 1.0.0 stays as installed" in said
    assert case.versions() == ("1.0.0", "1.0.0", "1.0.0")
    assert others(sources(case.receipt)) == others(before)
    assert case.installed() == case.identity
    case.installs_cleanly()


@OLD_CORE_ONLY
@pytest.mark.parametrize("chosen", ["skipped", "kept"])
@pytest.mark.parametrize("source", ["heinzel==2.0.0", "wheel"], ids=["version", "wheel-file"])
def test_an_update_by_hand_never_takes_out_a_skipped_or_kept_plugin(case, monkeypatch, chosen, source):
    before = sources(case.receipt)
    if chosen == "kept":
        case.service().keep("heinzel-example")
    if source == "wheel":  # no version to read beforehand: only uv finds the conflict
        source = str(next(case.wheels.glob("heinzel-2.0.0-*.whl")))
    skip = ["heinzel-example"] if chosen == "skipped" else []
    with pytest.raises(HeinzelError) as caught:
        updated_by_hand(case, monkeypatch, skip=skip, source=source)
    assert_refused(case, str(caught.value), before)
    assert "could not be kept either" not in str(caught.value)


@OLD_CORE_ONLY
@pytest.mark.parametrize("chosen", ["skipped", "kept"])
def test_an_update_to_the_newest_hz_goes_as_far_as_the_held_plugin_allows(case, monkeypatch, chosen):
    release(case.wheels, "1.5.0")
    if chosen == "kept":
        case.service().keep("heinzel-example")
    result = updated_by_hand(case, monkeypatch, skip=["heinzel-example"] if chosen == "skipped" else [])
    assert case.versions() == ("1.5.0", "2.0.0", "1.0.0")
    example = next(p for p in result.plugins if p.distribution == "heinzel-example")
    assert example.status == "skipped"
    assert "It does not allow hz 2.0.0, the newest release." in example.reason
    assert case.installed() == case.identity
    case.installs_cleanly()


@OLD_CORE_ONLY
def test_the_preview_says_hz_stays_while_the_plugin_does(case):
    example = next(
        p for p in case.service(Newest()).plan(current="1.0.0").plugins if p.distribution == "heinzel-example"
    )
    assert example.action == "unreadable"
    assert "hz 2.0.0 doesn't allow 1.0.0, so hz goes no further than this plugin allows" in example.detail
    assert "hz system plugin remove heinzel-example" in example.detail


@OLD_CORE_ONLY
def test_automatic_updates_never_remove_a_kept_plugin_the_new_hz_does_not_allow(case):
    before = sources(case.receipt)
    case.service().keep("heinzel-example")
    result = case.automatic(case.service())
    assert (result.updated, result.refused, result.blocked) == (False, False, True)
    assert_refused(case, result.message, before)


def test_a_changed_installed_file_is_not_kept(case):
    next(case.prefix.glob("lib/python*/site-packages/heinzel_example/__init__.py")).write_text("changed\n")
    before = case.receipt.read_bytes()
    with pytest.raises(HeinzelError, match="changed since it was installed"):
        case.service().keep("heinzel-example")
    assert case.receipt.read_bytes() == before
    assert case.service().keep(None).kept == []


def test_the_choice_is_listed_undone_and_refused_for_a_name_that_is_no_git_plugin(case, monkeypatch):
    service = case.service()
    with pytest.raises(HeinzelError, match="Can't keep heinzel-clock"):
        service.keep("heinzel-clock")
    with pytest.raises(HeinzelError, match="Can't skip heinzel-clock"):
        updated_by_hand(case, monkeypatch, skip=["heinzel-clock"])
    assert "heinzel-example stays" in service.keep("heinzel-example").message
    listed = service.keep(None)
    assert [p.distribution for p in listed.kept] == ["heinzel-example"]
    assert "undo: hz system keep heinzel-example --undo" in str(render_kept(listed))
    case.back()
    assert "updates again" in service.keep("heinzel-example", undo=True).message
    assert "wasn't kept" in service.keep("heinzel-example", undo=True).message
    assert str(render_kept(service.keep(None))) == "No plugin is kept at its installed version."


def test_uvs_own_record_names_the_local_repository_and_commit(case):
    site = next(case.prefix.glob("lib/python*/site-packages"))
    [example] = [d for d in distributions(path=[str(site)]) if d.name == "heinzel-example"]
    assert installed_from(example) == f"{case.source.resolve()} (commit {case.commit[:7]})"


def interrupted(error=KeyboardInterrupt):
    def fail(*args, **kwargs):
        raise error

    return fail


STEPS = ["reinstall_package", "replace_receipt_requirement"]


def failing(monkeypatch, installation, step, when):
    """Interrupt `step` of a hold or a let go: before it does anything, or after it did."""
    real = getattr(installation, step)

    def run(*args, **kwargs):
        if when == "after":
            real(*args, **kwargs)
        raise KeyboardInterrupt

    monkeypatch.setattr(installation, step, run)
    return lambda: monkeypatch.setattr(installation, step, real)


@pytest.mark.parametrize("when", ["before", "after"])
@pytest.mark.parametrize("step", STEPS)
def test_an_interrupted_keep_loses_nothing(case, monkeypatch, step, when):
    mend = failing(monkeypatch, case.installation, step, when)
    with pytest.raises(KeyboardInterrupt):
        case.service().keep("heinzel-example")
    mend()
    assert case.installed() == case.identity  # the source is still known
    case.installs_cleanly()
    case.service().keep("heinzel-example")
    assert case.held()
    assert [p.distribution for p in case.service().keep(None).kept] == ["heinzel-example"]
    case.back()
    case.service().keep("heinzel-example", undo=True)
    assert named(case.receipt) == case.entry
    assert case.installed() == case.identity
    case.installs_cleanly()


@pytest.mark.parametrize("when", ["before", "after"])
@pytest.mark.parametrize("step", STEPS)
def test_an_interrupted_undo_loses_nothing(case, monkeypatch, step, when):
    case.service().keep("heinzel-example")
    case.back()
    mend = failing(monkeypatch, case.installation, step, when)
    with pytest.raises(KeyboardInterrupt):
        case.service().keep("heinzel-example", undo=True)
    mend()
    case.installs_cleanly()
    assert case.installed()[:2] == case.identity[:2]
    case.service().keep("heinzel-example", undo=True)
    if case.held():  # the receipt kept the wheel: the choice is still there and undoes
        case.service().keep("heinzel-example")
        case.service().keep("heinzel-example", undo=True)
    assert named(case.receipt) == case.entry
    assert case.installed() == case.identity
    case.installs_cleanly()


def test_an_update_interrupted_after_the_skip_still_knows_the_source(case, monkeypatch):
    run = case.installation._runner
    monkeypatch.setattr(
        case.installation,
        "_runner",
        lambda command, environment=None: (
            interrupted()() if command[1:3] == ["tool", "install"] else run(command, environment)
        ),
    )
    with pytest.raises(KeyboardInterrupt):
        updated_by_hand(case, monkeypatch, skip=["heinzel-example"])
    monkeypatch.setattr(case.installation, "_runner", run)
    assert case.installed() == case.identity
    case.installs_cleanly()
    case.back()
    updated_by_hand(case, monkeypatch)
    assert named(case.receipt)["git"].startswith(case.source.as_uri())
    assert case.installed() == case.identity
    case.installs_cleanly()


def changed(case, *, adding=None, removing=None, lifecycle=None):
    """What `hz system plugin add` or `remove` runs, with its verification, and what it says when it fails."""
    service = PluginService(
        SimpleNamespace(settings=SimpleNamespace(state_dir=case.tmp / "state")),  # type: ignore[arg-type]
        case.installation,
        SimpleNamespace(github_token=None),  # type: ignore[arg-type]
        lifecycle=lifecycle,
    )
    if lifecycle is not None:
        with service._mutation():
            return
    service.probe = lambda url: case.refusal
    core, *plugins = case.installation.requirements()
    plugins = [r for r in plugins if canonicalize_name(Requirement(r).name) != removing]
    command = case.installation.tool_install_command(core, [*plugins, *([adding] if adding else [])])
    mutation = _PackageMutation(SimpleNamespace(), case.installation.startup_fingerprint())  # type: ignore[arg-type]
    context = (mutation, (removing,) if removing else ())
    service._run_package_change(
        command, "Failed to change plugins.", "Changing plugins", context=context, adding=adding
    )


@pytest.mark.parametrize("case", [{}, {"second": True}], indirect=True, ids=["one-unreadable", "two-unreadable"])
@pytest.mark.parametrize("how", ["add", "remove"])
def test_other_plugins_can_be_added_and_removed_once_the_unreadable_ones_are_kept(case, how):
    unreadable = ["heinzel-example"] + (["heinzel-other"] if (case.tmp / "gone-other").exists() else [])
    wheel(case.wheels, "heinzel-extra", "1.0.0", requires=("heinzel>=1",))
    change = {"adding": "heinzel-extra"} if how == "add" else {"removing": "heinzel-clock"}
    with pytest.raises(HeinzelError) as caught:
        changed(case, **change)
    said = str(caught.value)
    assert all(f"hz system keep {name}" in said for name in unreadable), said
    for name in unreadable:
        case.service().keep(name)
    changed(case, **change)
    found = environment_versions(case.prefix)
    assert ("heinzel-extra" in found, "heinzel-clock" in found) == ((how == "add"), (how == "add"))
    assert all(found[name] == "1.0.0" for name in unreadable)
    assert [p.distribution for p in case.service().keep(None).kept] == sorted(unreadable)
    assert case.installed() == case.identity
    case.installs_cleanly()


def test_removing_a_kept_plugin_forgets_the_choice_and_adding_it_again_does_not_bring_it_back(case):
    case.service().keep("heinzel-example")
    changed(case, removing="heinzel-example")
    assert case.service().keep(None).kept == []
    case.installs_cleanly()
    case.back()
    changed(case, adding=f"heinzel-example @ git+{case.source.as_uri()}@main")
    assert case.service().keep(None).kept == []
    assert not case.held()
    case.installs_cleanly()


@pytest.mark.parametrize("case", [{"ref": "main"}], indirect=True, ids=["branch"])
def test_a_held_plugin_upgrades_cleanly_once_it_is_let_go(case, monkeypatch):
    updated_by_hand(case, monkeypatch, skip=["heinzel-example"])
    case.back()
    project = case.source / "pyproject.toml"
    project.write_text(project.read_text().replace('version = "1.0.0"', 'version = "1.1.0"'))
    git(case.source, "commit", "-qam", "feat: next")
    case.service().keep("heinzel-example")
    case.service().keep("heinzel-example", undo=True)
    assert case.versions()[2] == "1.0.0"  # the commit installed, not the newest
    release(case.wheels, "3.0.0")
    monkeypatch.setattr(Newest, "version", "3.0.0")
    updated_by_hand(case, monkeypatch)  # a later update follows the branch again
    assert case.versions()[2] == "1.1.0"
    case.installs_cleanly()


def lifecycle(case):
    """The daemon's real mutation guard over the case's installation, with a recorded service manager.

    It shares the updater's state folder, as an installation does.
    """
    binary = case.tmp / "daemon-bin"
    binary.mkdir()
    settings = Settings(
        state_dir=case.tmp / "state",
        config_dir=case.tmp / "daemon-config",
        data_dir=case.tmp / "daemon-data",
        cache_dir=case.tmp / "daemon-cache",
    )
    manager = RecordedManager(binary)
    daemon = DaemonService(
        Kernel(settings),
        settings,
        DaemonSettings(unit_dir=case.tmp / "units"),
        runner=manager,
        platform="darwin",
        uid=lambda: 501,
        clock=lambda: datetime(2026, 12, 4, 8, tzinfo=UTC),
        which=lambda name: f"/bin/{name}",
        desktop_session=lambda: "Aqua",
        birth_fence=lambda: None,
        process_birth=lambda: None,
        quiescence_installation=case.installation,
        quiescence_probe=manager.probe,
        linux_manager_identity=lambda: (1, 2, 3),
        continuity_fingerprint=case.installation.startup_fingerprint,
        host_boot_evidence=lambda: ("11111111-1111-4111-8111-111111111111", 1),
    )
    manager.attach(daemon)
    return daemon


def supervised(case, daemon, releases=None):
    return case.service(releases, lifecycle=SimpleNamespace(mutation=daemon.mutation_guard), require_lifecycle=True)


def pending(daemon):
    return (daemon.state_dir / "mutation-pending.json").exists()


def test_keep_and_undo_complete_their_daemon_mutation(case):
    daemon = lifecycle(case)
    supervised(case, daemon).keep("heinzel-example")
    assert case.held()
    assert not pending(daemon)
    case.back()
    supervised(case, daemon).keep("heinzel-example", undo=True)
    assert named(case.receipt) == case.entry
    assert not pending(daemon)
    assert case.installation.startup_state_matches()
    case.installs_cleanly()


def test_skip_completes_its_daemon_mutation(case, monkeypatch):
    daemon = lifecycle(case)
    updated_by_hand(case, monkeypatch, skip=["heinzel-example"], service=supervised(case, daemon, Newest()))
    assert case.versions() == ("2.0.0", "2.0.0", "1.0.0")
    assert not pending(daemon)
    assert case.installation.startup_state_matches()
    case.installs_cleanly()


@pytest.mark.parametrize("when", ["before", "after"])
@pytest.mark.parametrize("step", STEPS)
def test_a_change_that_fails_is_put_back_and_leaves_nothing_pending(case, monkeypatch, step, when):
    daemon = lifecycle(case)
    mend = failing(monkeypatch, case.installation, step, when)
    with pytest.raises(KeyboardInterrupt):
        supervised(case, daemon).keep("heinzel-example")
    mend()
    assert named(case.receipt) == case.entry
    assert case.installed() == case.identity
    assert not pending(daemon)
    assert case.installation.startup_state_matches()
    supervised(case, daemon).keep("heinzel-example")
    assert case.held()


def killed(case, daemon, monkeypatch, step, change):
    """Run `change` and die at `step` as a killed process does: nothing is cleaned up, and its pid is gone."""
    mend = failing(monkeypatch, case.installation, step, "after")
    with monkeypatch.context() as dead:
        dead.setattr(UpdateService, "_restore_copy", interrupted())
        with pytest.raises(KeyboardInterrupt):
            change()
    mend()
    ended = subprocess.Popen([sys.executable, "-c", "pass"])
    ended.wait(timeout=scaled(60))
    marker = daemon.state_dir / "mutation-pending.json"
    record = json.loads(marker.read_text()) | {"pid": ended.pid}
    marker.write_text(json.dumps(record, indent=2) + "\n")


@pytest.mark.parametrize("step", STEPS)
def test_a_killed_change_is_recovered_by_the_next_one(case, monkeypatch, step):
    daemon = lifecycle(case)
    killed(case, daemon, monkeypatch, step, lambda: supervised(case, daemon).keep("heinzel-example"))
    assert pending(daemon)
    supervised(case, daemon).keep("heinzel-example")
    assert case.held()
    assert not pending(daemon)
    assert case.installation.startup_state_matches()
    assert case.installed() == case.identity
    case.installs_cleanly()


def test_a_kill_inside_uv_never_costs_the_only_copy(case, monkeypatch):
    """uv has uninstalled and not yet installed; even without the copy of the folder, the wheel stays and is used."""

    def uninstalled(*_args, **_kwargs):
        command = [case.installation.uv, "pip", "uninstall", "--python", str(case.prefix / "bin" / "python")]
        (case.prefix / ".lock").touch(mode=0o644)  # as `reinstall_package` makes it before uv runs
        subprocess.run([*command, "heinzel-example"], check=True, capture_output=True, timeout=scaled(60))
        raise KeyboardInterrupt

    with monkeypatch.context() as dying:
        dying.setattr(case.installation, "reinstall_package", uninstalled)
        dying.setattr(UpdateService, "_restore_copy", interrupted())
        with pytest.raises(KeyboardInterrupt):
            case.service().keep("heinzel-example")
    shutil.rmtree(case.tmp / "state" / "auto-update")
    case.installation.record_startup_state(expected=case.installation.startup_fingerprint())
    [only] = (case.tmp / "state" / "kept-wheels").rglob("*.whl")
    tidy(case.tmp / "state", case.installation.plugin_pins(), lambda _name: False)
    assert only.exists()
    case.service().keep("heinzel-example")
    assert case.installed() == case.identity
    case.installs_cleanly()


@pytest.mark.parametrize("gone", ["state", "state/kept-wheels"])
def test_a_kept_copy_that_is_gone_is_rebuilt_from_the_installed_files(case, monkeypatch, gone):
    case.service().keep("heinzel-example")
    shutil.rmtree(case.tmp / gone)
    repair = "hz system keep heinzel-example"
    with pytest.raises(HeinzelError, match=repair):
        changed(case, removing="heinzel-clock")
    with pytest.raises(HeinzelError, match=repair):
        updated_by_hand(case, monkeypatch)
    assert [p.distribution for p in case.service().keep(None).kept] == ["heinzel-example"]
    case.service().keep("heinzel-example")
    updated_by_hand(case, monkeypatch)
    assert case.versions() == ("2.0.0", "2.0.0", "1.0.0")
    assert case.installed() == case.identity
    case.installs_cleanly()


def test_a_skip_ends_by_itself_in_an_automatic_update_once_readable(case, monkeypatch):
    updated_by_hand(case, monkeypatch, skip=["heinzel-example"])
    assert case.service().release_readable() == []
    assert case.held()
    case.back()
    assert case.service().release_readable() == ["heinzel-example"]
    assert named(case.receipt)["git"].startswith(case.source.as_uri())
    assert case.service().keep(None).kept == []
    assert case.installed() == case.identity
    case.installs_cleanly()


def test_a_skipped_commit_that_is_gone_says_what_to_do(case, monkeypatch):
    updated_by_hand(case, monkeypatch, skip=["heinzel-example"])
    shutil.rmtree(case.tmp / "gone")
    repository(case.source, requires="heinzel>=1,<9")  # readable again, without the installed commit
    case.refusal = None
    assert case.service().release_readable() == []
    with pytest.raises(HeinzelError) as caught:
        updated_by_hand(case, monkeypatch)
    said = str(caught.value)
    assert "hz system keep heinzel-example" in said
    assert "hz system plugin remove heinzel-example" in said
    assert case.held()
    assert case.installed() == case.identity
    case.installs_cleanly()
    case.service().keep("heinzel-example")
    updated_by_hand(case, monkeypatch)


@pytest.mark.parametrize("case", [{"second": True}], indirect=True, ids=["two"])
def test_skipping_one_of_two_unreadable_plugins_changes_nothing(case, monkeypatch):
    before = case.receipt.read_bytes()
    with pytest.raises(HeinzelError, match="--skip heinzel-example --skip heinzel-other"):
        updated_by_hand(case, monkeypatch, skip=["heinzel-example"])
    assert case.receipt.read_bytes() == before
    updated_by_hand(case, monkeypatch, skip=["heinzel-example", "heinzel-other"])
    assert case.versions() == ("2.0.0", "2.0.0", "1.0.0")
    case.installs_cleanly()


def sigkilled(patch, change):
    """Run `change` in a forked process that `patch` makes kill itself with SIGKILL."""
    with warnings.catch_warnings():
        # A real kill needs a child holding this test's patches; other tests' idle threads hold no lock it takes.
        warnings.filterwarnings("ignore", message=".*multi-threaded.*fork", category=DeprecationWarning)
        pid = os.fork()
    if pid == 0:
        try:
            patch()
            change()
        finally:
            os._exit(7)
    _, status = os.waitpid(pid, 0)
    assert os.WIFSIGNALED(status), "the change was not killed"


def die():
    os.kill(os.getpid(), signal.SIGKILL)


def dying(case, point, monkeypatch):
    """Make the forked process die at `point` of a change."""

    def after(owner, name):
        real = getattr(owner, name)

        def run(*args, **kwargs):
            real(*args, **kwargs)
            die()

        monkeypatch.setattr(owner, name, run)

    if point == "captured":
        after(MutationScope, "capture")
    elif point == "before-fingerprint":
        monkeypatch.setattr(UpdateService, "_fingerprints", lambda *_args, **_kwargs: die())
    elif point == "fingerprinted":
        after(UpdateService, "_fingerprints")
    elif point == "copying":
        after(shutil, "copytree")
    elif point == "installed":
        after(case.installation, "reinstall_package")
    elif point == "receipt-written":
        after(case.installation, "replace_receipt_requirement")
    else:
        after(ToolSnapshot, "discard")


@pytest.mark.parametrize("record", ["recorded", "never-recorded", "mismatched"])
@pytest.mark.parametrize(
    "point",
    ["captured", "before-fingerprint", "fingerprinted", "copying", "installed", "receipt-written", "copy-retired"],
)
@pytest.mark.parametrize("how", ["keep", "undo"])
def test_a_sigkilled_change_never_leaves_the_installation_stuck(case, monkeypatch, how, point, record):
    if how == "undo":
        case.service().keep("heinzel-example")
        case.back()
    if record == "never-recorded":  # as after a plain `uv tool install`
        (case.prefix / ".heinzel-startup-state").unlink()
    elif record == "mismatched":
        (case.prefix / "bin" / "added-outside-hz").write_text("changed")
    daemon = lifecycle(case)

    def change():
        supervised(case, daemon).keep("heinzel-example", undo=how == "undo")

    sigkilled(lambda: dying(case, point, monkeypatch), change)
    change()  # the next change recovers by itself
    assert not pending(daemon)
    assert case.held() == (how == "keep")
    assert case.installed() == case.identity
    case.installs_cleanly()
    assert case.installation.startup_state_matches() == (record == "recorded")
    supervised(case, daemon).keep("heinzel-example")
    assert not pending(daemon)


@pytest.mark.parametrize("record", ["recorded", "never-recorded"])
def test_a_sigkilled_skip_is_recovered_by_the_next_update(case, monkeypatch, record):
    if record == "never-recorded":
        (case.prefix / ".heinzel-startup-state").unlink()
    daemon = lifecycle(case)

    def update():
        updated_by_hand(case, monkeypatch, skip=["heinzel-example"], service=supervised(case, daemon, Newest()))

    sigkilled(lambda: dying(case, "installed", monkeypatch), update)
    with pytest.raises(HeinzelError, match="Run `hz system keep` first"):
        changed(case, removing="heinzel-clock", lifecycle=SimpleNamespace(mutation=daemon.mutation_guard))
    update()
    assert case.versions() == ("2.0.0", "2.0.0", "1.0.0")
    assert not pending(daemon)
    case.installs_cleanly()


def test_keep_without_a_name_puts_a_sigkilled_change_back(case, monkeypatch):
    daemon = lifecycle(case)
    sigkilled(lambda: dying(case, "installed", monkeypatch), lambda: supervised(case, daemon).keep("heinzel-example"))
    assert "put back" in supervised(case, daemon).keep(None).message
    assert named(case.receipt) == case.entry
    assert case.installed() == case.identity


def test_a_newer_hz_installed_after_a_killed_change_is_not_rolled_back(case, monkeypatch):
    daemon = lifecycle(case)
    sigkilled(lambda: dying(case, "installed", monkeypatch), lambda: supervised(case, daemon).keep("heinzel-example"))
    case.back()
    core, *plugins = case.installation.requirements()
    repaired = case.installation.attempt(case.installation.tool_install_command(core, plugins), "x", dict(os.environ))
    assert repaired.returncode == 0, repaired.stderr
    assert case.versions()[0] == "2.0.0"
    supervised(case, daemon).keep("heinzel-example")
    assert case.versions()[0] == "2.0.0"
    assert case.held()
    assert not pending(daemon)


def test_an_unreadable_plugin_can_be_removed_without_being_kept(case):
    """The way past it for a release that has neither `--skip` nor `keep` (the install guide says so)."""
    changed(case, removing="heinzel-example")
    assert "heinzel-example" not in environment_versions(case.prefix)
