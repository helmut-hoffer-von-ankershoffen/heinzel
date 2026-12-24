"""Pytest fixtures for testing Heinzelmännchen modules and plugins, registered automatically (`pytest11`).

A plugin's test needs no conftest:

```python
def test_clock(hz):
    times = hz("clock", "--at", "2026-10-23T12:00:00Z").json
    assert times[0]["zone"] == "Europe/Berlin"
```

Every test sees the terminal CI has: 80 columns and no colour, whatever the developer's terminal and `FORCE_COLOR`
say (`pin_terminal`), so output that depends on either fails locally too.

Every test runs with its own configuration, data, cache, state, log and daemon unit directories, so nothing touches
the developer's setup, and credentials come from the (empty) environment instead of the OS keychain. A test that
stores credentials asks for `hz_credentials`, which keeps them in memory; one that runs a setup step asks for
`hz_prompter`, which answers from a script.

A project that declares the markers `unit`, `integration` and `e2e` (Heinzelmännchen and every plugin from its
template) also gets the test-suite policy of docs/CODING_STANDARDS.md: every test carries exactly one of them, they
run in that order, and each test has its level's timeout (`TIMEOUTS`) unless it sets `@pytest.mark.timeout`. The
timeout of a unit or integration test is CPU time, so a stalled machine turns none red (`heinzel.testing._limits`).
"""

import json
import os
from collections.abc import Callable, Iterable, Mapping, MutableMapping
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Protocol, cast

import pytest

from heinzel.testing._limits import BUDGET, PARALLEL, UNIT_HANG

# pytest finds the hooks in this module; `as` marks them as exported.
from heinzel.testing._limits import pytest_addoption as pytest_addoption
from heinzel.testing._limits import pytest_runtest_makereport as pytest_runtest_makereport
from heinzel.testing._limits import pytest_runtest_protocol as pytest_runtest_protocol
from heinzel.testing._limits import pytest_terminal_summary as pytest_terminal_summary
from heinzel.testing._limits import pytest_timeout_set_timer as pytest_timeout_set_timer

# The levels and deadline helpers live in a module without a Heinzelmännchen import: a test that needs only `scaled`
# then does not depend, for the pre-push test selection (scripts/related_tests.py), on the kernel the fixtures build.
from heinzel.testing._timing import CATEGORIES, TIMEOUTS, scaled, timeout_scale
from heinzel.testing._timing import TIMEOUT_SCALE_VARIABLE as TIMEOUT_SCALE_VARIABLE
from heinzel.testing._timing import process_hang as process_hang

if TYPE_CHECKING:
    from pathlib import Path

    from heinzel.conformance import Report
    from heinzel.kernel import Credentials, Kernel, ScriptedPrompter
    from heinzel.testing.heads import Head, Outcome

# Heinzelmännchen itself is imported inside the fixtures: pytest loads this plugin before coverage measurement starts,
# and a top-level import would hide the import-time lines of every module from the coverage report.

_FAKES = (
    "FakeClock",
    "FakeInstallation",
    "FakeJob",
    "FakeProcess",
    "FakeReleaseSource",
    "FakeServer",
    "FakeServiceManager",
    "FakeStatus",
    "MemoryInstallationState",
    "ScriptedProcessRunner",
    "install_fake_release",
    "installation",
)
"""The fakes of `heinzel.ports`, loaded on first use for the reason above: `from heinzel.testing import FakeClock`."""


def __getattr__(name: str) -> object:
    """Hand out a fake of a port from `heinzel._testing_fakes` without importing Heinzelmännchen at plugin load.

    Raises:
        AttributeError: If `name` is not one of the fakes.
    """
    if name in _FAKES:
        from heinzel import _testing_fakes  # noqa: PLC0415 - see the note above: no top-level Heinzelmännchen import

        return getattr(_testing_fakes, name)
    msg = f"module {__name__!r} has no attribute {name!r}"
    raise AttributeError(msg)


ISOLATED = (
    "HZ_CONFIG",
    "HZ_LOG_LEVEL",
    "HZ_OUTPUT_FORMAT",
    "HZ_PLUGINS_ENABLED",
    "HZ_DISABLED_MODULES",
    "XDG_CONFIG_HOME",
)

TERMINAL_WIDTH = "80"
UNCOLOURED = ("FORCE_COLOR", "NO_COLOR", "PY_COLORS", "CLICOLOR_FORCE")
"""Variables that switch colour on or off; unset, so output is plain whether or not the CI sets one."""

OWN_DIRECTORIES = (
    "HZ_CONFIG_HOME",
    "HZ_DATA_DIR",
    "HZ_CACHE_DIR",
    "HZ_STATE_DIR",
    "HZ_LOG_DIR",
    "HZ_SYSTEM_DAEMON__UNIT_DIR",  # `hz system doctor` asks launchd or systemd only when a unit file is here
    "HZ_CLAUDE_SWITCH_DIR",  # which found MCP servers are switched off: otherwise your home's state folder (ADR 0146)
    "HZ_CLAUDE_HOME",  # whose Claude configuration is read: never yours, so no test lists or starts your MCP servers
)
"""Each test gets its own empty directory for each of these."""

HOME_CACHES = (
    ("UV_CACHE_DIR", "XDG_CACHE_HOME", ".cache/uv"),
    ("UV_PYTHON_INSTALL_DIR", "XDG_DATA_HOME", ".local/share/uv/python"),
    ("PLAYWRIGHT_BROWSERS_PATH", None, "Library/Caches/ms-playwright"),
    ("PLAYWRIGHT_BROWSERS_PATH", None, ".cache/ms-playwright"),
    ("NPM_CONFIG_CACHE", None, ".npm"),
)
"""Download caches that stay where they are when a test gets its own HOME (`isolate_home`): the variable that moves
one, the XDG variable that already moved it elsewhere, and its default place in the home. Never Heinzel's state."""

HOME_SETTINGS = ("Library", "Applications")
"""Folders of a home, besides its dot folders, where installed apps and their settings live."""


@dataclass(frozen=True, slots=True)
class Result:
    """What a `hz` command printed and how it exited."""

    exit_code: int
    output: str

    @property
    def json(self) -> Any:  # noqa: ANN401 - whatever the command printed
        """The output parsed as JSON (the command must have run with `--json`, which `hz(...)` adds)."""
        return json.loads(self.output)


class _Invoked(Protocol):
    exit_code: int
    output: str


def cli_error_message(result: _Invoked) -> str | None:
    """The message of a failed `hz` command, the same for text output and for `--json`; None when it succeeded.

    `result` is what `hz(...)` or Typer's `CliRunner().invoke` returns. A failure prints `Error: <message>` as text, and
    under `--json` (from 0.9.59) one JSON object `{"error": <message>, "code": ...}` on stderr: both give `<message>`.
    Any other failure output (a usage error, a bug report) comes back stripped, as it is. Plugin tests read a failure
    with this instead of matching either shape.

    ```python
    def test_without_a_login_the_command_says_how_to_log_in(hz):
        assert "gh auth login" in cli_error_message(hz("github", "digest"))
    ```
    """
    if result.exit_code == 0:
        return None
    text = result.output.strip()
    try:
        parsed: object = json.loads(text)
    except ValueError:
        parsed = None
    if isinstance(parsed, dict) and isinstance(error := cast("dict[str, object]", parsed).get("error"), str):
        return error
    before, said, rest = text.partition("Error:")
    glyph = before.strip()  # a terminal may show the Heinzel glyph first
    return rest.strip() if said and len(glyph) <= 1 and not glyph.isalnum() else text


def account_home() -> "Path":
    """The home of the account that runs the tests, from the user database: what HOME was before any test moved it."""
    import pwd  # noqa: PLC0415 - POSIX only, like the suites that guard their home
    from pathlib import Path  # noqa: PLC0415 - see the note on imports above

    return Path(pwd.getpwuid(os.getuid()).pw_dir).resolve()


def reaching_home(environ: Mapping[str, str], home: "Path", names: Iterable[str]) -> list[str]:
    """The variables among `names` that lead into `home`: the home itself, or its dot folders, Library or Applications.

    HOME missing counts too, since `Path.home()` then falls back to the account's home. A folder elsewhere in the home
    (a checkout's own temporary folder) is fine.
    """
    from pathlib import Path  # noqa: PLC0415 - see the note on imports above

    found: list[str] = []
    for name in names:
        value = environ.get(name)
        if not value:
            if name == "HOME":
                found.append(name)
            continue
        path = Path(value).expanduser().resolve()
        inside = path.relative_to(home).parts if path.is_relative_to(home) else None
        if inside is not None and (not inside or inside[0].startswith(".") or inside[0] in HOME_SETTINGS):
            found.append(name)
    return found


def isolate_home(monkeypatch: pytest.MonkeyPatch, directory: "Path", home: "Path") -> None:
    """Give a test the empty `directory` as its HOME; the download caches of `home` (`HOME_CACHES`) stay in use."""
    for name, moved_by, place in HOME_CACHES:
        if name not in os.environ and not (moved_by and os.environ.get(moved_by)) and (home / place).is_dir():
            monkeypatch.setenv(name, str(home / place))
    directory.mkdir(mode=0o700, exist_ok=True)
    monkeypatch.setenv("HOME", str(directory))


def pin_terminal(environ: MutableMapping[str, str]) -> None:
    """Make terminal width and colour the same everywhere: 80 columns, no colour, no matter where tests run.

    Typer reads `TERMINAL_WIDTH` and `_TYPER_FORCE_DISABLE_TERMINAL` once, when it is imported; Rich reads `COLUMNS`
    and the colour variables when it prints. So this runs before any test module is imported (`pytest_configure`) and
    again for every test.
    """
    for name in UNCOLOURED:
        environ.pop(name, None)
    environ["COLUMNS"] = TERMINAL_WIDTH
    environ["TERMINAL_WIDTH"] = TERMINAL_WIDTH
    environ["_TYPER_FORCE_DISABLE_TERMINAL"] = "1"


def pytest_configure(config: pytest.Config) -> None:  # noqa: ARG001 - the hook's signature
    """Pin the terminal before Typer is imported by any test module (see `pin_terminal`)."""
    pin_terminal(os.environ)


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    """Enforce the test levels in projects that declare them: exactly one per test, run in order, with timeouts.

    Raises:
        pytest.UsageError: If a test carries none or several of the levels.
    """
    declared = {line.split(":", 1)[0].strip() for line in config.getini("markers")}
    if not declared.issuperset(CATEGORIES):
        return
    offenders = [item.nodeid for item in items if sum(item.get_closest_marker(c) is not None for c in CATEGORIES) != 1]
    if offenders:
        msg = f"Tests must carry exactly one of the markers {CATEGORIES}:\n  " + "\n  ".join(offenders)
        raise pytest.UsageError(msg)
    items.sort(key=_category_index)
    if not config.pluginmanager.hasplugin("timeout"):
        return
    scale = timeout_scale()
    for item in items:
        level = CATEGORIES[_category_index(item)]
        marker = item.get_closest_marker("timeout")
        own = marker is not None and bool(marker.args or "timeout" in marker.kwargs)  # or only options (func_only)
        seconds, options = TIMEOUTS[level], {}
        if marker is not None:
            seconds = marker.args[0] if marker.args else marker.kwargs.get("timeout", seconds)
            options = {key: value for key, value in marker.kwargs.items() if key != "timeout"}
        limit = seconds
        if level != "e2e" and seconds:  # 0 or None switches the timeout off
            if marker is None or own:  # else its compiler or build has a deadline of its own: only the clock counts
                item.stash[BUDGET] = scaled(seconds)
                item.stash[PARALLEL] = level == "integration"
            limit = max(seconds, UNIT_HANG)
        if limit and (not own or scale != 1 or limit != seconds):
            item.add_marker(pytest.mark.timeout(limit * scale, **options), append=False)  # first marker wins


def _category_index(item: pytest.Item) -> int:
    return next(i for i, category in enumerate(CATEGORIES) if item.get_closest_marker(category))


@pytest.fixture(autouse=True)
def hz_isolation(monkeypatch: pytest.MonkeyPatch, tmp_path_factory: pytest.TempPathFactory) -> None:
    """No test sees the developer's HZ_* variables, config or state, touches launchd or systemd or asks for updates."""
    for name in ISOLATED:
        monkeypatch.delenv(name, raising=False)
    # Numbered allocation scans the growing base directory; private children avoid repeating it for each HZ directory.
    directory = tmp_path_factory.mktemp("hz")
    for name in OWN_DIRECTORIES:
        path = directory / name.lower()
        path.mkdir(mode=0o700)
        monkeypatch.setenv(name, str(path))
    isolate_credentials(monkeypatch)
    isolate_google_cli(monkeypatch, directory)
    monkeypatch.setenv("HZ_UPDATE_CHECK", "false")  # no `hz` a test starts asks GitHub for the latest release
    monkeypatch.setenv("HZ_SYSTEM_NOTIFY__NATIVE", "false")  # no tick a test runs pops up a real notification
    monkeypatch.setenv("HZ_SYSTEM_NOTIFY__DOCTOR", "false")  # nor runs doctor at its end
    for name in (*UNCOLOURED, "COLUMNS", "TERMINAL_WIDTH"):
        monkeypatch.delenv(name, raising=False)  # registers the restore; a test may change them
    pin_terminal(os.environ)


def isolate_credentials(monkeypatch: pytest.MonkeyPatch) -> None:
    """Never the real keychain (ADR 0030): credentials come from HZ_CREDENTIAL_* variables, the developer's removed."""
    monkeypatch.setenv("HZ_SYSTEM_CREDENTIAL__BACKEND", "environment")
    for name in [name for name in os.environ if name.startswith("HZ_CREDENTIAL_")]:
        monkeypatch.delenv(name)


GOOGLE_CLI_IDENTITY = (
    "GOOGLE_WORKSPACE_CLI_TOKEN",
    "GOOGLE_WORKSPACE_CLI_CREDENTIALS_FILE",
    "GOOGLE_APPLICATION_CREDENTIALS",
)
"""Variables that hand `gws` another identity; no test inherits them."""


def isolate_google_cli(monkeypatch: pytest.MonkeyPatch, directory: "Path") -> None:
    """Never the developer's Google account: a real `gws` a test reaches finds an empty configuration and no sign-in.

    Tests fake `gws`; on a signed-in machine one that reaches the real CLI (through an installed plugin, say) would
    otherwise read the developer's own calendar or mail.
    """
    empty = directory / "gws"
    empty.mkdir(mode=0o700)
    monkeypatch.setenv("GOOGLE_WORKSPACE_CLI_CONFIG_DIR", str(empty))
    for name in GOOGLE_CLI_IDENTITY:
        monkeypatch.delenv(name, raising=False)


class MemoryBackend:
    """Credentials kept in a dictionary, for tests: `hz_credentials` puts one behind `Credentials`."""

    name = "memory"

    def __init__(self) -> None:
        """Start empty."""
        self.values: dict[tuple[str, str], str] = {}

    def get(self, service: str, name: str) -> str | None:
        """The stored value, or None."""
        return self.values.get((service, name))

    def set(self, service: str, name: str, value: str) -> None:
        """Store a value."""
        self.values[service, name] = value

    def delete(self, service: str, name: str) -> bool:
        """Remove a value; whether there was one."""
        return self.values.pop((service, name), None) is not None


def assert_adapter(adapter: object, capability: str, modes: Iterable[str] = ("read",)) -> None:
    """Assert `adapter` (a class or an instance) implements `capability`'s protocol in `modes` (ADR 0028).

    The kernel checks the same when it registers an adapter; this runs it in a plugin's own unit tests, and also
    compares each method's parameters and their defaults with the protocol's, which the kernel does not. Methods the
    adapter declares unsupported (ADR 0159), and optional ones it doesn't define (ADR 0160), are skipped; a keyword a
    method grew by (ADR 0178) may be left out.

    Raises:
        AssertionError: Naming every method of those modes the adapter lacks or declares with other parameters.
        ValueError: If `capability` is not one the core defines.
    """
    from heinzel.kernel import CAPABILITIES  # noqa: PLC0415 - see the module comment
    from heinzel.kernel.ai._capabilities import declared_unsupported  # noqa: PLC0415 - see the module comment
    from heinzel.spec._capability_types import grown_keywords, older  # noqa: PLC0415 - see the module comment

    spec = CAPABILITIES.get(capability)
    if spec is None:
        msg = f"Unknown capability {capability!r}; known: {', '.join(sorted(CAPABILITIES))}"
        raise ValueError(msg)
    served = set(modes)
    unsupported = declared_unsupported(adapter, spec)
    problems: list[str] = []
    for name, mode in spec.methods.items():
        if mode not in served or name in unsupported:
            continue
        method = getattr(adapter, name, None)
        if not callable(method):
            problems.append(f"{name} is missing (mode {mode})")
            continue
        expected = _parameters(getattr(spec.protocol, name))
        found = _parameters(method)
        if found != older(expected, found, grown_keywords(spec, name)):
            problems.append(f"{name} takes ({', '.join(found)}), the protocol ({', '.join(expected)})")
    if problems:
        label = adapter.__name__ if isinstance(adapter, type) else type(adapter).__name__
        msg = f"{label} doesn't implement {capability} ({spec.protocol.__name__}): " + "; ".join(problems)
        raise AssertionError(msg)


def _parameters(function: Callable[..., object]) -> list[str]:
    """A method's parameters but `self`, as `name` or `name=default`, so defaults are compared too."""
    import inspect  # noqa: PLC0415 - see the module comment

    return [
        p.name if p.default is inspect.Parameter.empty else f"{p.name}={p.default!r}"
        for p in inspect.signature(function).parameters.values()
        if p.name != "self"
    ]


@pytest.fixture
def hz_kernel() -> "Kernel":
    """A kernel with the built-in modules and every installed plugin, configured only by environment variables."""
    from heinzel.kernel import Config, Kernel, Settings, discover  # noqa: PLC0415 - see the module comment

    config = Config.empty()
    records, errors = discover()
    return Kernel(config.settings(Settings, "hz"), records, errors, config)


@pytest.fixture
def hz_credentials(hz_kernel: "Kernel") -> "Credentials":
    """The `Credentials` of `hz_kernel` (and so of `hz`), kept in memory: `hz_credentials.set("api-token", "x")`."""
    from heinzel.kernel import CredentialLet, Credentials  # noqa: PLC0415 - see the module comment

    credentials = Credentials(MemoryBackend(), [(r.qualname, let) for r, let in hz_kernel.lets(CredentialLet)])
    hz_kernel.bind(Credentials, credentials)
    return credentials


@pytest.fixture
def hz_prompter(hz_kernel: "Kernel") -> "ScriptedPrompter":
    """Scripted answers for setup steps run through `hz` (ADR 0032): `hz_prompter.answers += ["", "Tokyo"]`.

    `hz("setup", "clock", json=False)` then asks this prompter instead of a terminal; `hz_prompter.transcript` holds
    every question with its answer and every line the step said.
    """
    from heinzel.kernel import Prompter, ScriptedPrompter  # noqa: PLC0415 - see the module comment

    prompter = ScriptedPrompter()
    hz_kernel.bind(Prompter, prompter)
    return prompter


@pytest.fixture
def hz(hz_kernel: "Kernel") -> Callable[..., Result]:
    """Run a `hz` command in-process: `hz("clock", "--at", "...")`; JSON output unless `json=False`."""
    from typer.testing import CliRunner  # noqa: PLC0415 - see the module comment

    from heinzel.heads.cli import build  # noqa: PLC0415 - see the module comment

    app = build(hz_kernel)
    runner = CliRunner()

    def run(*args: str, json: bool = True) -> Result:
        result = runner.invoke(app, [*args, "--json"] if json else list(args))
        return Result(exit_code=result.exit_code, output=result.output)

    return run


@pytest.fixture(params=("cli", "api", "mcp", "web"))
def hz_head(request: pytest.FixtureRequest) -> Callable[..., "Outcome"]:
    """Run the same operation on each head which exposes it, using the given test kernel."""
    from heinzel.testing.heads import OperationNotExposedError, operate  # noqa: PLC0415 - see the module comment

    def run(kernel: "Kernel", operation: str, /, **arguments: object) -> "Outcome":
        try:
            return operate(cast("Head", request.param), kernel, operation, **arguments)
        except OperationNotExposedError as exc:
            pytest.skip(str(exc))

    return run


@pytest.fixture
def hz_conformance(hz_kernel: "Kernel") -> Callable[..., "Report"]:
    """Check a module's adapters against Core's contracts (`heinzel.conformance`, ADR 0159), built by `hz_kernel`.

    `hz_conformance(module, samples={"tracker": {"issues_updated": {"window": "7d"}}})` raises `ConformanceError`
    listing every problem, warns `ConformanceWarning` for what Core tolerates, and returns the report. An adapter
    instance works too: `hz_conformance(adapter, "mail", modes={"read"})`.
    """
    from heinzel.conformance import assert_conformant  # noqa: PLC0415 - see the module comment

    def check(target: object, capability: str | None = None, **options: Any) -> "Report":  # noqa: ANN401
        return assert_conformant(target, capability, kernel=hz_kernel, **options)

    return check
