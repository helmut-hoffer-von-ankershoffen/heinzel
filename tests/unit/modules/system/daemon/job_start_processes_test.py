"""One run of a job as the background service starts it: a real process with really installed plugins (ADR 0169)."""

import json
import os
import subprocess
import sys

import pytest

from heinzel.modules.system.daemon._scheduler import EXIT_TIMED_OUT
from heinzel.testing import scaled

pytestmark = [pytest.mark.unit, pytest.mark.timeout(scaled(120))]  # each run is a start of hz, about a second

PLUGIN = """
import importlib
from pathlib import Path
from heinzel import Kernel, Module
Path({marks!r}, {name!r}).touch()

class Service:
    name = {name!r}

module = Module({name!r}, "A plugin.")
module.service(Service)
{jobs}
"""
JOBS = """
@module.job(schedule="@daily", name="alone")
def alone(service: Service) -> str:
    '''Its own service.'''
    return service.name

@module.job(schedule="@daily", name="counts")
def counts(kernel: Kernel) -> list[str]:
    '''Every plugin, which it declares nowhere.'''
    return sorted(r.qualname for r in kernel.modules if not r.origin.builtin)

@module.job(schedule="@daily", name="imports")
def imports() -> str:
    '''Another plugin's package, which it declares nowhere.'''
    return type(importlib.import_module("heinzel_other").__spec__.loader).__name__
"""
THREADS = """
import sys, threading, time

def _loader() -> str:
    try:
        return type(importlib.import_module("heinzel_other").__spec__.loader).__name__
    except ImportError as exc:
        return f"ImportError: {exc}"

def _both(asks, imports) -> list[str]:
    seen = {}
    threads = [
        threading.Thread(target=lambda: seen.update(modules=len(asks()) > 0), daemon=True),
        threading.Thread(target=lambda: seen.update(first=imports()), daemon=True),
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(PATIENCE)
    if len(seen) < 2:
        return ["hangs"]
    return [seen["first"], _loader()]

def _slow_is_loading() -> None:
    while not Path(MARKS, "slow").exists():
        time.sleep(0.01)

@module.job(schedule="@daily", name="during")
def during(kernel: Kernel) -> list[str]:
    '''Import a plugin while another thread loads them all.'''
    def imports() -> str:
        _slow_is_loading()
        return _loader()
    return _both(lambda: kernel.modules, imports)

@module.job(schedule="@daily", name="crossing")
def crossing(kernel: Kernel) -> list[str]:
    '''Be inside the import of a plugin, with its import lock held, as another thread starts to load them all.'''
    guard = next(finder for finder in sys.meta_path if type(finder).__name__ == "OtherPlugins")
    load, inside = guard.load, threading.Event()
    def late(name: str) -> object:
        inside.set()
        _slow_is_loading()
        return load(name)
    guard.load = late
    def asks() -> object:
        inside.wait()
        return kernel.modules
    return _both(asks, _loader)

@module.job(schedule="@daily", name="locates")
def locates() -> list[str]:
    '''Where a plugin is, without importing it.'''
    spec = importlib.util.find_spec("heinzel_other")
    return [str(spec.origin), *spec.submodule_search_locations]
"""
SLOW = """
import time
from datetime import timedelta

@module.job(schedule="@daily", timeout=timedelta(seconds=0.2), name="slow")
def slow() -> None:
    '''Longer than it may.'''
    time.sleep(60)
"""
STARTS = """
import json
from heinzel.kernel import boot
from heinzel.services.core._job_start import job_starts
print(json.dumps({job: start.variable() for job, start in job_starts(boot()).items()}))
"""


class Site:
    """Plugins installed in a folder, and a profile of their own."""

    def __init__(self, root):
        self.site, self.marks, self.home = root / "site", root / "marks", root / "home"
        for path in (self.site, self.marks, self.home):
            path.mkdir()
        self.environment = {
            **{key: value for key, value in os.environ.items() if not key.startswith(("HZ_", "HEINZEL_"))},
            **{f"HZ_{name}_DIR": str(root / name.lower()) for name in ("CONFIG", "DATA", "STATE", "CACHE", "LOG")},
            "HOME": str(self.home),
            "PYTHONPATH": str(self.site),
            "HZ_UPDATE_CHECK": "false",
        }

    def install(self, name, *, jobs="", version="1.0", requires=(), before=""):
        package = self.site / f"heinzel_{name}"
        package.mkdir(exist_ok=True)
        code = before + PLUGIN.format(marks=str(self.marks), name=name, jobs=jobs)
        (package / "__init__.py").write_text(code)
        info = self.site / f"heinzel_{name}-1.0.dist-info"
        info.mkdir(exist_ok=True)
        needs = "".join(f"Requires-Dist: {need}\n" for need in ("heinzel", *requires))
        (info / "METADATA").write_text(f"Metadata-Version: 2.1\nName: heinzel-{name}\nVersion: {version}\n{needs}")
        points = "".join(f"[heinzel.{group}]\n{name} = heinzel_{name}\n" for group in ("modules", "connected_sources"))
        (info / "entry_points.txt").write_text(points)
        files = [f"heinzel_{name}/__init__.py", *(f"{info.name}/{f}" for f in ("METADATA", "entry_points.txt"))]
        (info / "RECORD").write_text("".join(f"{file},,\n" for file in files))

    def _run(self, *arguments, **environment):
        for mark in self.marks.iterdir():
            mark.unlink()
        return subprocess.run(
            [sys.executable, *arguments],
            env={**self.environment, **environment},
            cwd=self.home,
            capture_output=True,
            text=True,
            check=False,
            timeout=scaled(120),
        )

    def starts(self):
        done = self._run("-c", STARTS)
        assert done.returncode == 0, done.stderr
        return json.loads(done.stdout)

    def run_failing(self, job, start, code=1):
        """Run `job` once, which must fail with `code`; what it printed."""
        slot = "2026-12-22T10:00:00+00:00"
        arguments = ("system", "daemon", "run-job", job, "--slot", slot, "--json")
        done = self._run("-m", "heinzel", *arguments, HEINZEL_JOB_START=start)
        assert done.returncode == code, done.stdout + done.stderr
        return done.stdout

    def run(self, job, start):
        """Run `job` once; its result, the plugins that were loaded, and what it wrote to stderr."""
        environment = {"HEINZEL_JOB_START": start} if start is not None else {}
        slot = f"2026-12-22T10:00:00.{len(list(self.home.iterdir())):06}+00:00"
        (self.home / slot).touch()
        done = self._run("-m", "heinzel", "system", "daemon", "run-job", job, "--slot", slot, **environment)
        assert done.returncode == 0, done.stdout + done.stderr
        receipt = max(self.home.parent.glob("data/receipts/*.json"), key=lambda path: path.name)  # named by time
        result = json.loads(receipt.read_text())["result"]
        return result, sorted(mark.name for mark in self.marks.iterdir()), done.stderr


@pytest.fixture
def site(tmp_path):
    site = Site(tmp_path)
    site.install("own", jobs=JOBS)
    site.install("other")
    return site


def test_a_run_loads_the_jobs_own_plugin_and_the_others_when_it_asks(site):
    starts = site.starts()
    assert site.run("own:alone", None)[:2] == ("own", ["other", "own"])
    assert site.run("own:alone", starts["own:alone"])[:2] == ("own", ["own"])
    result, loaded, _ = site.run("own:counts", starts["own:counts"])
    assert {"other", "own"} <= set(result)
    assert loaded == ["other", "own"]
    # An import goes through discovery's source checks as in a full start, never around them.
    full = site.run("own:imports", None)[:2]
    assert full == ("SourceOnlyFinder", ["other", "own"])
    assert site.run("own:imports", starts["own:imports"])[:2] == full


def test_a_changed_installation_and_declared_needs_load_everything(site):
    start = site.starts()["own:alone"]
    site.install("other", version="1.1")
    assert site.run("own:alone", start)[:2] == ("own", ["other", "own"])
    site.install("other", requires=["Heinzel_Own>=1"])
    assert not any(job.startswith("own:") for job in site.starts())


def test_a_plugin_that_imports_another_as_it_loads_starts_again_in_full(site):
    site.install("own", jobs=JOBS, before="import heinzel_other\n")
    # Such an import is refused by the source checks of a declared source, so this one is an ordinary plugin.
    points = site.site / "heinzel_own-1.0.dist-info" / "entry_points.txt"
    points.write_text("[heinzel.modules]\nown = heinzel_own\n")
    start = site.starts()["own:alone"]
    result, loaded, errors = site.run("own:alone", start)
    assert (result, loaded) == ("own", ["other", "own"])
    assert errors.count("kernel.job.restarted") == 1


@pytest.fixture
def threaded(site):
    jobs = f"import importlib.util\nMARKS, PATIENCE = {str(site.marks)!r}, {scaled(5)!r}\n" + THREADS
    site.install("own", jobs=jobs)
    # Loaded before `other`, it keeps the loading thread busy once its mark is there.
    site.install("slow", jobs="import time\ntime.sleep(0.5)")
    (site.site / "heinzel_slow-1.0.dist-info" / "entry_points.txt").write_text(
        "[heinzel.modules]\naslow = heinzel_slow\n"
    )
    return site


@pytest.mark.parametrize("job", ["own:during", "own:crossing"])
def test_an_import_while_another_thread_loads_the_plugins_neither_waits_nor_skips_the_checks(threaded, job):
    (first, then), _, _ = threaded.run(job, threaded.starts()[job])
    assert first.startswith("ImportError: heinzel_other can't be imported now")
    assert then == "SourceOnlyFinder"


def test_asking_where_a_plugin_is_answers_as_in_a_full_start_and_loads_nothing(threaded):
    full, _, _ = threaded.run("own:locates", None)
    assert threaded.run("own:locates", threaded.starts()["own:locates"])[:2] == (full, ["own"])


def test_a_broken_plugin_says_why_its_import_fails(site):
    site.install("other", before="raise RuntimeError('no licence')\n")
    said = " ".join(site.run_failing("own:imports", site.starts()["own:imports"]).split())
    assert "heinzel_other could not be loaded: RuntimeError: no licence" in said


def test_a_real_run_that_used_up_its_time_ends_with_the_code_of_a_timeout(site):
    """The supervisor tells it from a crash by this code alone."""
    site.install("own", jobs=SLOW)
    said = site.run_failing("own:slow", site.starts()["own:slow"], code=EXIT_TIMED_OUT)
    assert "timed out after 0.2s" in " ".join(said.split())
