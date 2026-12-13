"""The supervised server keeps its compiled modules in the cache folder, never in the installed tool (qqnoi)."""

import os
import runpy
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from heinzel.heads import web
from heinzel.heads.web import _serve
from heinzel.modules.system.lifecycle._profile import default_profile
from heinzel.testing import scaled

pytestmark = pytest.mark.unit

ROOT = Path(__file__).resolve().parents[3]


def test_the_prefix_and_its_environment_name_the_cache_folder(tmp_path):
    process, environ = SimpleNamespace(pycache_prefix=None), {}
    folder = _serve.keep_bytecode_in_cache(tmp_path / "cache", process, environ)  # type: ignore[arg-type]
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
        "from heinzel.heads.web._serve import keep_bytecode_in_cache\n"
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
    monkeypatch.setattr(_serve, "keep_bytecode_in_cache", lambda cache, process, environ: moved.append(cache))
    monkeypatch.setattr(_serve, "serve", lambda kernel, **options: served.append(options["supervised"]))
    kernel = SimpleNamespace(settings=SimpleNamespace(cache_dir=tmp_path / "cache"))
    web.serve(kernel, supervised=supervised)  # type: ignore[arg-type]
    assert served == [supervised]
    assert moved == ([] if supervised is None else [tmp_path / "cache"])


def test_the_service_profile_routes_bytecode_under_its_cache_never_the_tool(tmp_path):
    # The contract: the service's HZ_CACHE_DIR, which its settings read, holds the bytecode; UV_TOOL_DIR stays clean.
    profile = default_profile(tmp_path / "home", tmp_path / "state", tmp_path / "tools/heinzel", tmp_path / "bin/hz")
    process, environ = SimpleNamespace(pycache_prefix=None), {}
    folder = _serve.keep_bytecode_in_cache(Path(profile["HZ_CACHE_DIR"]), process, environ)
    assert folder.is_relative_to(profile["HZ_CACHE_DIR"])
    assert not folder.is_relative_to(profile["UV_TOOL_DIR"])
    assert "PYTHONPYCACHEPREFIX" not in profile  # an isolated (-I) start ignores it; the server sets it itself
