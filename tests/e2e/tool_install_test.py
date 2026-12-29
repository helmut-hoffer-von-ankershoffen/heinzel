"""The full lifecycle, as users run it: install Heinzelmännchen with uv, add a plugin, upgrade, use, remove, uninstall.

Two paths are covered: the commands run directly, and the scripts the `hz-init` / `hz-uninstall` agent skills run.
Needs network (PyPI). Every test gets its own uv tool directory, configuration and skill directory.
"""

import fcntl
import json
import os
import re
import shlex
import shutil
import signal
import subprocess
import sys
import tomllib
from dataclasses import dataclass
from pathlib import Path

import pytest

from heinzel.testing import scaled
from tests.e2e._interpreter_diagnostics import interpreter_diagnostics
from tests.e2e.uv_tool_collision_test import _fixture_wheel

pytestmark = pytest.mark.e2e

REPO = Path(__file__).resolve().parents[2]
HEAD = subprocess.run(
    ["git", "-C", str(REPO), "rev-parse", "HEAD"], capture_output=True, text=True, check=False, timeout=scaled(300)
).stdout.strip()
DUMMY_PLUGIN = REPO / "tests" / "fixtures" / "heinzel-dummy"
SKILLS = REPO / "agent-skills" / "skills"
MODULES_DIR = REPO / "src" / "heinzel" / "modules"


def declared_name(package: Path) -> str | None:
    """The name a package's `module = Module("<name>", ...)` declares, or None if it declares none."""
    text = (package / "__init__.py").read_text(encoding="utf-8")
    match = re.search(r'^module = Module\(\s*"([a-z][a-z0-9-]*)"', text, re.MULTILINE)
    return match[1] if match else None


def builtin_modules() -> set[str]:
    """The built-in modules in the checkout, by the names they declare (the package `telemetry` is `report`)."""
    found: set[str] = set()
    for init in MODULES_DIR.rglob("__init__.py"):
        if init.parent == MODULES_DIR or declared_name(init.parent) is None:
            continue
        chain = [init.parent, *init.parent.parents]
        names = [declared_name(p) for p in reversed(chain[: chain.index(MODULES_DIR)])]
        found.add(".".join(name for name in names if name))
    return found


BUILTIN_MODULES = builtin_modules()


@dataclass
class Sandbox:
    """An isolated place to install Heinzelmännchen: uv tool and bin directories, configuration, data and skills."""

    root: Path
    python_directory: Path
    python: Path
    own_home: bool = False
    """Give the sandbox its own $HOME and let Heinzelmännchen use its default directories inside it."""

    @property
    def home(self) -> Path:
        return self.root / "home"

    @property
    def env(self) -> dict[str, str]:
        env = {
            **os.environ,
            "UV_TOOL_DIR": str(self.root / "tools"),
            "UV_TOOL_BIN_DIR": str(self.root / "bin"),
            "UV_CACHE_DIR": str(self.root / "uv-cache"),
            "UV_PYTHON_INSTALL_DIR": str(self.python_directory),
            "UV_PYTHON": str(self.python),
            "HZ_SYSTEM_AGENT__SKILL_DIRS": json.dumps([str(self.skills)]),
            "HZ_DESKTOP_ISOLATED": "1",  # an update brings this Mac's own app along, and asks GitHub for it
        }
        for name in ("VIRTUAL_ENV", "XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_CACHE_HOME", "XDG_STATE_HOME"):
            env.pop(name, None)
        find_links = env.pop("UV_FIND_LINKS", None)
        if find_links:
            env["PATH"] = f"{self.uv_shim(find_links)}{os.pathsep}{env.get('PATH', '')}"
        if self.own_home:
            for name in ("HZ_CONFIG", "HZ_CONFIG_HOME", "HZ_DATA_DIR", "HZ_CACHE_DIR", "HZ_STATE_DIR", "HZ_LOG_DIR"):
                env.pop(name, None)
            # Reuse managed Pythons while keeping package cache in this sandbox.
            env["HOME"] = str(self.home)
        else:
            env |= {
                "HZ_CONFIG_HOME": str(self.root / "config"),
                "HZ_DATA_DIR": str(self.root / "data"),
                "HZ_CACHE_DIR": str(self.root / "cache"),
                "HZ_STATE_DIR": str(self.root / "state"),
                "HZ_LOG_DIR": str(self.root / "log"),
                "HZ_SYSTEM_DAEMON__UNIT_DIR": str(self.root / "units"),
            }
        return env

    @property
    def hz_bin(self) -> Path:
        return self.root / "bin" / "hz"

    @property
    def skills(self) -> Path:
        return self.root / "skills"

    def run(self, *command: str | Path, timeout: float | None = None, **env: str) -> str:
        """Run `command` in the sandbox, in its own process group.

        On a timeout the whole group is killed, so a build tool it started (pnpm, swiftc) neither outlives the test
        nor keeps the pipes open, and the test fails with the output so far. Pass a `timeout` below the test's own
        for a step that may hang, or the test timeout ends it first with no output.
        """
        process = subprocess.Popen(
            [str(part) for part in command],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            env={**self.env, **env},
            start_new_session=True,
        )
        limit = timeout or scaled(240)
        try:
            stdout, stderr = process.communicate(timeout=limit)
        except subprocess.TimeoutExpired:
            os.killpg(process.pid, signal.SIGKILL)
            stdout, stderr = process.communicate()
            pytest.fail(f"{command} hung for {limit:.0f} s:\n{stdout[-4000:]}\n{stderr[-8000:]}\n{self.diagnose()}")
        except BaseException:
            os.killpg(process.pid, signal.SIGKILL)
            process.communicate()
            raise
        result = subprocess.CompletedProcess(process.args, process.returncode, stdout, stderr)
        assert result.returncode == 0, f"{command} failed:\n{result.stdout}\n{result.stderr}\n{self.diagnose()}"
        return result.stdout

    def uv_shim(self, find_links: str) -> Path:
        """A `uv` first on PATH that gives only its own process the reviewed PyYAML build (Python 3.15 has no wheel).

        uv saves an inherited find-links in the tool receipt as resolver policy, and the installer rightly refuses a
        receipt with options. A user's install never has them, so the shim removes them as soon as uv exits, before
        anything else (an installer script adding a plugin, say) reads the receipt.
        """
        directory = self.root / "uv-shim"
        directory.mkdir(parents=True, exist_ok=True)
        real = shutil.which("uv", path=os.environ.get("PATH"))
        assert real, "uv is not on PATH"
        script = directory / "uv"
        script.write_text(
            f"#!{sys.executable} -I\n"
            "import glob, os, re, subprocess, sys\n"
            f"env = {{**os.environ, 'UV_FIND_LINKS': {find_links!r}}}\n"
            f"code = subprocess.call([{real!r}, *sys.argv[1:]], env=env)\n"
            "for path in glob.glob(os.path.join(os.environ.get('UV_TOOL_DIR', ''), '*', 'uv-receipt.toml')):\n"
            "    text = open(path, encoding='utf-8').read()\n"
            "    new = re.sub(r'\\n\\[tool\\.options\\]\\nfind-links = \\[[^\\]]*\\]\\n', '\\n', text)\n"
            "    if new != text:\n"
            "        open(path, 'w', encoding='utf-8').write(new.rstrip('\\n') + '\\n')\n"
            "sys.exit(code)\n",
            encoding="utf-8",
        )
        script.chmod(0o755)
        return directory

    def diagnose(self) -> str:
        """What the sandbox's bin directory holds, and where the hz launcher's interpreter points."""
        lines = [f"bin: {sorted(p.name for p in (self.root / 'bin').glob('*'))}"]
        lines.append(interpreter_diagnostics(self.root / "tools/heinzel"))
        if self.hz_bin.is_symlink() or self.hz_bin.exists():
            lines.append(f"hz -> {self.hz_bin.resolve()} (exists: {self.hz_bin.resolve().exists()})")
            if self.hz_bin.resolve().exists():
                shebang = self.hz_bin.resolve().read_bytes().split(b"\n", 1)[0].decode(errors="replace")
                interpreter = Path(shebang.removeprefix("#!").split()[0]) if shebang.startswith("#!") else None
                lines.append(f"shebang: {shebang}")
                if interpreter:
                    lines.append(f"interpreter -> {interpreter.resolve()} (exists: {interpreter.resolve().exists()})")
        return "\n".join(lines)

    def hz(self, *args: str) -> str:
        return self.run(self.hz_bin, *args)


@pytest.mark.parametrize("own_home", [False, True])
def test_a_sandbox_leaves_the_macs_own_app_alone(tmp_path, own_home):
    # `hz system update` in a sandbox ran `hz app install --restart` for the app in /Applications.
    assert Sandbox(tmp_path, tmp_path, tmp_path, own_home=own_home).env["HZ_DESKTOP_ISOLATED"] == "1"


def test_sandboxes_keep_separate_uv_caches_and_normal_link_policy(tmp_path, monkeypatch):
    monkeypatch.setenv("UV_CACHE_DIR", str(tmp_path / "foreign-cache"))
    monkeypatch.delenv("UV_LINK_MODE", raising=False)
    directory, python = tmp_path / "pythons", tmp_path / "pythons/python"
    first = Sandbox(tmp_path / "one", directory, python).env
    second = Sandbox(tmp_path / "two", directory, python, own_home=True).env
    assert first["UV_CACHE_DIR"] == str(tmp_path / "one/uv-cache")
    assert second["UV_CACHE_DIR"] == str(tmp_path / "two/uv-cache")
    assert first["UV_PYTHON_INSTALL_DIR"] == second["UV_PYTHON_INSTALL_DIR"] == str(directory)
    assert first["UV_PYTHON"] == second["UV_PYTHON"] == str(python)
    assert "UV_LINK_MODE" not in first
    assert "UV_LINK_MODE" not in second


def test_sandbox_selects_private_managed_python_without_receipt_options(sandbox, tmp_path):
    wheels = tmp_path / "wheels"
    wheels.mkdir()
    wheel = _fixture_wheel(wheels, "1.0.0", ["fixture-owned"])
    sandbox.run("uv", "tool", "install", "--offline", wheel)
    prefix = sandbox.root / "tools/fixture-owned"
    assert (prefix / "bin/python").resolve(strict=True) == sandbox.python
    receipt = tomllib.loads((prefix / "uv-receipt.toml").read_text())
    assert not receipt.get("tool", {}).get("options")


@pytest.fixture(scope="module")
def wheel(tmp_path_factory) -> Path:
    dist = tmp_path_factory.mktemp("dist")
    subprocess.run(
        [sys.executable, str(REPO / "scripts/build.py"), "--wheel", "--out-dir", str(dist)],
        check=True,
        timeout=scaled(300),
    )
    return next(dist.glob("heinzel-*.whl"))


@pytest.fixture(scope="module")
def seed_uv_cache(tmp_path_factory, wheel, fixture_managed_python) -> Path:
    """One cold install of the dependencies, shared by the xdist workers, for each sandbox to start from a copy of.

    A sandbox's own empty cache downloaded and unpacked everything again on each install, which took a macOS test
    past its time limit. Each sandbox still owns its cache; a cold download is what the README test proves.
    """
    shared = tmp_path_factory.getbasetemp().parent
    with (shared / "seed-uv-cache.lock").open("w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        root = shared / "seed-uv-cache"
        cache = root / "uv-cache"
        if not cache.is_dir() or not (root / "complete").exists():
            root.mkdir(exist_ok=True)
            Sandbox(root, *fixture_managed_python).run("uv", "tool", "install", wheel)
            (root / "complete").touch()
    return cache


def seeded(sandbox: Sandbox, cache: Path) -> Sandbox:
    """The sandbox with its own copy of the seeded cache; the copy clones files where the filesystem can."""
    clone = ["cp", "-cR"] if sys.platform == "darwin" else ["cp", "-R", "--reflink=auto"]
    subprocess.run([*clone, str(cache), str(sandbox.root / "uv-cache")], check=True, timeout=scaled(60))
    return sandbox


@pytest.fixture
def sandbox(tmp_path, fixture_managed_python, seed_uv_cache) -> Sandbox:
    return seeded(Sandbox(tmp_path, *fixture_managed_python), seed_uv_cache)


@pytest.mark.timeout(300)
@pytest.mark.long_running
def test_direct_lifecycle(sandbox, wheel):
    """A cold macOS run builds the wheel and exercises several isolated uv installs/upgrades."""
    sandbox.run("uv", "tool", "install", wheel)
    assert sandbox.hz("--version").startswith("hz ")
    info = json.loads(sandbox.hz("system", "info", "--json"))
    assert {m["qualname"] for m in info["modules"]} == BUILTIN_MODULES
    assert json.loads(sandbox.hz("system", "changelog", "--json")).startswith("# Changelog")
    assert Path(json.loads(sandbox.hz("system", "config", "init", "--json"))).is_file()

    installed = json.loads(sandbox.hz("system", "agent", "install", "--json"))
    assert {skill["name"] for skill in installed} == {"hz", "hz-init", "hz-uninstall"}
    assert (sandbox.skills / "hz-init" / "scripts" / "install.sh").is_file()

    sandbox.hz("system", "plugin", "develop", DUMMY_PLUGIN)
    assert sandbox.hz("dummy", "hello").strip() == "hello from dummy"
    # ADR 0006: plugins are recorded in the uv tool receipt, so upgrading Heinzelmännchen keeps them.
    sandbox.run("uv", "tool", "upgrade", "heinzel")
    assert sandbox.hz("dummy", "greet", "--name", "Ada").strip() == "Hello, Ada!"
    [dummy] = json.loads(sandbox.hz("system", "plugin", "list", "--json"))
    assert (dummy["distribution"], dummy["version"], dummy["modules"]) == (
        "heinzel-dummy",
        "1.2.3",
        ["dummy", "dummy.greet"],
    )
    assert (dummy["source_kind"], dummy["enabled"]) == ("path", True)
    assert [e["action"] for e in json.loads(sandbox.hz("system", "plugin", "history", "--json"))] == ["develop"]
    sections = json.loads(sandbox.hz("system", "info", "--json"))["sections"]
    assert sections["dummy"] == {"greeting": "hello from dummy"}  # the core's own uses are tested in integration

    # `hz system update --source` switches the source and keeps plugins too.
    assert sandbox.hz("system", "update", "--source", str(wheel)).lstrip().startswith("✓ hz")
    assert sandbox.hz("dummy", "hello").strip() == "hello from dummy"

    sandbox.hz("system", "plugin", "remove", "heinzel-dummy")
    assert json.loads(sandbox.hz("system", "plugin", "list", "--json")) == []
    assert json.loads(sandbox.hz("system", "agent", "uninstall", "--json"))
    assert not (sandbox.skills / "hz-init").exists()

    sandbox.run("uv", "tool", "uninstall", "heinzel")
    assert not sandbox.hz_bin.exists()


INIT = SKILLS / "hz-init" / "scripts" / "install.sh"
UNINSTALL = SKILLS / "hz-uninstall" / "scripts" / "uninstall.sh"


def hz_init(root: Path, python, cache: Path, wheel: Path) -> tuple[Sandbox, str]:
    """What `/hz-init --plugin <dummy>` does in a fresh sandbox with its own $HOME, via the script the skill ships."""
    sandbox = seeded(Sandbox(root, *python, own_home=True), cache)
    sandbox.home.mkdir()
    return sandbox, sandbox.run("bash", INIT, "--plugin", DUMMY_PLUGIN, HZ_SOURCE=str(wheel))


@pytest.fixture(scope="module")
def hz_inited(tmp_path_factory, wheel, fixture_managed_python, seed_uv_cache) -> tuple[Sandbox, str]:
    """One `/hz-init` for the tests that leave the installation in place, so the install is not repeated for each.

    The installs are most of a lifecycle's time and the whole lifecycle in one test outgrew its 120 s on macOS.
    Tests that use this must leave the installation usable; the one that removes it makes its own.
    """
    return hz_init(tmp_path_factory.mktemp("hz-init"), fixture_managed_python, seed_uv_cache, wheel)


def test_hz_init_installs_core_plugin_configuration_and_skills(hz_inited):
    sandbox, output = hz_inited
    assert "==> Done" in output
    assert sandbox.hz("dummy", "hello").strip() == "hello from dummy"
    assert [p.name for p in sandbox.home.rglob("config.toml")] == ["config.toml"]
    assert {p.name for p in sandbox.skills.iterdir()} == {"hz", "hz-init", "hz-uninstall"}


def test_hz_init_again_updates_in_place_and_keeps_plugins_and_configuration(hz_inited, wheel):
    sandbox, _ = hz_inited
    sandbox.run("bash", INIT, HZ_SOURCE=str(wheel))
    assert sandbox.hz("dummy", "hello").strip() == "hello from dummy"
    data_dir = Path(json.loads(sandbox.hz("system", "config", "get", "hz.data_dir", "--json"))["value"])
    assert data_dir.is_relative_to(sandbox.home)


def test_hz_uninstall_purge_removes_everything_and_twice_is_harmless(
    tmp_path, wheel, fixture_managed_python, seed_uv_cache
):
    sandbox, output = hz_init(tmp_path, fixture_managed_python, seed_uv_cache, wheel)
    assert "==> Done" in output
    data_dir = Path(json.loads(sandbox.hz("system", "config", "get", "hz.data_dir", "--json"))["value"])
    assert data_dir.is_relative_to(sandbox.home)
    data_dir.mkdir(parents=True, exist_ok=True)

    sandbox.run("bash", UNINSTALL, "--purge")
    assert not sandbox.hz_bin.exists()
    assert not sandbox.skills.exists() or not any(sandbox.skills.iterdir())
    assert not list(sandbox.home.rglob("config.toml"))
    assert not data_dir.exists()

    # Uninstalling twice is harmless.
    assert "not installed" in sandbox.run("bash", UNINSTALL)


def test_install_from_git_like_users_do(sandbox):
    """`uv tool install git+https://...` builds from a git checkout; this builds from the local repository's HEAD."""
    if not HEAD:
        pytest.skip("needs a git checkout with at least one commit")
    # Under the e2e test timeout (120 s, scaled), so a hung source build fails with its output instead of none.
    sandbox.run("uv", "tool", "install", "--verbose", f"git+file://{REPO}@{HEAD}", timeout=scaled(100))
    assert sandbox.hz("--version").startswith("hz ")
    assert json.loads(sandbox.hz("system", "changelog", "--json")).startswith("# Changelog")
    assert {s["name"] for s in json.loads(sandbox.hz("system", "agent", "skills", "--json"))} == {
        "hz",
        "hz-init",
        "hz-uninstall",
    }


def installed_core(sandbox, wheel) -> None:
    """Core installed from this checkout's wheel; plugin artifacts and revisions are selected independently.

    Only `test_install_from_git_like_users_do` builds core from a git checkout: that build runs the web app's pnpm
    install and vite build and, on macOS, compiles Heinzel Notifier. Each plugin test repeating it made four source
    builds per suite, and two that hung on a macOS VM ran into the e2e timeout and the suite past its session cap.
    """
    sandbox.run("uv", "tool", "install", wheel)


def dummy_git_source(sandbox, tmp_path):
    """A synthetic HTTPS source backed by a local bare repository; no real plugin or network."""
    work = tmp_path / "work"
    subprocess.run(["cp", "-R", str(DUMMY_PLUGIN), str(work)], check=True, timeout=scaled(60))
    git = ["git", "-C", str(work), "-c", "user.name=t", "-c", "user.email=t@example.com"]
    subprocess.run(["git", "init", "-q", "-b", "main", str(work)], check=True, timeout=scaled(60))
    subprocess.run([*git, "add", "."], check=True, timeout=scaled(60))
    subprocess.run([*git, "commit", "-q", "-m", "plugin"], check=True, timeout=scaled(60))
    bare = tmp_path / "heinzel-dummy.git"
    subprocess.run(["git", "clone", "-q", "--bare", str(work), str(bare)], check=True, timeout=scaled(60))
    rewrite = {
        "GIT_CONFIG_COUNT": "1",
        "GIT_CONFIG_KEY_0": f"url.{bare}.insteadOf",
        "GIT_CONFIG_VALUE_0": "https://git.example.test/acme/heinzel-dummy",
    }
    spec = "heinzel-dummy @ git+https://git.example.test/acme/heinzel-dummy@main"
    return spec, rewrite


def test_a_plugin_preview_hint_works_pasted_with_its_operation_receipt(sandbox, wheel, tmp_path):
    installed_core(sandbox, wheel)
    spec, rewrite = dummy_git_source(sandbox, tmp_path)
    preview = sandbox.run(sandbox.hz_bin, "system", "plugin", "add", spec, **rewrite)
    assert "Not installed yet" in preview
    [hint] = [line for line in preview.splitlines() if line.startswith("To install: ")]
    command = shlex.split(hint.removeprefix("To install: "))
    assert command[0] == "hz"
    operation_id = command[command.index("--operation-id") + 1]
    assert re.fullmatch(r"[A-Za-z0-9_-]{40,50}", operation_id)
    assert "Installed heinzel-dummy" in sandbox.run(sandbox.hz_bin, *command[1:], **rewrite)
    assert [p["distribution"] for p in json.loads(sandbox.hz("system", "plugin", "list", "--json"))] == [
        "heinzel-dummy"
    ]
    assert sandbox.hz("dummy", "--help")  # the plugin loads


def test_a_plugin_from_a_git_repository_is_added_with_confirm(sandbox, wheel, tmp_path):
    """A git spec over https, served from a local bare repository through git's insteadOf (no network)."""
    installed_core(sandbox, wheel)
    spec, rewrite = dummy_git_source(sandbox, tmp_path)
    preview = sandbox.run(sandbox.hz_bin, "system", "plugin", "add", spec, **rewrite)
    assert "Not installed yet" in preview
    assert "✓ Installed" in sandbox.run(sandbox.hz_bin, "system", "plugin", "add", spec, "--confirm", **rewrite)
    assert sandbox.hz("dummy", "hello").strip() == "hello from dummy"


def test_the_web_head_streams_an_independent_plugin_installation(sandbox, wheel, tmp_path):
    import httpx

    installed_core(sandbox, wheel)
    spec, rewrite = dummy_git_source(sandbox, tmp_path)
    ui = subprocess.Popen(
        [str(sandbox.hz_bin), "ui", "serve", "--port", "0"],
        env={**sandbox.env, **rewrite, "BROWSER": "true"},
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        assert ui.stderr is not None
        line = next(line for line in ui.stderr if "runs at" in line)
        url = line.strip().rsplit(" ", 1)[-1]
        base, token = url.split("#token=")
        auth = {"Authorization": f"Bearer {token}"}
        add = f"{base.rstrip('/')}/api/system/plugin/add"
        shown = httpx.post(add, params={"spec": spec}, headers=auth, timeout=scaled(120)).json()
        assert shown["done"] is False
        assert shown["candidate"]["first_party"] is False
        # The UI streams installation so the task appears immediately and quiet builds stay alive across proxies.
        events: list[tuple[str, dict]] = []
        event_name = ""
        data = ""
        with httpx.stream(
            "POST",
            f"{base.rstrip('/')}/api/stream/system/plugin/add",
            params={"spec": shown["candidate"]["spec"], "confirm": True},
            headers=auth,
            timeout=scaled(240),
        ) as response:
            assert response.status_code == 200
            assert response.headers["content-type"].startswith("text/event-stream")
            for line in response.iter_lines():
                if line.startswith("event: "):
                    event_name = line.removeprefix("event: ")
                elif line.startswith("data: "):
                    data = line.removeprefix("data: ")
                elif not line and event_name and data:
                    events.append((event_name, json.loads(data)))
                    event_name = data = ""
                    if events[-1][0] in {"result", "error"}:
                        break
        # The planned steps come first, pending, so the dialog can say "step 1 of 2"; then each step runs.
        phases = [data for kind, data in events if kind == "phase"]
        assert [(step["id"], step["state"]) for step in phases[:2]] == [("install", "pending"), ("verify", "pending")]
        assert [kind for kind, _ in events[:2]] == ["phase", "phase"]
        assert ("task", {"text": "Adding plugin heinzel-dummy"}) in events
        assert {step["id"]: step["state"] for step in phases}["install"] == "done"
        assert {step["id"]: step["state"] for step in phases}["verify"] == "done"
        assert events[-1][0] == "result", events
        assert events[-1][1]["data"]["done"] is True
    finally:
        ui.terminate()
        ui.wait(scaled(30))
        if ui.stderr is not None:
            ui.stderr.close()
    assert sandbox.hz("dummy", "--help")
