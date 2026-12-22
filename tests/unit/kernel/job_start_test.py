"""Which jobs may start with only their own plugin loaded: proved from what every plugin declares (ADR 0169)."""

import sys
import time
from types import SimpleNamespace

import pytest

from heinzel.kernel import Config, Kernel, Module, Origin
from heinzel.kernel._kernel import ModuleRecord
from heinzel.kernel._settings import Settings
from heinzel.modules.system.daemon._children import ProcessSpawner
from heinzel.services.core import _job_start as job_start
from heinzel.services.core._job_start import VARIABLE, JobStart, installed_plugins, job_starts
from heinzel.testing import scaled

pytestmark = pytest.mark.unit


class Service:
    """A service a plugin provides."""


def _plugin(name, *, service=None, needs=False, resident=False):
    module = Module(name, f"The {name} plugin.", **({"requires": ["mail:read"]} if needs else {}))
    if service is not None:
        module.service(service)

    @module.job(name="run", **({"resident": True} if resident else {"schedule": "@daily"}))
    def run() -> None:
        """Run."""

    return ModuleRecord(name, module, Origin(f"heinzel-{name}", "1.0", builtin=False))


@pytest.fixture
def installed(monkeypatch):
    """Install plugins: what each distribution requires, by name; returns the jobs that may start alone."""

    def starts(records, requires=None, errors=None, settings=None):
        needs = {f"heinzel-{r.qualname}": ["heinzel>=1"] for r in records} | (requires or {})
        entries = [
            SimpleNamespace(name=r.qualname, value=r.qualname, dist=SimpleNamespace(name=n, version="1.0"))
            for r in records
            for n in [r.origin.distribution]
        ]
        monkeypatch.setattr(job_start, "entry_points", lambda group: entries)
        monkeypatch.setattr(job_start, "requires", lambda name: needs.get(str(name), []))
        kernel = Kernel(settings or Settings(), records, errors, Config.empty())
        return {job.partition(":")[0] for job in job_starts(kernel)}

    return starts


def test_plugins_that_stand_alone_start_alone(installed):
    assert installed([_plugin("one", service=Service), _plugin("two")]) == {"one", "two"}


@pytest.mark.parametrize("needing", [{"needs": True}, {"resident": True}])
def test_a_declared_capability_or_a_resident_job_needs_a_full_start(installed, needing):
    assert installed([_plugin("one", **needing), _plugin("two")]) == {"two"}


@pytest.mark.parametrize(
    "requires",
    [
        {"heinzel-one": ["Heinzel_Two>=1"]},
        {"heinzel-one": ["library"], "library": ["heinzel-two; extra == 'x'"]},
    ],
)
def test_plugins_that_need_each_other_start_in_full(installed, requires):
    assert installed([_plugin("one"), _plugin("two"), _plugin("three")], requires) == {"three"}


def test_unreadable_needs_mean_a_full_start(installed):
    assert installed([_plugin("one"), _plugin("two")], {"heinzel-one": ["not a requirement!"]}) == {"two"}


def test_a_shared_service_type_or_a_load_error_means_a_full_start(installed):
    shared = [_plugin("one", service=Service), _plugin("two", service=Service), _plugin("three")]
    assert installed(shared) == {"three"}
    assert installed([_plugin("one"), _plugin("two")], errors={"one": "Skipped"}) == {"two"}


def test_an_ordinary_value_type_as_a_service_means_full_starts(installed):
    assert installed([_plugin("one", service=str), _plugin("two")]) == set()


def test_the_digest_follows_the_plugins_and_their_switches(installed):
    installed([_plugin("one")])
    one = installed_plugins(Settings())
    assert installed_plugins(Settings(disabled_modules=frozenset({"two"}))) != one
    installed([_plugin("one"), _plugin("two")])
    assert installed_plugins(Settings()) != one


def test_a_child_takes_the_word_once():
    start = JobStart("heinzel-one", "digest")
    environment = {VARIABLE: start.variable()}
    assert JobStart.taken(environment) == start
    assert environment == {}
    assert JobStart.taken(environment) is None
    assert JobStart.taken({VARIABLE: "{}"}) is None
    assert JobStart.taken({VARIABLE: "nonsense"}) is None


def test_only_the_child_of_such_a_job_is_told(tmp_path):
    out = tmp_path / "out"
    code = f"import os; open({str(out)!r}, 'a').write(os.environ.get({VARIABLE!r}, 'full') + '\\n')"
    start = JobStart("heinzel-one", "digest")
    spawn = ProcessSpawner(command=(sys.executable, "-c", code), starts={"one:run": start})
    for job in ("one:run", "two:run"):
        child = spawn(job, None)
        while child.poll() is None:
            time.sleep(scaled(0.01))
    assert out.read_text().splitlines() == [start.variable(), "full"]
