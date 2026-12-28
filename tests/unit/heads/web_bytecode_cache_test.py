"""The supervised server and the daemon keep their compiled modules in the cache folder, never in the tool (qqnoi)."""

import ast
import os
import runpy
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from heinzel.heads import web
from heinzel.heads.web import _serve
from heinzel.modules.system.daemon._children import ProcessSpawner
from heinzel.modules.system.lifecycle._profile import default_profile
from heinzel.modules.system.updater._trial import trial_environment
from heinzel.services.core._job_start import JobStart
from heinzel.services.install import _bytecode
from heinzel.services.install._own_python import isolated
from heinzel.testing import scaled

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[3]


def test_the_prefix_and_its_environment_name_the_cache_folder(tmp_path):
    process, environ = SimpleNamespace(pycache_prefix=None), {}
    folder = _bytecode.keep_bytecode_in_cache(tmp_path / "cache", process, environ)  # type: ignore[arg-type]
    assert folder == tmp_path / "cache/pycache"
    assert process.pycache_prefix == environ["PYTHONPYCACHEPREFIX"] == str(folder)


def test_a_module_first_imported_afterwards_leaves_the_tool_folder_untouched(tmp_path):
    # The isolated start (-I) the launcher uses ignores PYTHONPYCACHEPREFIX, so the process sets the prefix itself.
    tool = tmp_path / "tools/heinzel/lib"
    tool.mkdir(parents=True)
    (tool / "lazy_module.py").write_text("VALUE = 1\n")
    cache = tmp_path / "cache"
    script = (
        "import os, sys\n"
        "from pathlib import Path\n"
        "from heinzel.services.install._bytecode import keep_bytecode_in_cache\n"
        "keep_bytecode_in_cache(Path(sys.argv[1]), sys, os.environ)\n"
        "sys.path.insert(0, sys.argv[2])\n"
        "import lazy_module\n"
        "print(os.environ['PYTHONPYCACHEPREFIX'])\n"
    )
    run = subprocess.run(
        [sys.executable, "-I", "-c", script, str(cache), str(tool)],
        capture_output=True,
        text=True,
        check=False,
        timeout=scaled(30),
        env={"PATH": "/usr/bin:/bin", "PYTHONPATH": str(ROOT / "src")},
    )
    assert run.returncode == 0, run.stderr
    assert run.stdout.strip() == str(cache / "pycache")
    assert not (tool / "__pycache__").exists()
    assert list((cache / "pycache").rglob("lazy_module.*.pyc"))


def test_hz_started_by_the_server_keeps_its_bytecode_out_of_the_tool(monkeypatch, tmp_path):
    # The server's own `hz` children (`ui install` after an update) pass the launcher, whose -I start would drop the
    # folder the server put in their environment; their first imports then raced `uv tool install --force`.
    tool, cache, started = tmp_path / "tools/heinzel/lib", tmp_path / "cache/pycache", []
    tool.mkdir(parents=True)
    (tool / "lazy_module.py").write_text("VALUE = 1\n")
    monkeypatch.setattr(os, "execve", lambda executable, command, environment: started.append((command, environment)))
    monkeypatch.setattr(sys, "pycache_prefix", str(cache))
    monkeypatch.setattr(sys, "dont_write_bytecode", False)
    monkeypatch.setenv("PYTHONPYCACHEPREFIX", str(cache))
    runpy.run_path(str(ROOT / "src/_heinzel_launcher.py"))["cli"]()  # this checkout's, not the installed copy
    [(command, environment)] = started
    isolated = command[: command.index("-m")]
    script = "import sys; sys.path.insert(0, sys.argv[1]); import lazy_module"
    run = subprocess.run(
        [*isolated, "-c", script, str(tool)],
        capture_output=True,
        text=True,
        check=False,
        timeout=scaled(30),
        env=environment,
    )
    assert run.returncode == 0, run.stderr
    assert not (tool / "__pycache__").exists()
    assert list(cache.rglob("lazy_module.*.pyc"))


@pytest.mark.parametrize("supervised", [None, "0" * 32])
def test_only_the_supervised_server_moves_its_bytecode(monkeypatch, tmp_path, supervised):
    moved, served = [], []
    monkeypatch.setattr(_bytecode, "keep_bytecode_in_cache", lambda cache, process, environ: moved.append(cache))
    monkeypatch.setattr(_serve, "serve", lambda kernel, **options: served.append(options["supervised"]))
    kernel = SimpleNamespace(settings=SimpleNamespace(cache_dir=tmp_path / "cache"))
    web.serve(kernel, supervised=supervised)  # type: ignore[arg-type]
    assert served == [supervised]
    assert moved == ([] if supervised is None else [tmp_path / "cache"])


def test_the_service_profile_routes_bytecode_under_its_cache_never_the_tool(tmp_path):
    # The contract: the service's HZ_CACHE_DIR, which its settings read, holds the bytecode; UV_TOOL_DIR stays clean.
    profile = default_profile(tmp_path / "home", tmp_path / "state", tmp_path / "tools/heinzel", tmp_path / "bin/hz")
    process, environ = SimpleNamespace(pycache_prefix=None), {}
    folder = _bytecode.keep_bytecode_in_cache(Path(profile["HZ_CACHE_DIR"]), process, environ)
    assert folder.is_relative_to(profile["HZ_CACHE_DIR"])
    assert not folder.is_relative_to(profile["UV_TOOL_DIR"])
    assert "PYTHONPYCACHEPREFIX" not in profile  # an isolated (-I) start ignores it; the server sets it itself


def test_the_daemon_moves_its_bytecode_before_it_serves(monkeypatch, tmp_path):
    from heinzel.modules.system import daemon

    done = []
    monkeypatch.setattr(_bytecode, "keep_bytecode_in_cache", lambda cache, process, environ: done.append(cache))
    kernel = SimpleNamespace(settings=SimpleNamespace(cache_dir=tmp_path / "cache"))
    service = SimpleNamespace(serve=lambda *, foreground: done.append(foreground))
    daemon.serve(kernel, service, foreground=True)  # type: ignore[arg-type]
    assert done == [tmp_path / "cache", True]


# Every start of a Python of ours --------------------------------------------------------------------------------------

LAUNCHER = "the launcher of `uvx heinzel` runs it from an environment of its own; no service of hz starts that"
STARTS = {
    "_heinzel_launcher.py:_launch": "names the folder itself: it runs before hz can be imported",
    "heinzel/heads/_tool_install.py:hz": "the standard installer asks the hz it has just installed, while no uv runs",
    **{
        f"heinzel/heads/bootstrap.py:{name}": LAUNCHER
        for name in (
            "_install_app",
            "_install_services",
            "_launch_app",
            "_managed_command",
            "_service_status",
            "_workspace_command",
        )
    },
    "heinzel/services/install/_removal_journal.py:__init__": "a command for a person after an uninstall that stopped",
}
"""Which isolated starts of an installed Python don't take `isolated()`, and why each may not."""


def isolated_by_hand() -> set[str]:
    """Every command in the sources with a `-I` of its own that can compile: `-B` writes nothing, `-S` loads nothing."""
    found = set()
    for path in (ROOT / "src").rglob("*.py"):
        source = path.read_text(encoding="utf-8")
        if "static" in path.parts or "-I" not in source:  # a file without it is not worth parsing
            continue
        for function in ast.walk(ast.parse(source)):
            if not isinstance(function, ast.FunctionDef | ast.AsyncFunctionDef):
                continue
            for node in ast.walk(function):
                if isinstance(node, ast.List | ast.Tuple):
                    words = {item.value for item in node.elts if isinstance(item, ast.Constant)}
                    if "-I" in words and not words & {"-B", "-S"}:
                        found.add(f"{path.relative_to(ROOT / 'src').as_posix()}:{function.name}")
    return found


def test_whatever_hz_starts_isolated_compiles_where_hz_does():
    """The web server compiled outside the tool, then its children didn't, then the daemon: never a next place."""
    own = "heinzel/services/install/_own_python.py:isolated"
    assert isolated_by_hand() - {own} == set(STARTS), "start it with `*isolated()`, or say here why it may not"


@pytest.mark.parametrize(
    ("folder", "writes", "flags"),
    [
        (None, True, ["-I"]),
        ("/c/pycache", True, ["-I", "-X", "pycache_prefix=/c/pycache"]),
        ("/c/pycache", False, ["-I", "-B"]),
    ],
)
def test_an_isolated_child_gets_the_folder_that_isolation_drops(monkeypatch, folder, writes, flags):
    monkeypatch.setattr(sys, "pycache_prefix", folder)
    monkeypatch.setattr(sys, "dont_write_bytecode", not writes)
    assert isolated() == flags


def test_a_job_and_a_trial_start_inherit_the_folder(monkeypatch, tmp_path):
    """Neither is isolated, so the environment tells them; the trial's guard is, and loads nothing of the tool."""
    monkeypatch.setenv("PYTHONPYCACHEPREFIX", str(tmp_path / "pycache"))
    for start in ({}, {"system.state:push": JobStart("heinzel", "")}):
        spawner = ProcessSpawner(command=(sys.executable, "-m", "heinzel"), starts=start)
        environment = spawner._environment("system.state:push")
        assert (os.environ if environment is None else environment)["PYTHONPYCACHEPREFIX"] == str(tmp_path / "pycache")
    trial = trial_environment(tmp_path / "scratch", os.environ, tmp_path / "config")
    assert trial["PYTHONPYCACHEPREFIX"] == str(tmp_path / "pycache")


SERVERS = {
    "heinzel/heads/api/__init__.py": "hands over to `_serve.serve`",
    "heinzel/heads/daemon/__init__.py": "has no settings; the command that calls it sets the folder (`_compose`)",
    "heinzel/heads/mcp/__init__.py": "hands over to `_transport.serve`",
    "heinzel/heads/web/_serve.py": "`web.serve` calls it, with the folder set",
}
"""The files whose `serve` leaves the folder to another one."""


def test_every_server_of_ours_keeps_its_compiled_code_out_of_the_tool():
    """They run for days while a person or hz itself replaces the tool; the fifth one is not to repeat the fault."""
    found = {}
    for path in (ROOT / "src/heinzel").rglob("*.py"):
        source = path.read_text(encoding="utf-8")
        if "static" in path.parts or "\ndef serve(" not in source:
            continue
        serve = next(n for n in ast.parse(source).body if isinstance(n, ast.FunctionDef) and n.name == "serve")
        code = ast.unparse(serve)
        found[path.relative_to(ROOT / "src").as_posix()] = (
            "keep_bytecode_in_cache(" in code or "keep_out_of_tool(" in code
        )
    assert {path for path, keeps in found.items() if not keeps} == set(SERVERS), found
    assert len(found) == len(SERVERS) + 5  # the web app, MCP, REST, the daemon and the small server for outside agents


@pytest.mark.parametrize(
    ("tool", "inherited", "kept"),
    [(True, None, "cache/pycache"), (True, "/hz/pycache", "/hz/pycache"), (False, None, None)],
)
def test_a_server_somebody_else_starts_moves_only_out_of_a_tool_and_keeps_what_it_inherited(
    monkeypatch, tmp_path, tool, inherited, kept
):
    prefix = tmp_path / "tools/heinzel"
    prefix.mkdir(parents=True)
    if tool:
        (prefix / "uv-receipt.toml").touch()
    monkeypatch.setattr(sys, "prefix", str(prefix))
    monkeypatch.setattr(sys, "pycache_prefix", inherited)
    monkeypatch.setenv("PYTHONPYCACHEPREFIX", inherited or "")
    _bytecode.keep_out_of_tool(SimpleNamespace(settings=SimpleNamespace(cache_dir=tmp_path / "cache")))
    expected = kept if kept is None or kept.startswith("/") else str(tmp_path / kept)
    assert sys.pycache_prefix == expected
    assert os.environ["PYTHONPYCACHEPREFIX"] == (expected or "")
