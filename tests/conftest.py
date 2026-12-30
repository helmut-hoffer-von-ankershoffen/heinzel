"""Shared fixtures. The test-suite policy (one level per test, in order, with timeouts) and the isolation of every
test from the developer's HZ_* variables, config and state (`hz_isolation`) are heinzel.testing's."""

import functools
import importlib.util
import logging
import math
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest

import heinzel.modules.system
from heinzel import Config, Kernel, Module, ModuleRecord, Settings
from heinzel._light_imports import load_lightly
from heinzel.kernel import Origin, _desktop_app, discover
from heinzel.modules.org import _discovery as discovery
from heinzel.modules.system import _github, _release_index
from heinzel.modules.system.place import _unlisted
from heinzel.modules.system.plugin import _feed
from heinzel.modules.system.prerequisite._host import ToolHost
from heinzel.modules.system.updater import _adapter_tags
from heinzel.services.core import _person_here
from heinzel.testing import CATEGORIES, OWN_DIRECTORIES, account_home, isolate_home, reaching_home, scaled

load_lightly()  # as hz does at its start, so the tests run with the packages as it loads them
TEST_ORIGIN = Origin(distribution="heinzel-test", version="9.9.9", builtin=False)


def _strip_git_environment() -> None:
    """Drop GIT_* (GIT_DIR, GIT_INDEX_FILE, GIT_WORK_TREE, ...) that a git hook exported for the pushing repository."""
    for key in [key for key in os.environ if key.startswith("GIT_")]:
        del os.environ[key]
    if (helper := _git_helper()) is not None:
        os.environ.update(helper.TEMPLATE)


@functools.cache
def _git_helper() -> Any:
    """tests/_git.py; None beside a copy of this file that has none (a test of the collection)."""
    return _sibling("_git.py", "heinzel_tests_git") if Path(__file__).with_name("_git.py").is_file() else None


def _refuse_restless_repositories() -> None:
    """Fail a test whose git would go on in the background: its repository was made without tests/fixtures/git_template.

    It judges what this process starts, just before it starts. A script's own git is not seen, but its repositories get
    the template from the environment like all others.
    """
    helper, start = _git_helper(), subprocess.Popen.__init__
    if helper is None or getattr(start, "judges_git", False):
        return

    @functools.wraps(start)
    def judged(self: Any, args: Any, *rest: Any, **options: Any) -> None:
        if (found := helper.restless(args, options.get("cwd"))) is not None:
            pytest.fail(
                f"git may tidy {found} in the background, while the test copies or deletes it: make the repository "
                "with tests._git.git, or with tests._git.TEMPLATE in the environment of its `git init` or `git clone`"
            )
        start(self, args, *rest, **options)

    judged.judges_git = True  # type: ignore[attr-defined]
    subprocess.Popen.__init__ = judged  # type: ignore[method-assign]


@pytest.hookimpl(specname="pytest_configure")
def pytest_configure_git_environment(config: pytest.Config) -> None:
    """Already during collection no child git can reach the repository a hook runs for (see tests/_git.py)."""
    del config
    _strip_git_environment()
    _refuse_restless_repositories()


@pytest.fixture(autouse=True, scope="session")
def _no_hook_git_environment() -> None:
    """For the whole session no test or child git inherits the GIT_* of a hook that started pytest."""
    _strip_git_environment()


@pytest.fixture(autouse=True, scope="session")
def _nested_pytest_has_its_own_temp(tmp_path_factory: pytest.TempPathFactory) -> None:
    """A pytest that a test starts keeps its temp folders below this run's. In the root all runs share, it would also
    clear away the old folders of runs that are clearing at that moment, and fail with what the other one had open."""
    root = tmp_path_factory.getbasetemp() / "nested"
    root.mkdir(exist_ok=True)
    os.environ["PYTEST_DEBUG_TEMPROOT"] = str(root)


_ACCOUNT_HOME = account_home()


_OWN_HOME = pytest.StashKey[tuple[pytest.MonkeyPatch, Path]]()
_NOWHERE = pytest.StashKey[Path]()


@pytest.hookimpl(specname="pytest_configure")
def pytest_configure_nowhere(config: pytest.Config) -> None:
    """Between two tests HZ's folders lead to an empty place, never to the real ones: what a test left running finds
    them there, and `pytest_runtest_teardown` says so. A notice of a test's Heinzel once stood among the real ones."""
    place = Path(tempfile.mkdtemp(prefix="hz-nowhere-"))
    config.stash[_NOWHERE] = place
    config.add_cleanup(functools.partial(shutil.rmtree, place, ignore_errors=True))
    for name in OWN_DIRECTORIES:
        os.environ[name] = str(place / name.lower())


@pytest.hookimpl(specname="pytest_sessionfinish")
def pytest_sessionfinish_saves_coverage(session: pytest.Session) -> None:
    """A worker saves what it measured before it reports its end. Coverage saves on its own only when the process
    exits, and pytest-xdist kills a worker that takes longer than 10 s for that: every test green, its lines lost."""
    coverage = sys.modules.get("coverage")
    if hasattr(session.config, "workerinput") and coverage and (measuring := coverage.Coverage.current()):
        measuring.save()


def _home_variables(item: pytest.Item) -> tuple[str, ...]:
    """What the guard checks: HOME and the HZ directories; e2e lanes keep their HOME, so only the HZ ones there."""
    return OWN_DIRECTORIES if item.get_closest_marker("e2e") is not None else ("HOME", *OWN_DIRECTORIES)


@pytest.hookimpl(wrapper=True, tryfirst=True)
def pytest_runtest_setup(item: pytest.Item) -> Iterator[None]:
    """Each test but e2e gets an empty HOME of its own before any fixture runs (szpt2: a test once ran `hz app
    install` against the Mini's own desktop app). It is set through a MonkeyPatch of its own, never the test's, so a
    test that calls `monkeypatch.undo()` can't bring the real HOME back; it is undone after the last teardown."""
    if item.get_closest_marker("e2e") is None:
        patch = pytest.MonkeyPatch()
        directory = Path(tempfile.mkdtemp(prefix="hz-home-"))
        item.stash[_OWN_HOME] = (patch, directory)
        isolate_home(patch, directory, _ACCOUNT_HOME)
    return (yield)


@pytest.hookimpl(wrapper=True)
def pytest_runtest_call(item: pytest.Item) -> Iterator[None]:
    """A test fails when HOME or an HZ directory leads into the real home as it starts or as it ends."""
    names = _home_variables(item)
    if found := reaching_home(os.environ, _ACCOUNT_HOME, names):
        pytest.fail(f"{', '.join(found)} lead into the real home {_ACCOUNT_HOME}; give the test its own directory")
    result = yield
    if found := reaching_home(os.environ, _ACCOUNT_HOME, names):
        pytest.fail(
            f"the test pointed {', '.join(found)} into the real home {_ACCOUNT_HOME}; use a directory of its own"
        )
    return result


@pytest.hookimpl(wrapper=True, trylast=True)
def pytest_runtest_teardown(item: pytest.Item, nextitem: pytest.Item | None) -> Iterator[None]:
    """After every fixture is torn down (the test's monkeypatch too), the test's own HOME goes and HOME is as before."""
    del nextitem
    try:
        return (yield)
    finally:
        if (own := item.stash.get(_OWN_HOME, None)) is not None:
            patch, directory = own
            patch.undo()
            shutil.rmtree(directory, ignore_errors=True)
        _nothing_was_written_between_tests(item.config.stash[_NOWHERE])


def _nothing_was_written_between_tests(place: Path) -> None:
    """Fail when something wrote where only a run that outlived its test, or a fixture without its own folders, can."""
    if found := sorted(str(each.relative_to(place)) for each in place.rglob("*") if each.is_file()):
        for each in place.iterdir():
            shutil.rmtree(each, ignore_errors=True)
        pytest.fail(
            f"this test or one before it left something running that wrote {', '.join(found[:3])} after its end: "
            "without this place that is the real folder of this hz; wait for it, or give it its own folders"
        )


@pytest.fixture(autouse=True)
def _a_run_ends_with_its_test(hz_isolation: None) -> Iterator[None]:
    """The run that a press starts goes on in a thread: it ends before the test's folders and HOME go."""
    del hz_isolation
    yield
    for run in [each for each in threading.enumerate() if each.name == "hz-job-now"]:
        run.join(scaled(10))
        if run.is_alive():
            pytest.fail("the run of a job outlived its test; wait for it, or end it")


@pytest.fixture(autouse=True)
def _no_machine_profile(monkeypatch: pytest.MonkeyPatch) -> None:
    """No test finds the developer's GitHub or Google login, time zone or Claude Code (or asks gh and gws)."""
    monkeypatch.setattr(discovery, "discover", discovery.Discovered)
    monkeypatch.setattr(discovery, "_run", lambda args: None)  # and no later caller reaches the real CLIs


@pytest.fixture(autouse=True)
def _no_surroundings_of_this_machine(monkeypatch: pytest.MonkeyPatch) -> None:
    """No Heinzel of a test senses the load, the model, the name or the battery of the machine the tests run on."""
    from heinzel.modules.heinzel import _senses, _this_mac, _workspace_here

    monkeypatch.setattr(_senses, "_in_the_background", lambda _read: None)
    monkeypatch.setattr(_workspace_here, "_in_the_background", lambda _read: None)
    monkeypatch.setattr(_this_mac, "_look", _this_mac._reading.release)  # nor starts a program of macOS to ask
    monkeypatch.setattr(_this_mac, "power", str)
    monkeypatch.setattr(_senses, "_power", str)


@pytest.fixture(autouse=True)
def _fresh_login_probes():
    """No test is answered from another test's remembered `claude auth status` or `codex login status`."""
    from heinzel.modules.system.runner import _probe

    _probe.forget()
    yield
    _probe.forget()


@pytest.fixture(autouse=True)
def _release_redirect_offline(monkeypatch: pytest.MonkeyPatch) -> None:
    """The latest-release redirect is a network call like the REST API: no test reaches it unless it fakes it."""

    def offline(url: str, timeout: float) -> tuple[int, str]:
        del timeout
        msg = f"the suite stays offline: {url}"
        raise OSError(msg)

    monkeypatch.setattr(_github, "_head", offline)


OFFLINE_HOSTS = {
    *("api.github.com", b"api.github.com", "updates.heinzel.team", b"updates.heinzel.team"),
    *("photon.komoot.io", b"photon.komoot.io"),
}


@pytest.fixture(autouse=True)
def _github_api_offline(monkeypatch: pytest.MonkeyPatch, request: pytest.FixtureRequest) -> None:
    """No test asks api.github.com: all the machines behind one address share its 60 anonymous requests an hour.

    Nor hz's own update address, whose answer of the day would decide what a test sees, nor the map online that names
    a town hz's list doesn't have: it is a gift for a few questions of people.

    It refuses the name lookup, below everything a test may fake (`_github.get_json`, `_github._open`, the Mac app's own
    reader), and names the test. An `hz` that a test starts has `tests/fixtures/github_offline` for this.
    """
    lookup, test = socket.getaddrinfo, request.node.nodeid

    def offline(host: Any, *args: Any, **kwargs: Any) -> Any:
        if host in OFFLINE_HOSTS:
            msg = f"the suite stays offline: {test} asked {host}; let it fake the answer"
            raise OSError(msg)
        return lookup(host, *args, **kwargs)

    monkeypatch.setattr(socket, "getaddrinfo", offline)


@pytest.fixture(autouse=True)
def _no_town_is_asked_online(monkeypatch: pytest.MonkeyPatch) -> None:
    """No test has a town looked up in the background unless it brings its own map (`system_place_online_test.py`)."""

    def nobody_asks(_ask: Callable[[], None]) -> threading.Thread:
        ended = threading.Thread()
        ended.start()
        ended.join()
        return ended

    monkeypatch.setattr(_unlisted, "in_the_background", nobody_asks)


@pytest.fixture(autouse=True)
def _release_index_offline(monkeypatch: pytest.MonkeyPatch) -> None:
    """PyPI's list of hz releases is a network call too: no test reaches it unless it fakes it."""

    def offline(url: str, etag: str | None, timeout: float) -> tuple[int, str | None, bytes]:
        del etag, timeout
        msg = f"the suite stays offline: {url}"
        raise OSError(msg)

    monkeypatch.setattr(_release_index, "_get", offline)


@pytest.fixture(autouse=True)
def _plugin_tags_offline(monkeypatch: pytest.MonkeyPatch) -> None:
    """No test lists a plugin repository's tags with git; tests about it give their own answer."""

    def offline(owner: str, repository: str, pattern: str, timeout: float) -> list[tuple[str, str]]:
        del pattern, timeout
        msg = f"the suite stays offline: {owner}/{repository}"
        raise OSError(msg)

    monkeypatch.setattr(_adapter_tags, "ls_remote", offline)


@pytest.fixture(autouse=True)
def _no_plugin_repository_probe(monkeypatch: pytest.MonkeyPatch) -> None:
    """No test asks GitHub whether a plugin's repository can be read; tests about it give their own answer."""
    monkeypatch.setattr(heinzel.modules.system, "probe_github", lambda url: None)
    monkeypatch.setattr(heinzel.modules.system.plugin._service, "probe_github", lambda url: None)


@pytest.fixture(autouse=True)
def _no_real_applications(monkeypatch: pytest.MonkeyPatch, tmp_path_factory: pytest.TempPathFactory) -> None:
    """No test reads the desktop app in this machine's /Applications: the Mini's native app would change results."""
    monkeypatch.setattr(_desktop_app, "SYSTEM_APPLICATIONS", tmp_path_factory.getbasetemp() / "no-system-applications")


@pytest.fixture(autouse=True)
def _no_real_homebrew(monkeypatch: pytest.MonkeyPatch) -> None:
    """No test reaches the Homebrew or the tools of the machine it runs on (ADR 0112).

    The machine the prerequisite engine looks at is a Linux host where every tool is present and prints a version, so
    results do not depend on what the developer installed and nothing is ever installed. Tests about the engine, the
    installer or setup describe their own machine (`tests/_prerequisite_machine.py`).
    """
    try:
        from tests._prerequisite_machine import ready_everywhere
    except ImportError:  # a test that runs a copy of this file elsewhere (e2e scheduling) has no `tests` package
        return
    monkeypatch.setattr(ToolHost, "system", classmethod(lambda cls: ready_everywhere()))


@pytest.fixture(autouse=True)
def no_catalog_feed_requests(monkeypatch: pytest.MonkeyPatch) -> None:
    """Tests never read the published plugin catalog from the network; they inject their own."""

    def refuse(url: str, etag: str | None) -> tuple[int, str | None, bytes]:
        message = "no network in tests"
        raise OSError(message)

    monkeypatch.setattr(_feed, "_fetch", refuse)


@pytest.fixture(autouse=True)
def _nobody_is_asked_for_a_finger(monkeypatch: pytest.MonkeyPatch) -> None:
    """No test opens macOS's window for a finger or the password; one that needs an answer gives its own (ADR 0199)."""

    def refuse(does: str, seconds: float) -> str:
        del seconds
        message = f"a test asked the person at this Mac: {does}"
        raise AssertionError(message)

    monkeypatch.setattr(_person_here, "_by_macos", refuse)


@pytest.fixture
def settings() -> Settings:
    return Config.empty().settings(Settings, "hz")


@pytest.fixture
def make_kernel(settings: Settings) -> Callable[..., Kernel]:
    """Build a kernel from modules given as `qualname=module`, optionally on top of the built-in modules."""

    def make(
        *, builtins: bool = False, settings_: Settings | None = None, config: Config | None = None, **modules: Module
    ) -> Kernel:
        records = discover(plugins=False)[0] if builtins else []
        records += [
            ModuleRecord(qualname=name.replace("__", "."), module=module, origin=TEST_ORIGIN)
            for name, module in modules.items()
        ]
        return Kernel(settings_ or settings, records, config=config)

    return make


_ROOT = Path(__file__).resolve().parents[1]
_NODE = re.compile(r"tests/e2e/[A-Za-z0-9_./:-]+\Z")
_TYPE = re.compile(r"(?:^|\n)(?:[A-Za-z_]\w*\.)*([A-Za-z_]\w*(?:Error|Exception)|Failed)(?::|\Z)")
# A browser driver's own stack and the Playwright call that timed out: fixed shapes that hold no value from the failure.
_DRIVER_FRAME = re.compile(r"\b((?:web|desktop)/e2e/[A-Za-z0-9_./-]+\.mjs:[0-9]+)(?::[0-9]+)?")
_DRIVER_TIMEOUT = re.compile(r"\b([a-z][A-Za-z]*\.[a-z][A-Za-z]*: Timeout [0-9]+ms exceeded)")
_ALLOWED_TYPES = frozenset(
    {"AssertionError", "ValueError", "TypeError", "RuntimeError", "TimeoutError", "OSError", "Failed"}
)
_LEVELS = frozenset(CATEGORIES)
_LEVEL_LAYOUT = all((_ROOT / "tests" / level).is_dir() for level in _LEVELS)
_E2E_NODES = pytest.StashKey[tuple[str, ...]]()
_E2E_FILES = pytest.StashKey[set[Path]]()


def _argument_covers(config: pytest.Config, target: Path, *, allow_nodes: bool = False) -> bool:
    """Check whole-directory scope, allowing node-qualified scopes only to locate the guard consumer."""
    for argument in config.args:
        if "::" in argument and not allow_nodes:
            continue
        scope = Path(argument.partition("::")[0])
        if not scope.is_absolute():
            scope = config.invocation_params.dir / scope
        if target.is_relative_to(scope.resolve()):
            return True
    return False


def _inventory_requested(config: pytest.Config) -> bool:
    guard = _ROOT / "tests/integration/e2e_lane_partition_test.py"
    # Copied fixture projects without this core-only guard retain their original lane collection behavior.
    return guard.is_file() and _argument_covers(config, guard, allow_nodes=True)


def pytest_sessionstart(session: pytest.Session) -> None:
    """Start each collection with empty config-owned inventory, even if a caller reuses a config object."""
    session.config.stash[_E2E_NODES] = ()
    session.config.stash[_E2E_FILES] = set()


@pytest.hookimpl
def pytest_collectstart(collector: pytest.Collector) -> None:
    """Record real module collection, including empty files, within this pytest config/xdist worker only."""
    if isinstance(collector, pytest.Module) and collector.path.is_relative_to(_ROOT / "tests/e2e"):
        collector.config.stash.setdefault(_E2E_FILES, set()).add(collector.path.resolve())


def _complete_e2e_inventory(config: pytest.Config) -> tuple[str, ...]:
    """Use the outer real inventory only when its roots and collected files prove completeness."""
    root = _ROOT / "tests/e2e"
    guidance = "Collect the whole tests/e2e directory with -m integration when focusing the partition guard"
    assert _argument_covers(config, root), guidance
    assert not config.getoption("ignore"), "E2E inventory requires collection without --ignore"
    assert not config.getoption("ignore_glob"), "E2E inventory requires collection without --ignore-glob"
    assert not config.getoption("pyargs"), "E2E inventory requires directory-based collection"
    assert not config.getoption("deselect"), "E2E inventory requires collection without --deselect"
    assert not config.getoption("lf"), "E2E inventory requires collection without --lf"
    assert not config.getoption("doctestmodules"), "E2E inventory requires normal non-doctest collection"
    expected = {path.resolve() for path in root.rglob("*.py") if path.match("test_*.py") or path.match("*_test.py")}
    assert config.getini("python_files") == ["test_*.py", "*_test.py"], (
        "E2E inventory requires the normal file patterns"
    )
    assert config.getini("python_functions") == ["test"], "E2E inventory requires normal function patterns"
    assert config.getini("python_classes") == ["Test"], "E2E inventory requires normal class patterns"
    assert expected, "E2E inventory requires test files"
    assert config.stash.get(_E2E_FILES, set()) == expected, "E2E inventory file collection is incomplete"
    nodes = config.stash.get(_E2E_NODES, ())
    assert nodes, "E2E inventory must contain actual collected nodes"
    return nodes


@pytest.fixture
def collected_e2e_nodes(request: pytest.FixtureRequest) -> tuple[str, ...]:
    """Expose only this config's complete real inventory; never recollect inside a test's deadline."""
    return _complete_e2e_inventory(request.config)


def _sibling(name: str, module: str):
    """Load a helper from the file beside this conftest, wherever a test copies them together (bead 0bb)."""
    path = Path(__file__).with_name(name)
    spec = importlib.util.spec_from_file_location(module, path)
    assert spec is not None, path
    assert spec.loader is not None, path
    loaded = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(loaded)
    return loaded


# The lane rules and the cost table they read (bead 4okm1); scripts/lane_costs.py loads the same file.
integration_lanes = _sibling("integration_lanes.py", "heinzel_tests_integration_lanes")
# Keep these integration files' existing node IDs and unit-scoped fixtures until they can move together.
_INTEGRATION_FILES = integration_lanes.LEGACY_FILES


def pytest_addoption(parser: pytest.Parser) -> None:
    """Retain full import-based collection as a comparison; lane validation remains required in both modes."""
    parser.addoption(
        "--full-level-collection",
        action="store_true",
        help="Import every test level before marker selection (diagnostic comparison).",
    )
    parser.addoption(
        "--integration-half",
        type=int,
        choices=range(integration_lanes.MAC_INTEGRATION_LANES + 1),
        default=0,
        help="Run one session of the integration level (CI's integration-1 to -6, on the Mac to -7); 0 runs all.",
    )
    parser.addoption(
        "--integration-shards",
        type=int,
        choices=(2, integration_lanes.MAC_INTEGRATION_LANES, integration_lanes.INTEGRATION_LANES),
        default=2,
        help="Into how many sessions --integration-half cuts the level: 6 lanes (CI's Linux Test jobs), 7 (CI's Mac "
        "jobs), or 2 parts of two of four lanes each (CI's Coverage tests).",
    )
    parser.addoption(
        "--unit-lane",
        type=int,
        choices=range(integration_lanes.UNIT_LANES + 1),
        default=0,
        help="Run one lane of the unit level (CI's unit-1 to unit-6); 0 runs all.",
    )
    parser.addoption(
        "--unit-shards",
        type=int,
        choices=(integration_lanes.COVERAGE_UNIT_LANES, integration_lanes.MAC_UNIT_LANES, integration_lanes.UNIT_LANES),
        default=integration_lanes.UNIT_LANES,
        help="Into how many lanes --unit-lane cuts the level: 6 (CI's Linux Test jobs), 4 (CI's Mac jobs), "
        "or 2 (CI's Coverage tests).",
    )


def _level_layout(config: pytest.Config) -> bool:
    return _LEVEL_LAYOUT and config.getini("testpaths") == ["tests"]


def _path_level(path: Path) -> str | None:
    try:
        relative = path.relative_to(_ROOT / "tests")
    except ValueError:
        return None
    if relative.as_posix() in _INTEGRATION_FILES:
        return "integration"
    return relative.parts[0] if relative.parts and relative.parts[0] in _LEVELS else None


def integration_files() -> list[str]:
    """Every integration test file, relative to tests/, sorted (tests/integration_lanes.py)."""
    return _integration_files()


@functools.cache
def _integration_files() -> list[str]:
    return integration_lanes.integration_files(_ROOT)


@functools.cache
def _integration_partition(shards: int) -> dict[str, int]:
    costs = integration_lanes.read_costs()[integration_lanes.platform_name()]
    return integration_lanes.sessions(integration_files(), costs, shards)


def integration_half(relative: str, shards: int = 2) -> int:
    """1 to SHARDS: the session that runs this integration file, cut by measured cost (tests/integration_lanes.py)."""
    return _integration_partition(shards)[relative]


@functools.cache
def _unit_partition(shards: int) -> dict[str, int]:
    costs = integration_lanes.read_costs(integration_lanes.UNIT_COSTS)["linux"]
    return integration_lanes.lanes(integration_lanes.unit_files(_ROOT), costs, shards)


def _outside_unit_lane(collection_path: Path, config: pytest.Config, lane: int) -> bool | None:
    """Prune the other lanes and the other levels, whose markers their own sessions check."""
    if (
        not _level_layout(config)
        or not collection_path.is_file()
        or not any(collection_path.match(pattern) for pattern in config.getini("python_files"))
        or (level := _path_level(collection_path)) is None
    ):
        return None
    if level != "unit":
        return True
    shards = config.getoption("unit_shards")
    if lane > shards:
        message = f"--unit-lane={lane}: the level is cut into {shards} lanes"
        raise pytest.UsageError(message)
    return True if _unit_partition(shards)[collection_path.relative_to(_ROOT / "tests").as_posix()] != lane else None


def pytest_ignore_collect(collection_path: Path, config: pytest.Config) -> bool | None:
    """Prune unrelated unit files, retaining E2E inventory when the integration partition guard is collected."""
    if lane := config.getoption("unit_lane"):
        return _outside_unit_lane(collection_path, config, lane)
    if (
        config.getoption("markexpr") != "(integration) and not perf"
        or config.getoption("full_level_collection")
        or not _level_layout(config)
        or not collection_path.is_file()
        or not any(collection_path.match(pattern) for pattern in config.getini("python_files"))
    ):
        return None
    level = _path_level(collection_path)
    # The partition guard consumes the real E2E inventory before marker deselection, rather than recursively
    # collecting a second pytest session inside its test deadline. E2E fixture bodies remain deselected normally.
    if level == "e2e" and _inventory_requested(config):
        return None
    if level == "integration" and (half := config.getoption("integration_half")):
        relative = collection_path.relative_to(_ROOT / "tests").as_posix()
        return True if integration_half(relative, config.getoption("integration_shards")) != half else None
    return True if level is not None and level != "integration" else None


@pytest.hookimpl(specname="pytest_collection_modifyitems", hookwrapper=True, tryfirst=True)
def pytest_collection_modifyitems_layout(config: pytest.Config, items: list[pytest.Item]) -> Iterator[None]:
    """Validate each lane's actual markers, including cases another hook deselects or reclassifies."""
    original = tuple(items) if _level_layout(config) else ()
    config.stash[_E2E_NODES] = tuple(item.nodeid for item in original if item.get_closest_marker("e2e") is not None)
    yield
    offenders: set[str] = set()
    for item in original:
        if not item.path.is_relative_to(_ROOT / "tests"):
            continue
        expected = _path_level(item.path)
        actual = [level for level in _LEVELS if item.get_closest_marker(level) is not None]
        if actual != [expected]:
            relative = item.path.relative_to(_ROOT).as_posix()
            safe = relative if re.fullmatch(r"[A-Za-z0-9_./-]+", relative) else "<unclassified-test>"
            offenders.add(f"{safe}: expected {expected or 'a unit, integration or e2e directory'}")
    if offenders:
        message = "Tests must carry exactly one level matching their collection lane:\n  "
        raise pytest.UsageError(message + "\n  ".join(sorted(offenders)))


def _node(value: str) -> str:
    value = value.split("[", 1)[0]
    return value if _NODE.fullmatch(value) else "<redacted-node>"


def _frames(report: object) -> tuple[list[str], str]:
    representation = getattr(report, "longrepr", None)
    crash = getattr(representation, "reprcrash", None)
    message = getattr(crash, "message", "")
    match = _TYPE.search(message) if isinstance(message, str) else None
    kind = match.group(1) if match and match.group(1) in _ALLOWED_TYPES else "Failure"
    traceback = getattr(representation, "reprtraceback", None)
    result = []
    for entry in getattr(traceback, "reprentries", ()):
        location = getattr(entry, "reprfileloc", None)
        raw = getattr(location, "path", None)
        line = getattr(location, "lineno", None)
        if not isinstance(raw, str) or not isinstance(line, int) or line < 1:
            continue
        path = Path(raw)
        try:
            resolved = path.resolve(strict=False)
            relative = resolved.relative_to(_ROOT).as_posix()
        except (OSError, RuntimeError, ValueError):
            continue
        if re.fullmatch(r"[A-Za-z0-9_./-]+", relative):
            result.append(f"{relative}:{line}")
    return result[-12:], kind


def _driver_lines(report: object) -> list[str]:
    """What a failing browser driver was doing, so the line survives a session limit that cuts off pytest's summary."""
    text = str(getattr(report, "longrepr", ""))
    frames = list(dict.fromkeys(_DRIVER_FRAME.findall(text)))[:8]
    return [f"E2E driver {found}" for found in dict.fromkeys(_DRIVER_TIMEOUT.findall(text))] + [
        f"E2E driver frame {frame}" for frame in frames
    ]


def _emit(value: str) -> None:
    sys.stdout.write(value + "\n")
    sys.stdout.flush()


class _Diagnostics:
    def __init__(self) -> None:
        self._durations: dict[str, float] = {}

    def pytest_runtest_logstart(self, nodeid: str, location: object) -> None:
        del location
        _emit(f"E2E start {_node(nodeid)}")

    def pytest_runtest_logreport(self, report: object) -> None:
        nodeid = getattr(report, "nodeid", "")
        if not isinstance(nodeid, str):
            return
        phase = getattr(report, "when", "")
        duration = getattr(report, "duration", 0.0)
        seconds = float(duration) if isinstance(duration, (int, float)) and 0 <= duration <= 3600 else 0.0
        self._durations[nodeid] = self._durations.get(nodeid, 0.0) + seconds
        if getattr(report, "failed", False) and phase in {"setup", "call", "teardown"}:
            frames, kind = _frames(report)
            _emit(f"E2E failure {_node(nodeid)} phase={phase} seconds={seconds:.3f} type={kind}")
            for frame in frames:
                _emit(f"E2E frame {frame}")
            for line in _driver_lines(report):
                _emit(line)
        if phase == "teardown":
            _emit(f"E2E end {_node(nodeid)} seconds={self._durations.pop(nodeid, 0.0):.3f}")


class _FailureNames:
    """Name each failure when it happens: a session its step limit kills never reaches pytest's summary."""

    def pytest_runtest_logreport(self, report: pytest.TestReport) -> None:
        if report.failed:
            _emit(f"\nTEST failure {report.nodeid.split('[', 1)[0]} phase={report.when} seconds={report.duration:.3f}")


def pytest_configure(config: pytest.Config) -> None:
    """Only the controller emits reports; workers forward their normal reports unchanged."""
    if config.getoption("markexpr") == "(integration) and not perf":
        config.pluginmanager.register(_SessionTiming(config), "heinzel-integration-session-timing")
    if not os.environ.get("PYTEST_XDIST_WORKER") and not hasattr(config, "workerinput"):
        if config.getoption("markexpr") == "e2e":
            config.pluginmanager.register(_Diagnostics(), "heinzel-e2e-immediate-diagnostics")
        elif os.environ.get("CI"):
            config.pluginmanager.register(_FailureNames(), "heinzel-immediate-failure-names")


class _WithReason(logging.Formatter):
    """A failed test says why something broke: hz logs that in a field, and pytest shows only the words."""

    def __init__(self, as_before: logging.Formatter) -> None:
        super().__init__()
        self._as_before = as_before

    def format(self, record: logging.LogRecord) -> str:
        reason = getattr(record, "error", None)
        return self._as_before.format(record) + (f" ({reason})" if reason else "")


@pytest.hookimpl(specname="pytest_configure", trylast=True)
def pytest_configure_reasons(config: pytest.Config) -> None:
    if (shown := getattr(config.pluginmanager.get_plugin("logging-plugin"), "report_handler", None)) is not None:
        shown.setFormatter(_WithReason(shown.formatter))


class _MonotonicSessionCap:
    """--session-timeout on the monotonic clock that scripts/steps.py's STEP_TIMEOUT uses, not pytest-timeout's wall
    clock: a runner VM its host paused for 224 s ended a 202 s session as over its 420 s cap (bead z48yp). The cap
    still stops every session that runs longer than it; the job's own timeout bounds the wall clock.

    On a person's machine with more to do than it has CPUs, the cap moves once, to `ROOM` times its seconds: at a load
    of 40 on 18 CPUs a suite without a failure ended at its 120 s, and the push was refused (bead a37kq). A hang still
    ends: a test at its own limit, the session at the moved cap. A runner in CI keeps the cap."""

    ROOM = 5

    def __init__(self, timeout: float) -> None:
        self._timeout = timeout
        self._started = time.monotonic()
        self._moved = False

    @pytest.hookimpl(hookwrapper=True)
    def pytest_runtest_protocol(self, item: pytest.Item) -> Iterator[None]:
        yield
        if (used := time.monotonic() - self._started) <= self._timeout:
            return
        if not self._moved and not os.environ.get("CI") and os.getloadavg()[0] > (os.cpu_count() or 1):
            self._moved, self._timeout = True, self.ROOM * self._timeout
        if used > self._timeout:
            item.session.shouldfail = f"session-timeout: {self._timeout} sec exceeded"


@pytest.hookimpl(specname="pytest_configure", trylast=True)
def pytest_configure_session_clock(config: pytest.Config) -> None:
    """Move pytest-timeout's session cap, once it is set, onto the monotonic clock (_MonotonicSessionCap)."""
    from pytest_timeout import SESSION_EXPIRE_KEY, SESSION_TIMEOUT_KEY  # missing keys fail the session, never pass it

    timeout = config.stash[SESSION_TIMEOUT_KEY]
    if timeout:
        config.stash[SESSION_EXPIRE_KEY] = 0
        config.pluginmanager.register(_MonotonicSessionCap(timeout), "heinzel-monotonic-session-timeout")


@pytest.hookimpl(specname="pytest_configure")
def pytest_configure_quarantine(config: pytest.Config) -> None:
    """Known flakes in tests/quarantine.toml leave the required jobs for the Quarantine lane (scripts/quarantine.py)."""
    try:
        from tests import _quarantine
    except ImportError:  # a copy of this file elsewhere (e2e scheduling) has no `tests` package and no registry
        return
    _quarantine.configure(config, _ROOT)


@pytest.hookimpl(specname="pytest_configure")
def pytest_configure_running(config: pytest.Config) -> None:
    """scripts/steps.py names a file: which tests run now stands there, so a killed run can be explained."""
    if path := os.environ.pop("STEPS_RUNNING", ""):  # taken out: not for the workers, nor a pytest that a test starts
        try:
            from tests import _running
        except ImportError:  # as for the quarantine above
            return
        config.pluginmanager.register(_running.Running(path), "heinzel-running-tests")


class _SessionTiming:
    """Separate collection, test phases and CPU use when the integration session exhausts its budget."""

    def __init__(self, config: pytest.Config) -> None:
        self._config = config
        self._started = time.monotonic()
        self._cpu = os.times()
        self._phases = 0.0
        self._completed = 0

    @pytest.hookimpl(optionalhook=True)
    def pytest_xdist_node_collection_finished(self, node: object, ids: list[str]) -> None:
        worker = getattr(getattr(node, "gateway", None), "id", "")
        if isinstance(worker, str) and re.fullmatch(r"gw[0-9]+", worker):
            _emit(
                f"INTEGRATION collected worker={worker} tests={len(ids)} "
                f"controller_seconds={time.monotonic() - self._started:.3f}"
            )

    def pytest_runtest_logreport(self, report: pytest.TestReport) -> None:
        self._phases += report.duration
        self._completed += report.when == "teardown"

    @pytest.hookimpl(tryfirst=True)
    def pytest_sessionfinish(self, session: pytest.Session, exitstatus: int) -> None:
        del session
        cpu = os.times()
        # Subtract each rounded counter first, so unchanged ticks cannot become a tiny negative total.
        timing = {
            "wall": time.monotonic() - self._started,
            "cpu": (cpu.user - self._cpu.user) + (cpu.system - self._cpu.system),
            "child_cpu": (cpu.children_user - self._cpu.children_user)
            + (cpu.children_system - self._cpu.children_system),
            "phases": self._phases,
            "completed": self._completed,
        }
        if hasattr(self._config, "workeroutput"):
            self._config.workeroutput["heinzel_integration_timing"] = timing
        else:
            _emit(f"INTEGRATION session exit={int(exitstatus)} wall_seconds={timing['wall']:.3f}")

    @pytest.hookimpl(optionalhook=True)
    def pytest_testnodedown(self, node: object, error: object) -> None:
        del error  # Exception text can contain private paths or values.
        worker = getattr(getattr(node, "gateway", None), "id", "")
        timing = getattr(node, "workeroutput", {}).get("heinzel_integration_timing")
        if not isinstance(worker, str) or not re.fullmatch(r"gw[0-9]+", worker) or not isinstance(timing, dict):
            return
        if not all(
            type(timing.get(key)) in {int, float} and math.isfinite(timing[key]) and timing[key] >= 0
            for key in ("completed", "wall", "cpu", "child_cpu", "phases")
        ):
            return
        _emit(
            f"INTEGRATION worker={worker} completed={int(timing['completed'])} "
            f"wall_seconds={timing['wall']:.3f} cpu_seconds={timing['cpu']:.3f} "
            f"child_cpu_seconds={timing['child_cpu']:.3f} phase_seconds={timing['phases']:.3f}"
        )


# The hint lives in its own file so a nested run can load it without heinzel; binding its hooks here registers them
# exactly as before.
_schedule = _sibling("_e2e_schedule.py", "heinzel_tests_e2e_schedule")
pytest_configure_node = _schedule.pytest_configure_node
pytest_collection_modifyitems = _schedule.pytest_collection_modifyitems
