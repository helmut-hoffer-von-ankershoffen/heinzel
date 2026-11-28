"""Lets and the hook specification keep their published paths after the K1d move to `heinzel.spec._lets`."""

import pickle
import re
import runpy
import sys
from datetime import timedelta
from types import SimpleNamespace

import pytest

import heinzel
import heinzel.kernel
from heinzel.kernel import _lets as published
from heinzel.kernel import _spec as hooks
from heinzel.spec import _lets as home

pytestmark = pytest.mark.unit

LETS = ("OperationLet", "SettingsLet", "CatchUp", "JobLet", "ProviderLet", "RequirementLet")


def _noop() -> None:
    """A job or operation body."""


@pytest.mark.parametrize("name", LETS)
def test_moved_lets_keep_their_published_module_and_pickle_path(name):
    cls = getattr(home, name)
    assert getattr(published, name) is cls
    assert getattr(heinzel.kernel, name) is cls
    assert (cls.__module__, cls.__qualname__) == ("heinzel.kernel._lets", name)
    reference = f"cheinzel.kernel._lets\n{name}\np0\n.".encode()
    assert pickle.dumps(cls, protocol=0) == reference
    assert pickle.loads(reference) is cls  # noqa: S301 - fixed class reference in test


def test_the_hook_specification_keeps_its_published_module_and_markers():
    assert hooks.Spec is home.Spec
    assert (hooks.Spec.__module__, hooks.Spec.__qualname__) == ("heinzel.kernel._spec", "Spec")
    assert pickle.loads(b"cheinzel.kernel._spec\nSpec\np0\n.") is hooks.Spec  # noqa: S301 - fixed class reference
    assert hooks.hookimpl is home.hookimpl
    assert hooks.hookspec is home.hookspec
    assert hooks.PROJECT_NAME == "heinzel"
    assert hooks.Let is published.Let


def test_old_import_paths_resolve_to_the_same_objects():
    for name in ("schedule_problem", "host_of", "settings_parameters", "NAME_PATTERN", "CRON_ALIASES", "AUDIENCES"):
        assert getattr(published, name) is getattr(home, name)
    assert published.Requirement is home.Requirement
    assert published._CRON_FIELD is home.CRON_FIELD
    assert published._HOST_NAME is home.HOST_NAME
    for function in (home.schedule_problem, home.host_of, home.settings_parameters):
        assert function.__module__ == "heinzel.kernel._lets"
    assert heinzel.OperationLet is published.OperationLet


def test_built_lets_round_trip_through_pickle():
    catch_up = published.CatchUp.ALL
    assert pickle.loads(pickle.dumps(catch_up)) is catch_up  # noqa: S301 - own object
    requirement = published.RequirementLet(name="docs", requirement=published.Requirement.parse("documents:read"))
    assert pickle.loads(pickle.dumps(requirement)) == requirement  # noqa: S301 - own object


def test_patched_checks_on_the_published_path_reach_the_moved_lets(monkeypatch):
    monkeypatch.setattr(published, "schedule_problem", lambda schedule: f"refused {schedule}")
    with pytest.raises(ValueError, match="refused @daily"):
        published.JobLet(name="nightly", func=_noop, summary="Nightly.", schedule="@daily")
    monkeypatch.setattr(published, "NAME_PATTERN", re.compile(r"^only$"))
    with pytest.raises(ValueError, match=r"must match \^only\$"):
        published.JobLet(name="nightly", func=_noop, summary="Nightly.", every=timedelta(minutes=5))
    monkeypatch.setattr(published, "AUDIENCES", frozenset({"expert"}))
    with pytest.raises(ValueError, match="use one of expert"):
        published.OperationLet(name="look", func=_noop, summary="Look.", audience="everyday")
    monkeypatch.setattr(published, "host_of", lambda _host: None)
    with pytest.raises(ValueError, match="hosts must be host names"):
        published.ProviderLet(
            name="acme:tracker",
            adapter="acme",
            capability="tracker",
            modes=frozenset({"read"}),
            hosts=("api.example.com",),
            factory=_noop,
        )


def test_patched_cron_aliases_on_the_published_path_reach_the_schedule_check(monkeypatch):
    assert published.schedule_problem("@daily") is None
    monkeypatch.setattr(published, "CRON_ALIASES", frozenset({"@weekly"}))
    assert published.schedule_problem("@daily") == (
        "schedule '@daily' must be five cron fields (minute hour day month weekday) or one of @weekly"
    )


def test_a_resident_generation_keeps_its_let_classes(monkeypatch):
    monkeypatch.delitem(sys.modules, published.__name__)
    monkeypatch.delitem(sys.modules, hooks.__name__)
    generation = runpy.run_path(home.__file__)  # an independent generation, as an older wheel would have built it
    assert generation["JobLet"] is not home.JobLet
    monkeypatch.setitem(sys.modules, published.__name__, SimpleNamespace(**{n: generation[n] for n in LETS}))
    monkeypatch.setitem(sys.modules, hooks.__name__, SimpleNamespace(Spec=generation["Spec"]))
    fresh = runpy.run_path(home.__file__)
    for name in LETS:
        assert fresh[name] is generation[name]
    assert fresh["Spec"] is generation["Spec"]


def test_patched_capability_names_on_the_published_path_reach_served_modes(monkeypatch):
    assert published.served_modes is home.served_modes
    assert home.served_modes.__module__ == "heinzel.kernel._lets"
    assert published.served_modes("tracker", ["read"], "acme") == frozenset({"read"})
    monkeypatch.setattr(published, "NO_ADAPTER", "acme")
    with pytest.raises(ValueError, match="'acme' is reserved"):
        published.served_modes("tracker", ["read"], "acme")
    monkeypatch.setattr(published, "CAPABILITIES", {})
    with pytest.raises(ValueError, match="Unknown capability 'tracker'"):
        published.served_modes("tracker", ["read"], "other")
