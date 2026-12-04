"""An update around a plugin whose repository can no longer be read, against real uv.

`heinzel-example` was installed from a git repository that was readable only then: the repository is gone afterwards and
uv's cache is emptied, so nothing but the installed files can keep it. A local `file://` repository stands in for
GitHub and the probe says what GitHub would; the stand-in `hz` and the other plugin are local wheels. Nothing reaches
an index or the real tool folders.
"""

import json
import shutil
import tomllib
from datetime import UTC, datetime, timedelta
from importlib.metadata import distributions

import pytest

from heinzel import HeinzelError, Progress
from heinzel.kernel import Installation, ReleaseSource
from heinzel.kernel._install_source import installed_from
from heinzel.kernel.install._installation import _run
from heinzel.modules.system._render import render_kept
from heinzel.modules.system.plugin._probe import classify
from heinzel.modules.system.updater._adapter_state import FileInstallationState
from heinzel.modules.system.updater._announced import Announcement, environment_versions, installed_identity
from heinzel.modules.system.updater._update import UpdateService
from tests._git import git
from tests.integration.auto_update_real_uv_test import needs_uv, original_python, release, wheel  # noqa: F401

pytestmark = [pytest.mark.integration, pytest.mark.real_system, pytest.mark.timeout(90)]

REASON = classify("fatal: could not read Username for 'https://github.com': terminal prompts disabled")


def repository(folder, requires="heinzel>=1"):
    """A git repository holding heinzel-example 1.0.0, and its commit."""
    package = folder / "heinzel_example"
    package.mkdir(parents=True)
    (package / "__init__.py").write_text('VERSION = "1.0.0"\n')
    (folder / "pyproject.toml").write_text(
        '[project]\nname = "heinzel-example"\nversion = "1.0.0"\n'
        f'dependencies = ["{requires}"]\n'
        '[build-system]\nrequires = []\nbuild-backend = "backend"\nbackend-path = ["."]\n'
    )
    shutil.copy(folder.parent / "backend.py", folder / "backend.py")
    git(folder, "init", "--quiet", "--initial-branch=main")
    git(folder, "add", "-A")
    git(folder, "commit", "--quiet", "-m", "feat: example")
    return git(folder, "rev-parse", "HEAD").stdout.strip()


BACKEND = """
import base64, hashlib, tomllib, zipfile, pathlib
def build_wheel(wheel_directory, config_settings=None, metadata_directory=None):
    project = tomllib.loads(pathlib.Path("pyproject.toml").read_text())["project"]
    name, version = "heinzel_example", project["version"]
    info = f"{name}-{version}.dist-info"
    requires = "".join(f"Requires-Dist: {item}\\n" for item in project["dependencies"])
    files = {
        f"{name}/__init__.py": pathlib.Path(name, "__init__.py").read_text(),
        f"{info}/METADATA": f"Metadata-Version: 2.1\\nName: heinzel-example\\nVersion: {version}\\n{requires}",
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
    def latest_version(self, timeout):
        return "2.0.0"

    def highest_version(self, timeout, *, prereleases=False):
        return "2.0.0"


def sources(receipt):
    """Each requirement of a receipt: what it names, whatever else an update records beside them."""
    return tomllib.loads(receipt.read_text())["tool"]["requirements"]


class Case:
    def __init__(self, tmp_path, monkeypatch, python, *, ref, requires):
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
        first = runner(
            ["uv", "tool", "install", "--python", python, "heinzel", "--with", "heinzel-clock", "--with", spec]
        )
        assert first.returncode == 0, first.stderr
        self.receipt = tmp_path / "tools" / "heinzel" / "uv-receipt.toml"
        self.receipt.write_text(self.receipt.read_text().replace("\n[tool.options]\n", "\n").rstrip("\n") + "\n")
        self.prefix = (tmp_path / "tools" / "heinzel").resolve()
        self.installation = Installation(Progress(), prefix=self.prefix, uv=shutil.which("uv"), runner=runner)
        self.installation.record_startup_state(expected=self.installation.startup_fingerprint())
        release(self.wheels, "2.0.0")
        # The repository goes private and uv's cache is gone: only the installed files are left.
        self.source.rename(tmp_path / "gone")
        shutil.rmtree(tmp_path / "cache")
        self.asked: list[str] = []
        self.identity = installed_identity(self.prefix, "heinzel-example")

    def service(self, releases=None):
        def probe(url):
            self.asked.append(url)
            return REASON

        return UpdateService(
            self.installation,
            releases,  # type: ignore[arg-type] - None: no release source is asked
            home=self.tmp / "home",
            state=FileInstallationState(self.tmp / "state"),
            probe=probe,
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


@pytest.mark.parametrize("case", [{"ref": "commit"}, {"ref": "main"}], indirect=True, ids=["commit", "branch"])
def test_a_kept_plugin_lets_automatic_updates_move_the_rest_without_its_repository(case):
    receipt = case.receipt.read_text()
    service = case.service()
    kept = service.keep("heinzel-example")
    assert [(p.distribution, p.version) for p in kept.kept] == [("heinzel-example", "1.0.0")]
    result = case.automatic(case.service())  # a later process: the choice is remembered
    assert result.updated, result.message
    assert case.versions() == ("2.0.0", "2.0.0", "1.0.0")
    assert case.asked == []  # never asked
    assert installed_identity(case.prefix, "heinzel-example") == case.identity
    assert case.receipt.read_text() == receipt  # it still names the git repository
    assert case.service().keep("heinzel-example", undo=True).kept == []


def updated_by_hand(case, monkeypatch, *, skip=(), source=None):
    """`hz system update` as a person runs it; the installed `hz` is a stand-in, so its answers come from metadata."""

    def hz(*args):
        found = environment_versions(case.prefix)
        if args == ("--version",):
            return f"hz {found['heinzel']}"
        return json.dumps([{"distribution": n, "version": v} for n, v in found.items() if n.startswith("heinzel-")])

    monkeypatch.setattr(case.installation, "hz", hz)
    return case.service(Newest()).update(source, current="1.0.0", daemon=False, skip=skip)


def test_an_update_by_hand_stops_and_says_how_to_skip(case, monkeypatch):
    before = case.receipt.read_bytes()
    with pytest.raises(HeinzelError, match="--skip heinzel-example") as caught:
        updated_by_hand(case, monkeypatch)
    assert REASON in str(caught.value)
    assert case.receipt.read_bytes() == before
    assert case.versions() == ("1.0.0", "1.0.0", "1.0.0")


@pytest.mark.parametrize("case", [{"ref": "commit"}, {"ref": "main"}], indirect=True, ids=["commit", "branch"])
def test_skip_updates_the_rest_once_and_keeps_the_installed_plugin(case, monkeypatch):
    before = sources(case.receipt)
    result = updated_by_hand(case, monkeypatch, skip=["heinzel-example"])
    assert case.versions() == ("2.0.0", "2.0.0", "1.0.0")
    states = {p.distribution: p.status for p in result.plugins}
    assert states == {"heinzel-clock": "upgraded", "heinzel-example": "skipped"}
    assert installed_identity(case.prefix, "heinzel-example") == case.identity
    assert sources(case.receipt) == before
    assert case.service().keep(None).kept == []  # this once only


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
    assert sources(case.receipt) == before
    assert installed_identity(case.prefix, "heinzel-example") == case.identity


@OLD_CORE_ONLY
@pytest.mark.parametrize("chosen", ["skipped", "kept"])
@pytest.mark.parametrize("source", [None, "heinzel==2.0.0", "wheel"], ids=["newest", "version", "wheel-file"])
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
def test_the_preview_says_hz_stays_while_the_plugin_does(case):
    example = next(
        p for p in case.service(Newest()).plan(current="1.0.0").plugins if p.distribution == "heinzel-example"
    )
    assert example.action == "unreadable"
    assert "hz 2.0.0 doesn't allow 1.0.0, so hz isn't updated while it stays" in example.detail
    assert "hz system plugin remove heinzel-example" in example.detail


@OLD_CORE_ONLY
def test_automatic_updates_never_remove_a_kept_plugin_the_new_hz_does_not_allow(case):
    before = sources(case.receipt)
    case.service().keep("heinzel-example")
    result = case.automatic(case.service())
    assert (result.updated, result.refused) == (False, True)
    assert_refused(case, result.message, before)


def test_a_changed_installed_file_is_not_kept(case):
    case.service().keep("heinzel-example")
    next(case.prefix.glob("lib/python*/site-packages/heinzel_example/__init__.py")).write_text("changed\n")
    with pytest.raises(HeinzelError, match="changed since it was installed"):
        case.automatic(case.service())
    assert case.versions() == ("1.0.0", "1.0.0", "1.0.0")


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
    assert "updates again" in service.keep("heinzel-example", undo=True).message
    assert "wasn't kept" in service.keep("heinzel-example", undo=True).message
    assert str(render_kept(service.keep(None))) == "No plugin is kept at its installed version."


def test_uvs_own_record_names_the_local_repository_and_commit(case):
    site = next(case.prefix.glob("lib/python*/site-packages"))
    [example] = [d for d in distributions(path=[str(site)]) if d.name == "heinzel-example"]
    assert installed_from(example) == f"{case.source.resolve()} (commit {case.commit[:7]})"
