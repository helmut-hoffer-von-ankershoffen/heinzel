import base64
import errno
import io
import json
import multiprocessing
import os
import subprocess
import sys
import time
import types
import urllib.error
from contextlib import contextmanager

import pytest
from packaging.utils import canonicalize_name
from rich.console import Console

from heinzel import HeinzelError, Kernel, Module, ModuleRecord, Progress, Settings, Status, Theme, __version__
from heinzel.heads.cli._progress import ConsoleProgress
from heinzel.kernel import DEFAULT_THEME, HeadRefresh, Installation, Origin, WebHeadRefresh
from heinzel.kernel._logging import record_fields
from heinzel.modules.system import doctor
from heinzel.modules.system.plugin import _change_guards, _receipts, _service, _sources
from heinzel.modules.system.plugin._follow import _last_events
from heinzel.modules.system.plugin._models import PluginCandidate, PluginInfo, PluginSettings
from heinzel.modules.system.plugin._receipts import PluginReceipts
from heinzel.modules.system.plugin._service import PluginService, distributions_in_spec
from heinzel.testing import process_hang, scaled
from tests._git import TEMPLATE

pytestmark = pytest.mark.unit

PYTHON = ""


@pytest.fixture(autouse=True)
def isolated_python(tmp_path, monkeypatch):
    base = tmp_path / "base-python"
    assert base.parent.resolve() == tmp_path.resolve()
    assert not base.exists()
    assert not base.is_symlink()
    base.write_text("#!/bin/sh\nexit 0\n")
    assert base.resolve().is_relative_to(tmp_path.resolve())
    assert not base.samefile(sys.executable)
    assert not base.samefile(sys._base_executable)
    base.chmod(0o700)
    monkeypatch.setitem(globals(), "PYTHON", str(base))


RECEIPT = """
[tool]
requirements = [
    { name = "heinzel", git = "https://github.com/org/heinzel?tag=v0.1.0" },
    { name = "heinzel-old", git = "https://github.com/org/heinzel-old" },
]
"""


@pytest.mark.parametrize(
    ("spec", "expected"),
    [
        ("git+https://github.com/org/heinzel-x@v1.0.0", {"heinzel-x"}),
        ("git+https://github.com/org/heinzel-x.git", {"heinzel-x"}),
        ("heinzel-x>=1", {"heinzel-x"}),
        ("/path/to/heinzel_x", {"heinzel-x"}),
    ],
)
def test_distributions_in_spec(spec, expected):
    assert expected <= distributions_in_spec(spec)


@pytest.fixture
def tool_env(tmp_path):
    prefix = tmp_path / "tools" / "heinzel"
    (prefix / "bin").mkdir(parents=True)
    (prefix / "bin" / "hz").write_text("fixture", encoding="utf-8")
    (prefix / "bin" / "python").symlink_to(PYTHON)
    entrypoints = tmp_path / "entrypoints"
    entrypoints.mkdir()
    shim = entrypoints / "hz"
    shim.symlink_to(prefix / "bin" / "hz")
    (prefix / "uv-receipt.toml").write_text(
        RECEIPT + f"entrypoints = [{{ name = 'hz', install-path = {str(shim)!r} }}]\n", encoding="utf-8"
    )
    metadata = prefix / "lib/python3.12/site-packages/heinzel-0.1.0.dist-info"
    metadata.mkdir(parents=True)
    (metadata / "METADATA").write_text("Metadata-Version: 2.1\nName: heinzel\nVersion: 0.1.0\n")
    return prefix


def service_for(make_kernel, prefix, runner=None, kernel=None, settings=None):
    """A plugin service whose kernel has one installed plugin, heinzel-old."""
    installation = Installation(Progress(), prefix=prefix, uv="uv", **({"runner": runner} if runner else {}))
    if kernel is None:
        old = ModuleRecord("old", Module("old", "An old plugin."), Origin("heinzel-old", "1.0.0", builtin=False))
        kernel = Kernel(make_kernel().settings, [old])
    configured = settings or PluginSettings(github_token=None, catalog_sources=[])

    @contextmanager
    def mutation(checkpoint, _identity):
        scope = types.SimpleNamespace(
            checkpoint_matched=checkpoint(),
            capture=object,
            record_added=lambda *_: None,
            verified_complete=lambda _generation: None,
            request=lambda _plan: None,
            abort_unchanged=lambda: None,
        )
        yield scope

    # Unit collaborator: actual source/receipt/lifecycle enforcement has separate integration coverage.
    installation.verify_installed_requirements = lambda *_args, **_kwargs: {}  # type: ignore[method-assign]
    installation.remove_transient_tool_constraint = (  # type: ignore[method-assign]
        lambda **_kwargs: installation.startup_fingerprint()
    )
    service = PluginService(
        kernel, installation, configured, lifecycle=types.SimpleNamespace(mutation=mutation, busy=lambda: False)
    )
    service.github_api = lambda path: _sources.get_json(f"https://api.github.com/{path}", configured.github_token, 10)
    return service


def test_installed_plugins_keep_repository_visibility_from_install_history(make_kernel, tmp_path):
    service = service_for(make_kernel, tmp_path)
    service._record("add", "heinzel-old", private_repository=True)

    assert service.installed()[0].private_repository is True

    service._record("remove", "heinzel-old")
    assert service.installed()[0].private_repository is None


def test_a_plugin_whose_module_name_is_taken_is_listed_with_the_reason(make_kernel, tmp_path):
    taken = [
        ModuleRecord(name, Module(name, "A module."), Origin(distribution, "1.0.0", builtin=distribution == "heinzel"))
        for name, distribution in (("org", "heinzel"), ("org", "heinzel-acme"))
    ]
    kernel = Kernel(make_kernel().settings, taken)
    [plugin] = service_for(make_kernel, tmp_path, kernel=kernel).installed()
    assert (plugin.distribution, plugin.modules) == ("heinzel-acme", [])
    assert plugin.error is not None
    assert "must rename its module" in plugin.error
    [check] = [check for check in doctor.core(kernel) if check.name == "plugin heinzel-acme"]
    assert (check.status, check.detail) == (Status.DEGRADED, plugin.error)
    assert check.fix == "Update, reinstall or remove the plugin heinzel-acme"


def test_fresh_inventory_is_explicit_and_does_not_recurse_or_change_loaded_modules(make_kernel, tmp_path, monkeypatch):
    service = service_for(make_kernel, tmp_path)
    cached = service.installed()[0]
    calls = []

    def fresh(*args):
        calls.append(args)
        return json.dumps([cached.model_dump(mode="json") | {"version": "2.0.0"}])

    monkeypatch.setattr(service._installation, "hz", fresh)
    assert service.installed()[0].version == "1.0.0"
    assert calls == []
    assert service.installed(fresh=True)[0].version == "2.0.0"
    assert calls == [("system", "plugin", "list", "--json")]
    assert service.installed()[0].version == "1.0.0"


def test_pending_lists_the_installed_entry_points_once(make_kernel, tmp_path, monkeypatch):
    service = service_for(make_kernel, tmp_path)
    service.distributions = None
    listed = []
    real = _service.entry_points
    monkeypatch.setattr(_service, "entry_points", lambda **kwargs: listed.append(kwargs) or real(**kwargs))
    service.pending()
    assert len(listed) == 1
    monkeypatch.setitem(service._kernel.errors, "broken", "No module named 'broken'")
    assert service._errors_by_distribution() == {"broken": "No module named 'broken'"}
    assert len(listed) == 2


def test_pending_compares_in_process_and_asks_a_fresh_interpreter_only_for_a_new_difference(
    make_kernel, tmp_path, monkeypatch
):
    service = service_for(make_kernel, tmp_path)
    loaded = service.installed()[0]
    name = canonicalize_name(loaded.distribution)
    asked = []

    def hz(*args):
        asked.append(args)
        return json.dumps([loaded.model_dump(mode="json") | {"distribution": "heinzel-newcomer", "themes": ["dawn"]}])

    monkeypatch.setattr(service._installation, "hz", hz)
    same = types.SimpleNamespace(name=loaded.distribution, version=loaded.version)
    service.distributions = {name: same}
    assert service.pending().changes == []
    assert asked == []  # nothing differs: no subprocess

    service.distributions = {
        name: types.SimpleNamespace(name=loaded.distribution, version="9.9.9"),
        "heinzel-newcomer": types.SimpleNamespace(name="heinzel-newcomer", version="0.1.0"),
    }
    pending = service.pending()
    assert pending.restart_required is True
    assert {(c.distribution, c.change) for c in pending.changes} == {
        (loaded.distribution, "updated"),
        ("heinzel-newcomer", "installed"),
    }
    assert next(c for c in pending.changes if c.change == "installed").themes == ["dawn"]
    service.pending()
    assert len(asked) == 1  # the same difference is not asked about again

    service.distributions = {}
    assert [(c.distribution, c.change) for c in service.pending().changes] == [(loaded.distribution, "removed")]


@pytest.mark.parametrize("action", ["add", "develop"])
def test_replacing_a_source_without_visibility_does_not_inherit_its_private_badge(make_kernel, tmp_path, action):
    service = service_for(make_kernel, tmp_path)
    service._record("add", "heinzel-old", private_repository=True)
    service._record(action, "heinzel-old")
    assert service.installed()[0].private_repository is None


@pytest.mark.parametrize(
    ("name", "url", "expected"),
    [
        ("clock", f"{_service.REPOSITORY}/tree/main/plugins/heinzel-clock", True),
        ("extra", f"{_service.REPOSITORY}.git", True),
        ("clock", f"{_service.REPOSITORY}-contrib", False),
        ("clock", f"{_service.REPOSITORY}-fork", False),
        ("clock", "https://github.com/another-owner/heinzel", False),
        ("clock", "https://github.com.evil.example/helmut-hoffer-von-ankershoffen/heinzel", False),
        ("clock", "https://github.com:8443/helmut-hoffer-von-ankershoffen/heinzel", False),
        ("acme", "https://github.com/someone/heinzel-studio", False),
        ("clock", None, False),
    ],
)
def test_installed_first_party_classification_uses_exact_repository_not_reserved_name(
    make_kernel, tmp_path, name, url, expected
):
    class Dist:
        version = "1.0.0"
        metadata = types.MappingProxyType({})

        def read_text(self, _filename):
            return json.dumps({"url": url, "vcs_info": {"commit_id": "abc"}}) if url else None

    distribution = f"heinzel-{name}"
    record = ModuleRecord(name, Module(name, "An installed plugin."), Origin(distribution, "1.0.0", builtin=False))
    service = service_for(make_kernel, tmp_path, kernel=Kernel(make_kernel().settings, [record]))
    Dist.name = distribution
    service.distributions = {distribution: Dist()}
    assert service.installed()[0].first_party is expected


@pytest.mark.parametrize(
    ("url", "source"),
    [
        ("file:///srv/example", "/srv/example#subdirectory=plugins/heinzel-clock (commit 0123456)"),
        (
            "https://github.com/acme-example/fork",
            "https://github.com/acme-example/fork#subdirectory=plugins/heinzel-clock (commit 0123456)",
        ),
    ],
    ids=["local", "fork"],
)
def test_a_local_or_fork_install_is_not_first_party_whatever_its_metadata_says(make_kernel, tmp_path, url, source):
    class Dist:
        name = "heinzel-clock"
        version = "1.0.0"
        metadata = types.MappingProxyType({})

        def read_text(self, _filename):
            vcs = {"commit_id": "0123456789abcdef"}
            return json.dumps({"url": url, "vcs_info": vcs, "subdirectory": "plugins/heinzel-clock"})

    origin = Origin("heinzel-clock", "1.0.0", builtin=False, url=_service.REPOSITORY)
    record = ModuleRecord("clock", Module("clock", "A clock."), origin)
    service = service_for(make_kernel, tmp_path, kernel=Kernel(make_kernel().settings, [record]))
    service.distributions = {"heinzel-clock": Dist()}
    [plugin] = service.installed()
    assert (plugin.installed_from, plugin.homepage, plugin.first_party) == (source, _service.REPOSITORY, False)
    from heinzel.modules.system.plugin._render import render_list

    console = Console(record=True, width=300, file=io.StringIO())
    console.print(render_list([plugin]))
    shown = console.export_text()
    assert ("/srv/example" if url.startswith("file:") else "acme-example/fork") in shown
    assert "first-party" not in shown


def test_adding_a_new_plugin_changes_requirements_without_refreshing_every_dependency(make_kernel, tool_env):
    assert service_for(make_kernel, tool_env).add_command("git+https://github.com/org/heinzel-new@v1.0.0") == [
        "uv", "tool", "install", "--python", PYTHON,
        "heinzel @ git+https://github.com/org/heinzel@v0.1.0",
        "--with", "heinzel-old @ git+https://github.com/org/heinzel-old",
        "--with", "git+https://github.com/org/heinzel-new@v1.0.0",
    ]  # fmt: skip


def test_add_replaces_older_copy_of_same_plugin(make_kernel, tool_env):
    command = service_for(make_kernel, tool_env).add_command("git+https://github.com/org/heinzel-old@v2.0.0")
    assert command.count("--with") == 1
    assert command[-1] == "git+https://github.com/org/heinzel-old@v2.0.0"
    assert "--reinstall" in command


def test_replacing_a_developed_plugin_still_rebuilds_the_same_source(make_kernel, tool_env, tmp_path):
    source = f"heinzel-old @ {(tmp_path / 'checkout').as_uri()}"
    service = service_for(make_kernel, tool_env)
    service._installation.requirements = lambda: ["heinzel", source]
    assert "--reinstall" in service.add_command(source)


def test_outside_tool_env_uses_uv_pip(make_kernel, tmp_path):
    service = service_for(make_kernel, tmp_path)
    assert service.add_command("./plugin") == ["uv", "pip", "install", "--python", sys.executable, "./plugin"]
    assert service.remove_command("heinzel-old") == [
        "uv", "pip", "uninstall", "--python", sys.executable, "heinzel-old",
    ]  # fmt: skip


def test_remove_in_tool_env_drops_plugin(make_kernel, tool_env):
    command = service_for(make_kernel, tool_env).remove_command("heinzel_old")
    assert "--with" not in command
    assert command[-1] == "heinzel @ git+https://github.com/org/heinzel@v0.1.0"


def test_remove_unknown_plugin_fails(make_kernel, tool_env):
    with pytest.raises(HeinzelError, match=r"'nope' is not an installed plugin\. Installed plugins: heinzel-old"):
        service_for(make_kernel, tool_env).remove_command("nope")


def test_remove_never_touches_non_plugin_distributions(make_kernel, tmp_path):
    with pytest.raises(HeinzelError, match="'pydantic' is not an installed plugin"):
        service_for(make_kernel, tmp_path).remove_command("pydantic")


def test_refuses_to_remove_heinzel_itself(make_kernel, tool_env):
    with pytest.raises(HeinzelError, match="Heinzelmännchen itself"):
        service_for(make_kernel, tool_env).remove_command("heinzel")


def test_failed_add_reports_uv_output(make_kernel, tmp_path):
    def runner(command, environment=None):
        return subprocess.CompletedProcess(command, 1, stdout="", stderr="uv says no")

    service = service_for(make_kernel, tmp_path, runner)
    service.pypi = lambda url: pypi_project("heinzel-x", "1.0.0")
    with pytest.raises(HeinzelError, match=r"Failed to add plugin 'heinzel-x'\.\nuv says no"):
        service.add("heinzel-x", confirm=True)
    assert service.history() == []  # nothing recorded that didn't happen


def test_installed_groups_modules_by_distribution(make_kernel, tmp_path):
    kernel = make_kernel(builtins=True, x=Module("x", "x"), x__y=Module("y", "y"))
    [plugin] = service_for(make_kernel, tmp_path, kernel=kernel).installed()
    assert (plugin.distribution, plugin.version, plugin.modules) == ("heinzel-test", "9.9.9", ["x", "x.y"])


def test_new_pins_the_template_and_passes_answers(make_kernel, tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(
        "subprocess.run",
        lambda command, check, env: calls.append((command, env)) or subprocess.CompletedProcess(command, 0),
    )
    monkeypatch.setenv("HZ_CREDENTIAL_EXAMPLE_API_TOKEN", "not-for-copier")
    service = service_for(make_kernel, tmp_path)
    assert service.new(tmp_path / "p", data=["plugin_name=crm"], ref="v1.2.3") == tmp_path / "p"
    [(command, env)] = calls
    assert command == [
        "uv", "tool", "run", "copier", "copy", "--vcs-ref", "v1.2.3",
        "--data", "layout=standalone", "--data", "preset=minimal", "--data", "plugin_name=crm",
        "gh:helmut-hoffer-von-ankershoffen/heinzel", str(tmp_path / "p"),
    ]  # fmt: skip
    assert "HZ_CREDENTIAL_EXAMPLE_API_TOKEN" not in env  # copier never needs a module's credentials
    assert env["PATH"] == os.environ["PATH"]


def test_new_can_scaffold_a_collection_for_an_unattended_agent(make_kernel, tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(
        "subprocess.run",
        lambda command, check, env: calls.append(command) or subprocess.CompletedProcess(command, 0),
    )
    service_for(make_kernel, tmp_path).new(tmp_path / "p", defaults=True, layout="collection", preset="contributions")
    [command] = calls
    assert "--defaults" in command
    assert "layout=collection" in command
    assert "preset=contributions" in command
    assert "git" not in command


def test_new_reports_copier_failures(make_kernel, tmp_path, monkeypatch):
    monkeypatch.setattr("subprocess.run", lambda command, check, env: subprocess.CompletedProcess(command, 1))
    with pytest.raises(HeinzelError, match="Failed to scaffold"):
        service_for(make_kernel, tmp_path).new(tmp_path / "p")


def test_collection_governance_stays_in_the_parent_repository(make_kernel, tmp_path):
    with pytest.raises(HeinzelError, match="reuse repository governance"):
        service_for(make_kernel, tmp_path).new(tmp_path / "p", layout="collection", preset="governed")
    assert not (tmp_path / "p").exists()


def test_short_names_resolve_only_through_catalog_metadata(make_kernel, tmp_path, github):
    github.answer = {"items": [repository("heinzel-unforeseen", 1)]}
    service = service_for(make_kernel, tmp_path)
    catalog = service.github_api
    service.github_api = lambda path: (
        catalog(path) if "search/" in path or "/contents/" in path else raising(OSError("offline"))(path)
    )
    # Catalog membership selects a source, independent of the core checkout or core version.
    candidate = service.candidate("unforeseen")
    assert candidate.requirement.startswith("heinzel-unforeseen @ git+https://github.com/someone/heinzel-unforeseen")
    assert candidate.source == "git"
    assert not candidate.first_party


def test_explicit_package_names_do_not_need_catalog_discovery(make_kernel, tmp_path, github):
    github.answer = AssertionError("Catalog was contacted for an explicit package requirement")
    service = service_for(make_kernel, tmp_path)
    service.pypi = lambda url: pypi_project("heinzel-unforeseen", "4.2.0")
    assert service.candidate("heinzel-unforeseen").requirement == "heinzel-unforeseen==4.2.0"
    assert not github.requests


@pytest.fixture(autouse=True)
def _fresh_contrib_cache():
    _service._CATALOG_CACHE.clear()


def repository(name, stars, **extra):
    """A repository as GitHub's search API returns it."""
    url = f"https://github.com/someone/{name}"
    return {
        "name": name,
        "full_name": f"someone/{name}",
        "description": f"The {name} plugin.",
        "html_url": url,
        "stargazers_count": stars,
        **extra,
    }


class FakeGitHub:
    """Stands in for GitHub's search API: records each request and answers with `answer`, or raises it."""

    def __init__(self) -> None:
        self.answer: object = {"items": []}
        self.requests: list[tuple[str, str | None, float]] = []

    def get_json(self, url, token, timeout):
        self.requests.append((url, token.get_secret_value() if token else None, timeout))
        if isinstance(self.answer, Exception):
            raise self.answer
        if "/contents/plugins" in url:
            return []
        if "/contents/pyproject.toml" in url:
            name = url.split("/repos/")[1].split("/")[1]
            return plugin_project(name)
        return self.answer


@pytest.fixture
def github(monkeypatch):
    fake = FakeGitHub()
    monkeypatch.setattr(_sources, "get_json", fake.get_json)
    for name in ("GH_TOKEN", "GITHUB_TOKEN", "HZ_SYSTEM_PLUGIN__GITHUB_TOKEN"):
        monkeypatch.delenv(name, raising=False)
    return fake


def test_search_lists_metadata_plugins_by_stars(make_kernel, tmp_path, github):
    github.answer = {"items": [repository("heinzel-few", 1), repository("heinzel-many", 50)]}
    result = service_for(make_kernel, tmp_path).search()
    assert [(p.name, p.source, p.community, p.stars) for p in result.plugins] == [
        ("heinzel-many", "github", True, 50),
        ("heinzel-few", "github", True, 1),
    ]
    assert result.warnings == []


class Clock:
    """A clock the test sets: the cache never sleeps."""

    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def searching_service(make_kernel, tmp_path, github):
    github.answer = {"items": [repository("heinzel-new", 2)]}
    service = service_for(make_kernel, tmp_path)
    service._clock = Clock()
    return service


def searches(github):
    return [r for r in github.requests if "/search/repositories" in r[0]]


def test_discover_is_kept_for_a_minute_then_asked_again(make_kernel, tmp_path, github):
    service = searching_service(make_kernel, tmp_path, github)
    first = service.search()
    service._clock.now += 59.9
    assert service.search().plugins == first.plugins
    assert len(searches(github)) == 1
    service._clock.now += 0.2
    service.search()
    assert len(searches(github)) == 2


def test_discover_is_kept_per_words(make_kernel, tmp_path, github):
    service = searching_service(make_kernel, tmp_path, github)
    service.search()
    service.search("new")
    assert len(searches(github)) == 2


def test_a_plugin_change_forgets_discover_and_refresh_bypasses_it(make_kernel, tmp_path, github):
    service = searching_service(make_kernel, tmp_path, github)
    service.search()
    service.search(refresh=True)
    assert len(searches(github)) == 2
    with service._mutation():
        pass
    service.search()
    assert len(searches(github)) == 3


def test_a_kept_discover_shows_what_is_installed_now(make_kernel, tmp_path, github):
    github.answer = {"items": [repository("heinzel-old", 2)]}
    service = service_for(make_kernel, tmp_path)
    service._clock = Clock()
    assert [p.installed for p in service.search().plugins] == [True]
    service.installed = lambda **_kw: []
    assert [p.installed for p in service.search().plugins] == [False]
    assert len(searches(github)) == 1


def test_a_discover_with_warnings_is_not_kept(make_kernel, tmp_path, github):
    github.answer = OSError("rate limited")
    service = service_for(make_kernel, tmp_path)
    service._clock = Clock()
    assert service.search().warnings
    service.search()
    assert len(searches(github)) == 2


def test_discover_cache_events_are_debug_hits_and_misses(make_kernel, tmp_path, github, caplog):
    service = searching_service(make_kernel, tmp_path, github)
    with caplog.at_level("DEBUG", logger="heinzel.plugin"):
        service.search()
        service.search()
        service.search(refresh=True)
    events = [
        (r.event, r.outcome, r.levelname) for r in caplog.records if getattr(r, "event", "") == "plugin.search.cache"
    ]
    assert events == [("plugin.search.cache", o, "DEBUG") for o in ("miss", "hit", "refresh")]


def test_search_tells_how_to_install_a_new_plugin(make_kernel, tmp_path, github):
    github.answer = {"items": [repository("heinzel-unforeseen", 3)]}
    [plugin] = service_for(make_kernel, tmp_path).search().plugins
    assert (plugin.short_name, plugin.install_spec) == (
        "unforeseen",
        "heinzel-unforeseen @ git+https://github.com/someone/heinzel-unforeseen",
    )


def test_search_marks_installed_plugins(make_kernel, tmp_path, github):
    github.answer = {"items": [repository("heinzel-old", 3), repository("heinzel-new", 2)]}
    assert {p.name: p.installed for p in service_for(make_kernel, tmp_path).search().plugins} == {
        "heinzel-old": True,
        "heinzel-new": False,
    }


def test_search_skips_archived_repositories(make_kernel, tmp_path, github):
    github.answer = {"items": [repository("heinzel-live", 99), repository("heinzel-gone", 9, archived=True)]}
    assert [p.name for p in service_for(make_kernel, tmp_path).search().plugins] == ["heinzel-live"]


def test_search_filters_metadata_and_passes_text_to_github(make_kernel, tmp_path, github):
    github.answer = {"items": [repository("heinzel-invoicing", 1)]}
    service = service_for(make_kernel, tmp_path)
    assert service.search("TIME team").plugins == []
    assert [p.name for p in service.search("invoicing").plugins] == ["heinzel-invoicing"]
    url, token, timeout = next(r for r in reversed(github.requests) if "/search/" in r[0])
    assert url.startswith("https://api.github.com/search/repositories?q=topic%3Aheinzel-plugin+invoicing&")
    assert (token, timeout) == (None, 10)


@pytest.mark.parametrize("variable", ["GH_TOKEN", "GITHUB_TOKEN", "HZ_SYSTEM_PLUGIN__GITHUB_TOKEN"])
def test_search_sends_a_github_token_from_the_environment(make_kernel, tmp_path, github, monkeypatch, variable):
    monkeypatch.setenv(variable, "t0ken")
    settings = make_kernel(builtins=True).resolve(PluginSettings)
    service_for(make_kernel, tmp_path, settings=settings).search()
    assert github.requests[-1][1] == "t0ken"


@pytest.mark.parametrize(
    ("answer", "reason"),
    [
        (urllib.error.URLError("no route to host"), "no route to host"),
        (TimeoutError("timed out"), "timed out"),
        ({"message": "API rate limit exceeded"}, "'items'"),
        ({"items": "nope"}, "expected a list of repositories, got str"),
    ],
)
def test_search_reports_topic_outages(make_kernel, tmp_path, github, answer, reason):
    github.answer = answer
    result = service_for(make_kernel, tmp_path).search()
    assert result.plugins == []
    assert result.warnings == ["Topic search is unavailable; showing configured catalogs and cached metadata."]


def test_a_ref_with_slashes_or_a_subdirectory_still_names_the_plugin_it_replaces(make_kernel, tool_env):
    assert distributions_in_spec("git+https://github.com/org/heinzel-foo@feat/x") == {"heinzel-foo"}
    monorepo = "git+https://github.com/org/mono@feat/x#subdirectory=plugins/heinzel-old"
    assert distributions_in_spec(monorepo) == {"heinzel-old"}
    command = service_for(make_kernel, tool_env).add_command(monorepo)
    assert command.count("--with") == 1  # the older heinzel-old is replaced, not listed twice
    assert command[-1] == monorepo


# What `add` shows before installing, and what it installs once confirmed (ADR 0047).


def pypi_project(name, *versions, author="Ada Example", yanked=()):
    """PyPI's JSON API answer for a project with `versions`, the last one latest."""
    return {
        "info": {"name": name, "version": versions[-1], "summary": f"The {name} plugin.", "author": author},
        "releases": {v: [{"yanked": v in yanked}] for v in versions},
    }


class FakeGitHubApi:
    """The GitHub API as `gh api` would answer for one repository, by path."""

    def __init__(self, *, private=False, name="heinzel-crm", version="1.2.0", subdirectory=None):
        pyproject = f'[project]\nname = "{name}"\nversion = "{version}"\ndescription = "CRM notes."\n'
        pyproject += 'authors = [{ name = "Ada Example" }]\n'
        pyproject += '[project.entry-points."heinzel.modules"]\ncrm = "crm"\n'
        content = {"type": "file", "content": base64.b64encode(pyproject.encode()).decode()}
        where = f"{subdirectory}/pyproject.toml" if subdirectory else "pyproject.toml"
        base = "repos/acme-example/heinzel-crm"
        self.answers = {
            base: {
                "default_branch": "main",
                "private": private,
                "owner": {"login": "acme-example"},
                "html_url": "https://github.com/acme-example/heinzel-crm",
                "description": "A CRM.",
            },
            f"{base}/commits/main": {"sha": "a" * 40},
            f"{base}/commits/v1.2.0": {"sha": "b" * 40},
            f"{base}/contents/{where}?ref={'a' * 40}": content,
            f"{base}/contents/{where}?ref={'b' * 40}": content,
        }
        self.paths: list[str] = []

    def __call__(self, path):
        self.paths.append(path)
        if path not in self.answers:
            msg = f"HTTP 404: Not Found ({path})"
            raise LookupError(msg)
        return self.answers[path]


def installing(make_kernel, prefix, monkeypatch, gh=None, identity=("1.1.0", None)):
    """A service whose uv runs are recorded and whose fresh interpreter recognizes the installed fixture plugin."""
    runs = []
    version, revision = identity

    def runner(command, environment=None):
        runs.append((command, environment))
        return subprocess.CompletedProcess(command, 0, stdout="", stderr="")

    monkeypatch.setattr(_sources.shutil, "which", lambda name: gh if name == "gh" else None)
    service = service_for(make_kernel, prefix, runner)
    monkeypatch.setattr(
        service._installation,
        "hz",
        lambda *args: (
            json.dumps(
                [
                    {
                        "distribution": "heinzel-crm",
                        "version": version,
                        "revision": revision,
                        "source_kind": "git" if revision else "pypi",
                        "source_url": f"https://github.com/acme-example/heinzel-crm/tree/{revision}"
                        if revision
                        else None,
                        "modules": ["crm"],
                        "name": "crm",
                    }
                ]
            )
            if args[:3] == ("system", "plugin", "list")
            # The fresh `hz` of the bind step (ADR 0145): no playbook recommends a connector here.
            else json.dumps({"bindings": [], "message": ""})
            if args[:3] == ("system", "plugin", "bind")
            else "[]"
        ),
    )
    # Fixture-only host inventory follows its mocked package-manager state; production never forks here.
    monkeypatch.setattr(
        service,
        "_host_list",
        lambda **_kwargs: [
            PluginInfo.model_validate(item)
            for item in json.loads(service._installation.hz("system", "plugin", "list", "--json"))
        ],
    )
    return service, runs


def raising(exc):
    def get(url):
        raise exc

    return get


def test_without_confirm_add_installs_nothing_and_shows_a_pinned_pypi_release(make_kernel, tool_env, monkeypatch):
    service, runs = installing(make_kernel, tool_env, monkeypatch)
    service.pypi = lambda url: pypi_project("heinzel-crm", "1.0.0", "1.1.0", "2.0.0", yanked={"2.0.0"})
    change = service.add("heinzel-crm>=1,<3")
    assert (change.done, change.restart_required, runs) == (False, False, [])
    candidate = change.candidate
    assert (candidate.requirement, candidate.version) == ("heinzel-crm==1.1.0", "1.1.0")
    assert (candidate.publisher, candidate.source, candidate.first_party) == ("Ada Example", "pypi", False)
    assert candidate.url == "https://pypi.org/project/heinzel-crm/"
    assert change.operation_id is not None
    assert change.next == [f"hz system plugin add heinzel-crm==1.1.0 --confirm --operation-id {change.operation_id}"]
    assert service.history() == []


def test_a_specifier_no_release_matches_is_refused(make_kernel, tool_env, monkeypatch):
    service, _ = installing(make_kernel, tool_env, monkeypatch)
    service.pypi = lambda url: pypi_project("heinzel-crm", "1.0.0")
    with pytest.raises(HeinzelError, match="No release of heinzel-crm on PyPI matches >=2"):
        service.candidate("heinzel-crm>=2")


def test_confirmed_add_installs_exactly_what_was_shown_and_records_it(make_kernel, tool_env, monkeypatch):
    service, runs = installing(make_kernel, tool_env, monkeypatch)
    service.pypi = lambda url: pypi_project("heinzel-crm", "1.1.0")
    change = service.add("heinzel-crm", confirm=True)
    assert (change.done, change.restart_required, change.action) == (True, True, "add")
    [(command, environment)] = runs
    assert command[command.index("heinzel-crm==1.1.0") - 1 : command.index("heinzel-crm==1.1.0") + 1] == [
        "--with",
        "heinzel-crm==1.1.0",
    ]
    assert "--constraints" in command
    assert environment == {
        "UV_TOOL_DIR": str(tool_env.parent),
        "UV_TOOL_BIN_DIR": str(tool_env.parent.parent / "entrypoints"),
    }
    [event] = service.history()
    assert (event.action, event.distribution, event.requirement, event.source, event.version, event.publisher) == (
        "add",
        "heinzel-crm",
        "heinzel-crm==1.1.0",
        "pypi",
        "1.1.0",
        "Ada Example",
    )


@pytest.mark.parametrize("receipted", [False, True])
def test_uv_success_without_the_requested_plugin_is_not_a_successful_add(make_kernel, tool_env, monkeypatch, receipted):
    service, runs = installing(make_kernel, tool_env, monkeypatch)
    service.pypi = lambda _url: pypi_project("heinzel-crm", "1.1.0")
    monkeypatch.setattr(service._installation, "hz", lambda *_args: "[]")
    preview = service.add("heinzel-crm") if receipted else None
    with pytest.raises(HeinzelError, match="not present after installation"):
        service.add("heinzel-crm", confirm=True, operation_id=preview.operation_id if preview else None)
    assert len(runs) == 1
    assert service.history() == []
    if preview:
        assert service.operation(preview.operation_id).status == "unknown"


@pytest.mark.parametrize("receipted", [False, True])
@pytest.mark.parametrize("case", [(offline, source) for offline in (False, True) for source in ("path", "git", None)])
def test_a_same_version_foreign_source_cannot_satisfy_a_pypi_add(make_kernel, tool_env, monkeypatch, receipted, case):
    offline, source_kind = case
    service, runs = installing(make_kernel, tool_env, monkeypatch)
    service.pypi = raising(OSError("offline fixture")) if offline else lambda _url: pypi_project("heinzel-crm", "1.1.0")
    inventory = [
        {
            "distribution": "heinzel-crm",
            "version": "1.1.0",
            "modules": ["crm"],
            "name": "crm",
            "source_kind": source_kind,
            "revision": "a" * 40 if source_kind == "git" else None,
            "source_url": "https://github.com/acme-example/heinzel-crm/tree/" + "a" * 40
            if source_kind == "git"
            else None,
        }
    ]
    monkeypatch.setattr(service._installation, "hz", lambda *_args: json.dumps(inventory))
    spec = "heinzel-crm==1.1.0"
    preview = service.add(spec) if receipted else None
    with pytest.raises(HeinzelError, match="identity is not present"):
        service.add(spec, confirm=True, operation_id=preview.operation_id if preview else None)
    assert len(runs) == 1
    assert service.history() == []
    if preview:
        assert service.operation(preview.operation_id).status == "unknown"


def test_host_identity_checks_never_start_the_changed_target_before_matching_its_source(
    make_kernel, tool_env, monkeypatch
):
    service = service_for(
        make_kernel, tool_env, lambda command, environment=None: subprocess.CompletedProcess(command, 0, "", "")
    )
    service.pypi = lambda _url: pypi_project("heinzel-crm", "1.1.0")
    metadata = tool_env / "lib/python3.12/site-packages/heinzel_crm-1.1.0.dist-info"
    metadata.mkdir(parents=True)
    (metadata / "METADATA").write_text("Name: heinzel-crm\nVersion: 1.1.0\n")
    (metadata / "entry_points.txt").write_text("[heinzel.modules]\ncrm = must_not_be_imported\n")
    (metadata / "direct_url.json").write_text(
        json.dumps(
            {
                "url": "https://github.com/acme-example/heinzel-crm",
                "vcs_info": {"vcs": "git", "commit_id": "a" * 40},
            }
        )
    )
    monkeypatch.setattr(service._installation, "hz", lambda *_args: pytest.fail("Unverified target must never start"))
    with pytest.raises(HeinzelError, match="identity is not present"):
        service.add("heinzel-crm", confirm=True)
    assert service.history() == []


def test_checkpoint_is_bound_before_identity_checks_and_completed_only_after_runtime_and_history(
    make_kernel, tool_env, monkeypatch
):
    service, runs = installing(make_kernel, tool_env, monkeypatch)
    service.pypi = lambda _url: pypi_project("heinzel-crm", "1.1.0")
    preview = service.add("heinzel-crm")
    order = []
    verify, changed, record, complete = (
        service._verify_added,
        service._changed,
        service._record,
        service._receipts.complete,
    )

    def fingerprint():
        order.append("capture")
        return "a" * 64

    def identity(*args):
        order.append("host")
        return verify(*args)

    def runtime(*args):
        order.append("runtime")
        return changed(*args)

    def history(*args, **kwargs):
        order.append("history")
        return record(*args, **kwargs)

    def checkpoint(*, expected):
        assert expected == "a" * 64
        assert service.history()[0].distribution == "heinzel-crm"
        assert service.operation(preview.operation_id).status == "running"
        order.append("checkpoint")

    def completed(*args):
        order.append("complete")
        return complete(*args)

    monkeypatch.setattr(service._installation, "startup_fingerprint", fingerprint, raising=False)
    monkeypatch.setattr(service._installation, "startup_state_matches", lambda: True, raising=False)
    monkeypatch.setattr(service._installation, "record_startup_state", checkpoint, raising=False)
    monkeypatch.setattr(service, "_verify_added", identity)
    monkeypatch.setattr(service, "_changed", runtime)
    monkeypatch.setattr(service, "_record", history)
    monkeypatch.setattr(service._receipts, "complete", completed)
    assert service.add("heinzel-crm", confirm=True, operation_id=preview.operation_id).done
    assert order[0] == "capture"
    assert [step for step in order if step != "capture"] == ["host", "runtime", "history", "checkpoint", "complete"]
    assert order.index("host") < order.index("runtime") < order.index("history") < order.index("checkpoint")
    assert len(runs) == 1


def test_a_failed_generation_commit_leaves_an_unknown_nonreplayable_add_receipt(make_kernel, tool_env, monkeypatch):
    service, runs = installing(make_kernel, tool_env, monkeypatch)
    service.pypi = lambda _url: pypi_project("heinzel-crm", "1.1.0")
    preview = service.add("heinzel-crm")
    monkeypatch.setattr(service._installation, "startup_fingerprint", lambda: "a" * 64, raising=False)
    monkeypatch.setattr(service._installation, "startup_state_matches", lambda: True, raising=False)

    def changed_generation(*, expected):
        assert expected == "a" * 64
        msg = "The independently checked generation changed."
        raise HeinzelError(msg)

    monkeypatch.setattr(service._installation, "record_startup_state", changed_generation, raising=False)
    with pytest.raises(HeinzelError, match="generation changed"):
        service.add("heinzel-crm", confirm=True, operation_id=preview.operation_id)
    assert service.operation(preview.operation_id).status == "unknown"
    with pytest.raises(HeinzelError, match="unknown"):
        service.add("heinzel-crm", confirm=True, operation_id=preview.operation_id)
    assert len(runs) == 1


@pytest.mark.parametrize("previously_verified", [False, True])
def test_only_a_previously_verified_standard_app_can_refresh_continuity(
    make_kernel, tool_env, monkeypatch, previously_verified
):
    service, runs = installing(make_kernel, tool_env, monkeypatch)
    service.pypi = lambda _url: pypi_project("heinzel-crm", "1.1.0")
    order = []

    def prior_state():
        assert runs == [], "Eligibility must be captured before uv replaces the prefix and its marker"
        order.append("prior")
        return previously_verified

    def fingerprint():
        order.append("capture-after" if runs else "capture-before")
        return "a" * 64

    def checkpoint(*, expected):
        assert expected == "a" * 64
        order.append("record")

    monkeypatch.setattr(service._installation, "startup_state_matches", prior_state, raising=False)
    monkeypatch.setattr(service._installation, "startup_fingerprint", fingerprint, raising=False)
    monkeypatch.setattr(service._installation, "record_startup_state", checkpoint, raising=False)
    assert service.add("heinzel-crm", confirm=True).done
    assert order.index("prior") < order.index("capture-before") < order.index("capture-after")
    assert ("record" in order) is previously_verified
    if previously_verified:
        assert order.index("capture-after") < order.index("record")
    assert len(runs) == 1


def test_uv_noop_removal_cannot_record_success_or_start_the_target(make_kernel, tool_env, monkeypatch):
    service, runs = installing(make_kernel, tool_env, monkeypatch)
    monkeypatch.setattr(
        service,
        "_host_list",
        lambda **_kwargs: [
            PluginInfo(distribution="heinzel-old", name="old", version="1.0.0", modules=[], source_kind="pypi")
        ],
    )
    monkeypatch.setattr(service._installation, "hz", lambda *_args: pytest.fail("Failed removal must not probe"))
    with pytest.raises(HeinzelError, match="still installed"):
        service.remove("heinzel-old")
    assert len(runs) == 1
    assert service.history() == []


def test_removal_still_fails_when_distribution_remains_without_plugin_entrypoints(make_kernel, tool_env, monkeypatch):
    service = service_for(
        make_kernel, tool_env, lambda command, environment=None: subprocess.CompletedProcess(command, 0, "", "")
    )
    metadata = tool_env / "lib/python3.12/site-packages/heinzel_old-1.0.0.dist-info"
    metadata.mkdir(parents=True)
    (metadata / "METADATA").write_text("Name: heinzel-old\nVersion: 1.0.0\n")
    monkeypatch.setattr(service._installation, "hz", lambda *_args: pytest.fail("Failed removal must not probe"))
    with pytest.raises(HeinzelError, match="still installed"):
        service.remove("heinzel-old")
    assert service.history() == []


def test_an_unverified_repository_noop_cannot_report_an_existing_plugin_as_new(make_kernel, tool_env, monkeypatch):
    service, runs = installing(make_kernel, tool_env, monkeypatch)
    # Another terminal installed a plugin after this kernel booted; it is not evidence that this add worked.
    original = json.dumps(
        [
            *[item.model_dump(mode="json") for item in service.installed()],
            {"distribution": "heinzel-harbor", "version": "2.0.0", "modules": ["harbor"], "name": "harbor"},
        ]
    )
    monkeypatch.setattr(service._installation, "hz", lambda *_args: original)
    with pytest.raises(HeinzelError, match="not present after installation"):
        service.add("heinzel-harbor @ git+https://git.example.org/team/collection", confirm=True)
    assert len(runs) == 1
    assert service.history() == []


@pytest.mark.parametrize("receipted", [False, True])
@pytest.mark.parametrize("case", [(False, False), (False, True), (True, False), (True, True)])
def test_add_verifies_pinned_identity_and_keeps_exact_reinstalls_idempotent(
    make_kernel, tool_env, monkeypatch, receipted, case
):
    git, matching = case
    version = "1.2.0" if git else ("1.1.0" if matching else "1.0.0")
    revision = ("a" if matching else "b") * 40 if git else None
    service, runs = installing(make_kernel, tool_env, monkeypatch, identity=(version, revision))
    service.pypi = lambda _url: pypi_project("heinzel-crm", "1.1.0")
    service.github_api = FakeGitHubApi()
    spec = "https://github.com/acme-example/heinzel-crm" if git else "heinzel-crm"
    preview = service.add(spec) if receipted else None
    operation_id = preview.operation_id if preview else None
    if matching:
        assert service.add(spec, confirm=True, operation_id=operation_id).done
        assert len(service.history()) == 1
    else:
        with pytest.raises(HeinzelError, match="identity is not present"):
            service.add(spec, confirm=True, operation_id=operation_id)
        assert service.history() == []
        if preview:
            assert service.operation(preview.operation_id).status == "unknown"
    assert len(runs) == 1


def test_preview_receipt_binds_candidate_and_duplicate_confirmation_returns_durable_result(
    make_kernel, tool_env, monkeypatch
):
    service, runs = installing(make_kernel, tool_env, monkeypatch)
    service.pypi = lambda url: pypi_project("heinzel-crm", "1.1.0")
    preview = service.add("heinzel-crm")
    assert preview.operation_id
    assert preview.candidate
    assert preview.candidate
    assert service.operation(preview.operation_id).status == "previewed"
    with pytest.raises(HeinzelError, match="different preview"):
        service.add("heinzel-other", confirm=True, operation_id=preview.operation_id)
    monkeypatch.setattr(
        service,
        "_changed",
        lambda action, distribution, candidate: preview.model_copy(
            update={"done": True, "restart_required": True, "operation_id": preview.operation_id}
        ),
    )

    result = service.add(preview.candidate.requirement, confirm=True, operation_id=preview.operation_id)
    again = service.add(preview.candidate.requirement, confirm=True, operation_id=preview.operation_id)
    reloaded = service_for(make_kernel, tool_env)

    assert len(runs) == 1
    assert result.done
    assert again == result
    assert reloaded.operation(preview.operation_id).status == "completed"
    assert reloaded.operation(preview.operation_id).result == result


@pytest.mark.parametrize("constraint", ["==2.0.0", ">=2"])
def test_offline_metadata_does_not_erase_an_explicit_package_constraint(make_kernel, tool_env, monkeypatch, constraint):
    service, runs = installing(make_kernel, tool_env, monkeypatch, identity=("1.0.0", None))
    service.pypi = raising(OSError("offline fixture"))
    spec = "heinzel-crm" + constraint
    preview = service.add(spec)
    assert preview.candidate.version is None
    with pytest.raises(HeinzelError, match="identity is not present"):
        service.add(spec, confirm=True, operation_id=preview.operation_id)
    assert len(runs) == 1
    assert service.history() == []
    assert service.operation(preview.operation_id).status == "unknown"


@pytest.mark.parametrize("git_copy", [False, True])
def test_a_named_unresolved_git_ref_cannot_be_satisfied_by_an_unchanged_copy(
    make_kernel, tool_env, monkeypatch, git_copy
):
    service, runs = installing(make_kernel, tool_env, monkeypatch)
    if git_copy:
        existing = [
            {
                "distribution": "heinzel-crm",
                "version": "1.1.0",
                "modules": ["crm"],
                "name": "crm",
                "source_kind": "git",
                "revision": "a" * 40,
                "source_url": "https://git.example.org/team/plugin",
            }
        ]
        monkeypatch.setattr(service._installation, "hz", lambda *_args: json.dumps(existing))
    with pytest.raises(HeinzelError, match="identity is not present"):
        service.add("heinzel-crm @ git+https://git.example.org/team/plugin@v2", confirm=True)
    assert len(runs) == 1
    assert service.history() == []


@pytest.mark.parametrize("named", [False, True])
def test_an_unverified_repository_records_the_actual_verified_plugin_identity(
    make_kernel, tool_env, monkeypatch, named
):
    service, runs = installing(make_kernel, tool_env, monkeypatch)
    actual = [
        {
            "distribution": "heinzel-crm",
            "version": "2.0.0",
            "modules": ["crm"],
            "name": "crm",
            "source_kind": "git",
            "revision": "a" * 40,
            "source_url": "https://git.example.org/team/plugin",
        }
    ]
    monkeypatch.setattr(
        service._installation,
        "hz",
        lambda *args: json.dumps(actual if runs else []) if args[:3] == ("system", "plugin", "list") else "[]",
    )
    source = ("heinzel-crm @ git+" if named else "") + "https://git.example.org/team/plugin"
    if not named:
        with pytest.raises(HeinzelError, match="distribution name could not be verified"):
            service.add(source, confirm=True)
        assert runs == []
        assert service.history() == []
        return
    result = service.add(source, confirm=True)
    assert result.distribution == "heinzel-crm"
    assert result.plugins[0].revision == "a" * 40
    assert service.history()[0].distribution == "heinzel-crm"


@pytest.mark.parametrize("confirm", [False, True])
def test_unresolved_git_name_is_refused_before_receipt_or_uv(make_kernel, tool_env, monkeypatch, confirm):
    service, runs = installing(make_kernel, tool_env, monkeypatch)
    with pytest.raises(HeinzelError, match="named requirement"):
        service.add("git+https://git.example.org/team/plugin", confirm=confirm)
    assert runs == []
    assert service.history() == []
    assert not list(service._receipts.directory.glob("*.json"))


def test_old_unnamed_preview_is_refused_without_claim_or_uv(make_kernel, tool_env, monkeypatch):
    service, runs = installing(make_kernel, tool_env, monkeypatch)
    candidate = PluginCandidate(
        spec="git+https://git.example.org/team/plugin",
        requirement="git+https://git.example.org/team/plugin",
        distribution=None,
        version=None,
        summary="",
        source="git",
        url="https://git.example.org/team/plugin",
        publisher=None,
        first_party=False,
        private=None,
        revision=None,
        installed_version=None,
        warnings=[],
    )
    preview = service._receipts.create(candidate)
    path = service._receipts._path(preview.operation_id)
    before = path.read_bytes()
    with pytest.raises(HeinzelError, match="named requirement"):
        service.add(candidate.spec, confirm=True, operation_id=preview.operation_id)
    assert path.read_bytes() == before
    assert service.operation(preview.operation_id).status == "previewed"
    assert runs == []
    assert service.history() == []


def test_receipt_marked_unknown_after_owner_process_exits(make_kernel, tool_env, monkeypatch):
    service, _ = installing(make_kernel, tool_env, monkeypatch)
    service.pypi = lambda url: pypi_project("heinzel-crm", "1.1.0")
    preview = service.add("heinzel-crm")
    assert preview.operation_id
    assert preview.candidate
    receipt = service._receipts.claim(preview.operation_id)
    assert receipt.status == "running"
    path = service._receipts._path(preview.operation_id)
    stored = json.loads(path.read_text(encoding="utf-8"))
    stored["owner_pid"] = 2**30
    path.write_text(json.dumps(stored), encoding="utf-8")

    # The status operation is declared read-only; it derives unknown from the dead owner without rewriting the file.
    assert service.operation(preview.operation_id).status == "unknown"
    assert json.loads(path.read_text(encoding="utf-8"))["status"] == "running"
    with pytest.raises(HeinzelError, match="unknown result"):
        service.add(preview.candidate.requirement, confirm=True, operation_id=preview.operation_id)
    assert json.loads(path.read_text(encoding="utf-8"))["status"] == "unknown"


@pytest.mark.real_disk_syncs
def test_receipt_claim_fails_closed_when_parent_directory_fsync_fails(make_kernel, tool_env, monkeypatch):
    service, runs = installing(make_kernel, tool_env, monkeypatch)
    service.pypi = lambda url: pypi_project("heinzel-crm", "1.1.0")
    preview = service.add("heinzel-crm")
    assert preview.operation_id
    assert preview.candidate
    path = service._receipts._path(preview.operation_id)
    original_sync = _receipts._fsync_directory

    def fail_receipt_directory_sync(directory):
        if directory == service._receipts.directory:
            msg = "simulated directory fsync failure"
            raise OSError(errno.EIO, msg)
        original_sync(directory)

    monkeypatch.setattr(_receipts, "_fsync_directory", fail_receipt_directory_sync)
    with pytest.raises(HeinzelError, match="could not be made durable"):
        service.add(preview.candidate.requirement, confirm=True, operation_id=preview.operation_id)

    assert runs == []
    assert json.loads(path.read_text(encoding="utf-8"))["status"] == "unknown"
    assert service.operation(preview.operation_id).status == "unknown"
    with pytest.raises(HeinzelError, match="unknown result"):
        service.add(preview.candidate.requirement, confirm=True, operation_id=preview.operation_id)
    assert runs == []


@pytest.mark.real_disk_syncs
def test_receipt_directory_creation_syncs_parent(make_kernel, tool_env, monkeypatch, tmp_path):
    service, _ = installing(make_kernel, tool_env, monkeypatch)
    service.pypi = lambda url: pypi_project("heinzel-crm", "1.1.0")
    preview = service.add("heinzel-crm")
    assert preview.candidate
    new_state = tmp_path / "new-state"
    synced = []
    original_sync = _receipts._fsync_directory

    def record_sync(directory):
        synced.append(directory)
        original_sync(directory)

    monkeypatch.setattr(_receipts, "_fsync_directory", record_sync)
    PluginReceipts(new_state).create(preview.candidate)

    assert new_state in synced


@pytest.mark.timeout(25)  # The child has a ten-second startup deadline and another ten seconds for cleanup.
def test_receipt_install_lock_is_shared_between_processes(tmp_path):
    context = multiprocessing.get_context("spawn")
    acquired = tmp_path / "lock-acquired"
    release = tmp_path / "release-lock"
    script = """
import sys
import time
from pathlib import Path
from heinzel.modules.system.plugin._receipts import PluginReceipts

directory = Path(sys.argv[1])
with PluginReceipts(directory).installing():
    (directory / "lock-acquired").touch()
    deadline = time.monotonic() + 60
    while not (directory / "release-lock").exists() and time.monotonic() < deadline:
        time.sleep(0.01)
"""
    process = context.Process(
        target=subprocess.run,
        args=([sys.executable, "-c", script, str(tmp_path)],),
        kwargs={"check": True},
    )
    process.start()
    try:
        deadline = time.monotonic() + process_hang()
        while not acquired.exists() and process.is_alive() and time.monotonic() < deadline:
            time.sleep(scaled(0.01))
        assert acquired.exists()
        with (
            pytest.raises(HeinzelError, match="Another plugin installation is running"),
            PluginReceipts(tmp_path).installing(),
        ):
            pass
    finally:
        release.touch()
        process.join(process_hang())
        if process.is_alive():
            process.terminate()
            process.join(process_hang())
    assert process.exitcode == 0


def test_a_github_repository_is_pinned_to_the_commit_its_ref_points_at(make_kernel, tool_env, monkeypatch):
    service, _ = installing(make_kernel, tool_env, monkeypatch)
    service.github_api = FakeGitHubApi(private=True)
    candidate = service.candidate("git+https://github.com/acme-example/heinzel-crm@v1.2.0")
    assert candidate.requirement == f"heinzel-crm @ git+https://github.com/acme-example/heinzel-crm@{'b' * 40}"
    assert (candidate.distribution, candidate.version, candidate.revision) == ("heinzel-crm", "1.2.0", "b" * 40)
    assert (candidate.publisher, candidate.private, candidate.summary) == (
        "acme-example (Ada Example)",
        True,
        "CRM notes.",
    )
    assert candidate.warnings == []


def test_a_plain_https_url_and_a_subdirectory_work_too(make_kernel, tool_env, monkeypatch):
    service, _ = installing(make_kernel, tool_env, monkeypatch)
    service.github_api = FakeGitHubApi(subdirectory="plugins/heinzel-crm")
    candidate = service.candidate("https://github.com/acme-example/heinzel-crm#subdirectory=plugins/heinzel-crm")
    assert candidate.requirement == (
        f"heinzel-crm @ git+https://github.com/acme-example/heinzel-crm@{'a' * 40}#subdirectory=plugins/heinzel-crm"
    )


def test_a_missing_repository_ref_or_package_is_refused_before_anything_is_installed(
    make_kernel, tool_env, monkeypatch
):
    service, runs = installing(make_kernel, tool_env, monkeypatch)
    service.github_api = FakeGitHubApi()
    with pytest.raises(HeinzelError, match="gh auth login"):
        service.add("git+https://github.com/acme-example/heinzel-crm@v9", confirm=True)
    service.pypi = raising(urllib.error.HTTPError("https://pypi.org", 404, "Not Found", {}, io.BytesIO()))  # type: ignore[arg-type]
    with pytest.raises(HeinzelError, match="PyPI has no project 'heinzel-nope'"):
        service.add("heinzel-nope", confirm=True)
    assert runs == []


def test_another_git_host_is_installed_as_given_with_a_warning(make_kernel, tool_env, monkeypatch):
    service, _ = installing(make_kernel, tool_env, monkeypatch)
    candidate = service.candidate("heinzel-notes @ git+https://git.example.org/team/heinzel-notes@v1")
    assert candidate.requirement == "heinzel-notes @ git+https://git.example.org/team/heinzel-notes@v1"
    assert (candidate.version, candidate.publisher) == (None, None)
    assert "git.example.org isn't GitHub" in candidate.warnings[0]


def test_unreachable_pypi_leaves_the_source_unverified_and_says_so(make_kernel, tool_env, monkeypatch):
    service, _ = installing(make_kernel, tool_env, monkeypatch)
    service.pypi = raising(urllib.error.URLError("offline"))
    candidate = service.candidate("heinzel-crm")
    assert (candidate.requirement, candidate.version) == ("heinzel-crm", None)
    assert candidate.warnings == ["What it is couldn't be read (offline): only the source below is known."]


def test_official_repository_establishes_provenance_without_reserved_names(make_kernel, tool_env, monkeypatch):
    service, _ = installing(make_kernel, tool_env, monkeypatch)
    service.github_api = raising(OSError("offline"))
    candidate = service.candidate(
        f"heinzel-unforeseen @ git+{_service.REPOSITORY}-plugins#subdirectory=plugins/heinzel-unforeseen"
    )
    assert candidate.first_party
    assert candidate.publisher == _service.MAINTAINERS
    assert candidate.source == "git"


def test_external_themes_have_the_same_provenance_rules_as_other_plugins(make_kernel, tool_env, monkeypatch):
    service, _ = installing(make_kernel, tool_env, monkeypatch)
    service.github_api = raising(OSError("offline"))
    candidate = service.candidate("heinzel-studio @ git+https://github.com/someone/heinzel-studio")
    assert not candidate.first_party
    assert candidate.requirement == "heinzel-studio @ git+https://github.com/someone/heinzel-studio"


def test_with_gh_git_asks_gh_for_github_credentials_and_no_token_passes_through(make_kernel, tool_env, monkeypatch):
    service, runs = installing(make_kernel, tool_env, monkeypatch, gh="/opt/bin/gh", identity=("1.2.0", "a" * 40))
    service.github_api = FakeGitHubApi(private=True)
    monkeypatch.setenv("GIT_CONFIG_COUNT", "2")
    service.add("git+https://github.com/acme-example/heinzel-crm", confirm=True)
    [(_, environment)] = runs
    assert environment == {
        "GIT_CONFIG_COUNT": "3",
        "GIT_CONFIG_KEY_2": "credential.https://github.com.helper",
        "GIT_CONFIG_VALUE_2": "!/opt/bin/gh auth git-credential",
        "UV_TOOL_DIR": str(tool_env.parent),
        "UV_TOOL_BIN_DIR": str(tool_env.parent.parent / "entrypoints"),
    }


def test_one_change_at_a_time(make_kernel, tool_env, monkeypatch):
    service, runs = installing(make_kernel, tool_env, monkeypatch)
    service.pypi = lambda url: pypi_project("heinzel-crm", "1.0.0")
    with service._exclusive(), pytest.raises(HeinzelError, match="Another plugin change is running"):
        service.add("heinzel-crm", confirm=True)
    assert runs == []


def test_remove_records_what_was_removed(make_kernel, tool_env, monkeypatch):
    service, runs = installing(make_kernel, tool_env, monkeypatch)
    change = service.remove("heinzel-old")
    assert (change.action, change.done, change.restart_required, len(runs)) == ("remove", True, True, 1)
    assert change.next == []  # the skill sync of the fresh hz succeeded: nothing to do
    assert [(e.action, e.distribution, e.version) for e in service.history()] == [("remove", "heinzel-old", "1.0.0")]


def test_develop_installs_a_checkout_under_its_project_name(make_kernel, tool_env, monkeypatch, tmp_path):
    service, runs = installing(make_kernel, tool_env, monkeypatch)
    checkout = tmp_path / "work"
    checkout.mkdir()
    (checkout / "pyproject.toml").write_text('[project]\nname = "heinzel_Crm"\nversion = "0.1.0"\n', encoding="utf-8")
    metadata = tool_env / "lib/python3.12/site-packages/heinzel_crm-0.1.0.dist-info"
    metadata.mkdir(parents=True)
    (metadata / "METADATA").write_text("Name: heinzel-crm\nVersion: 0.1.0\n")
    (metadata / "entry_points.txt").write_text("[heinzel.modules]\ncrm = must_not_be_imported\n")
    (metadata / "direct_url.json").write_text(json.dumps({"url": checkout.as_uri(), "dir_info": {}}))
    change = service.develop(checkout)
    assert (change.action, change.distribution) == ("develop", "heinzel-crm")
    assert f"heinzel-crm @ {checkout.resolve().as_uri()}" in runs[0][0]
    assert "--constraints" in runs[0][0]
    assert [(e.action, e.source, e.version) for e in service.history()] == [("develop", "path", "0.1.0")]
    empty = tmp_path / "empty"
    empty.mkdir()
    with pytest.raises(HeinzelError, match=r"no pyproject\.toml"):
        service.develop(empty)
    (empty / "pyproject.toml").write_text("[tool.x]\n", encoding="utf-8")
    with pytest.raises(HeinzelError, match="names no project"):
        service.develop(empty)


@pytest.mark.parametrize("case", ["missing", "wrong-source", "wrong-version", "missing-entrypoint", "malformed"])
def test_develop_never_executes_a_target_with_unmatched_local_identity(
    make_kernel, tool_env, monkeypatch, tmp_path, case
):
    service = service_for(
        make_kernel, tool_env, lambda command, environment=None: subprocess.CompletedProcess(command, 0, "", "")
    )
    checkout = tmp_path / "work"
    checkout.mkdir()
    (checkout / "pyproject.toml").write_text('[project]\nname = "heinzel-crm"\nversion = "0.1.0"\n')
    if case != "missing":
        metadata = tool_env / "lib/python3.12/site-packages/heinzel_crm-0.1.0.dist-info"
        metadata.mkdir(parents=True)
        version = "0.2.0" if case == "wrong-version" else "0.1.0"
        (metadata / "METADATA").write_text(f"Name: heinzel-crm\nVersion: {version}\n")
        if case != "missing-entrypoint":
            (metadata / "entry_points.txt").write_text("[heinzel.modules]\ncrm = must_not_be_imported\n")
        source = (tmp_path / "different").as_uri() if case == "wrong-source" else checkout.as_uri()
        provenance = [] if case == "malformed" else {"url": source, "dir_info": {}}
        (metadata / "direct_url.json").write_text(json.dumps(provenance))
    monkeypatch.setattr(service._installation, "hz", lambda *_args: pytest.fail("Unverified target must never start"))
    with pytest.raises(HeinzelError, match="local plugin source is not present"):
        service.develop(checkout)
    assert service.history() == []


def test_history_skips_lines_it_cannot_read(make_kernel, tmp_path):
    service = service_for(make_kernel, tmp_path)
    path = service._history_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    good = '{"at": "2026-10-24T10:00:00Z", "action": "remove", "distribution": "heinzel-x", "requirement": null, '
    good += '"source": null, "version": "1", "publisher": null}'
    path.write_text(f"torn\n{good}\n", encoding="utf-8")
    assert [e.distribution for e in service.history()] == ["heinzel-x"]


# What `list` tells about each plugin.


def test_installed_tells_what_each_plugin_brings_and_whether_it_is_enabled(make_kernel, tmp_path):
    team = Module("acme-payments", "A team layer.")
    team.layer(parent="acme")
    origin = Origin("heinzel-acme-payments", "1.0.0", builtin=False, url="https://example.org/acme")
    off = ModuleRecord("off", Module("off", "Switched off."), Origin("heinzel-off", "2.0.0", builtin=False))
    kernel = Kernel(
        Settings(disabled_modules=frozenset({"off"})),
        [ModuleRecord("acme-payments", team, origin), off],
        errors={"broken": "ImportError: nope"},
    )
    service = service_for(make_kernel, tmp_path, kernel=kernel)
    service.distributions = {}
    plugins = {p.distribution: p for p in service.installed()}
    payments = plugins["heinzel-acme-payments"]
    assert (payments.enabled, payments.layers[0].parent, payments.homepage) == (
        True,
        "acme",
        "https://example.org/acme",
    )
    assert (plugins["heinzel-off"].enabled, plugins["heinzel-off"].modules) == (False, ["off"])
    assert (plugins["broken"].enabled, plugins["broken"].error) == (False, "ImportError: nope")


VCS = '"vcs_info": {"vcs": "git", "commit_id": "abc"'
URL_ABC = "https://github.com/o/heinzel-x/tree/abc"


@pytest.mark.parametrize(
    ("direct_url", "homepage", "expected"),
    [
        (None, None, ("pypi", "https://pypi.org/project/heinzel-x/", None)),
        (None, "https://github.com/o/heinzel-x", ("pypi", "https://github.com/o/heinzel-x", None)),
        (None, "http://insecure.example.org/x", ("pypi", "https://pypi.org/project/heinzel-x/", None)),
        (
            f'{{"url": "https://github.com/o/heinzel-x.git", {VCS}}}}}',
            None,
            ("git", "https://github.com/o/heinzel-x/tree/abc", "abc"),
        ),
        (
            (
                f'{{"url": "https://ada:t0ken@github.com/o/mono", "subdirectory": "plugins/heinzel-x", '
                f'{VCS}, "requested_revision": "main"}}}}'
            ),
            None,
            ("git", "https://github.com/o/mono/tree/abc/plugins/heinzel-x", "abc"),
        ),
        (
            '{"url": "git+https://github.com/o/heinzel-x", "vcs_info": {"vcs": "git", "requested_revision": "v1"}}',
            None,
            ("git", "https://github.com/o/heinzel-x/tree/v1", None),
        ),
        (
            '{"url": "https://github.com/o/heinzel-x", "vcs_info": {"vcs": "git"}}',
            None,
            ("git", "https://github.com/o/heinzel-x", None),
        ),
        (f'{{"url": "git+ssh://git@github.com/o/heinzel-x.git", {VCS}}}}}', None, ("git", URL_ABC, "abc")),
        (f'{{"url": "git@github.com:o/heinzel-x.git", {VCS}}}}}', None, ("git", URL_ABC, "abc")),
        (
            f'{{"url": "https://ada:t0ken@git.example.org/o/heinzel-x.git", {VCS}}}}}',
            None,
            ("git", "https://git.example.org/o/heinzel-x", "abc"),
        ),
        (f'{{"url": "ssh://git@example.org/o/x", {VCS}}}}}', None, ("git", None, "abc")),
        (
            f'{{"url": "https://gitlab.example.org/o/mono.git", "subdirectory": "heinzel-x", {VCS}}}}}',
            None,
            ("git", "https://gitlab.example.org/o/mono/tree/abc/heinzel-x", "abc"),
        ),
        ('{"url": "file:///src/heinzel%20x", "dir_info": {}}', None, ("path", None, None)),
        ('{"url": "https://example.org/x.whl", "archive_info": {}}', None, (None, "https://example.org/x.whl", None)),
        ("not json", None, (None, None, None)),
    ],
)
def test_where_a_plugin_came_from_is_read_from_its_direct_url(direct_url, homepage, expected):
    class Dist:
        name = "heinzel-x"

        def read_text(self, filename):
            assert filename == "direct_url.json"
            return direct_url

    assert _service._source_of(Dist(), homepage) == expected
    assert _service._source_of(None) == (None, None, None)


@pytest.mark.parametrize(
    ("spec", "expected"),
    [
        ("git+https://github.com/o/heinzel-x", "https://github.com/o/heinzel-x"),
        ("heinzel-x @ git+https://github.com/o/heinzel-x.git@v1", "https://github.com/o/heinzel-x"),
        (
            "git+https://github.com/o/mono@feat/x#subdirectory=plugins/heinzel-x",
            "https://github.com/o/mono/tree/feat/x/plugins/heinzel-x",
        ),
        (
            "git+https://github.com/o/mono#subdirectory=plugins/heinzel-x",
            "https://github.com/o/mono/tree/HEAD/plugins/heinzel-x",
        ),
        ("git+https://ada:t0ken@git.example.org:8443/o/x", "https://git.example.org:8443/o/x"),
        ("git+ssh://git@github.com/o/x", None),
        ("heinzel-x==1.0", None),
        ("clock", None),
    ],
)
def test_the_repository_a_spec_names_as_a_browser_opens_it(spec, expected):
    assert _sources.repository_url(spec) == expected


def test_search_entries_carry_their_repository_url(make_kernel, tmp_path, github):
    github.answer = {"items": [repository("heinzel-crm", 3)]}
    [plugin] = service_for(make_kernel, tmp_path).search().plugins
    assert plugin.repository_url == "https://github.com/someone/heinzel-crm"


@pytest.mark.parametrize("visibility", [True, False, None, "false", 0])
@pytest.mark.parametrize("monorepo", [False, True])
def test_catalog_visibility_is_reported_only_for_boolean_github_metadata(
    make_kernel, tmp_path, github, visibility, monorepo
):
    service = service_for(make_kernel, tmp_path)
    service._monorepo_plugins = lambda _repository: [("heinzel-tools", "plugins/tools", "Tools.")] if monorepo else []
    [plugin] = service._community_plugins(repository("heinzel-tools", 0, private=visibility), set())
    assert plugin.private_repository is (visibility if isinstance(visibility, bool) else None)


def test_installed_plugins_say_where_they_came_from(make_kernel, tmp_path):
    class Dist:
        name = "heinzel-crm"
        version = "1.1.0"
        metadata = types.MappingProxyType({"Summary": "CRM notes."})

        def read_text(self, filename):
            return '{"url": "git+ssh://git@github.com/acme-example/heinzel-crm.git", "vcs_info": {"commit_id": "abc"}}'

    # The kernel read 1.0.0 when it started; 1.1.0 was installed since.
    record = ModuleRecord("crm", Module("crm", "CRM."), Origin("heinzel-crm", "1.0.0", builtin=False))
    service = service_for(make_kernel, tmp_path, kernel=Kernel(make_kernel().settings, [record]))
    service.distributions = {"heinzel-crm": Dist()}
    [plugin] = service.installed()
    assert (plugin.version, plugin.source_kind, plugin.source_url, plugin.revision, plugin.summary) == (
        "1.1.0",
        "git",
        "https://github.com/acme-example/heinzel-crm/tree/abc",
        "abc",
        "CRM notes.",
    )
    assert not plugin.first_party


def _listed(make_kernel, tmp_path, *modules):
    """`installed()` for plugins of one module each, `heinzel-<module name>`."""
    records = [ModuleRecord(m.name, m, Origin(f"heinzel-{m.name}", "1.0.0", builtin=False)) for m in modules]
    service = service_for(make_kernel, tmp_path, kernel=Kernel(Settings(), records))
    service.distributions = {}
    return {p.name: p for p in service.installed()}


def _theme(name):
    return Theme.model_validate(DEFAULT_THEME.model_dump() | {"name": name, "title": name.title()})


@pytest.mark.parametrize(
    ("flags", "kinds"),
    [
        ({}, []),
        ({"capabilities": True}, ["connector"]),
        ({"themes": True, "playbooks": True}, ["theme", "playbook"]),
        ({"playbooks": True, "features": True, "capabilities": True}, ["connector", "capability", "playbook"]),
        (
            {"playbooks": True, "features": True, "capabilities": True, "themes": True},
            ["connector", "theme", "capability", "playbook"],
        ),
    ],
)
def test_kinds_come_in_one_order_whatever_a_plugin_brings(flags, kinds):
    assert (
        _service.plugin_kinds(
            **({"capabilities": False, "themes": False, "features": False, "playbooks": False} | flags)
        )
        == kinds
    )


def test_what_kind_of_plugin_each_one_is(make_kernel, tmp_path):
    clock = Module("clock", "Times.")

    @clock.operation
    def info() -> str:
        """About the plugin."""
        return "clock"

    @clock.operation(name="clock")
    def now() -> str:
        """What time it is."""
        return "now"

    github = Module("github", "GitHub.")
    github.provides("tracker", modes={"read"})(object)

    @github.operation(name="info")
    def about() -> str:
        """About the plugin."""
        return "github"

    acme = Module("acme", "Acme.")
    acme.theme(_theme("acme-night"))
    acme.theme(_theme("acme"))
    acme.playbook("How Acme works.", setup=False)
    plugins = _listed(make_kernel, tmp_path, clock, github, acme)
    assert {name: (p.kinds, p.themes) for name, p in plugins.items()} == {
        "clock": (["capability"], []),
        "github": (["connector"], []),
        "acme": (["theme", "playbook"], ["acme", "acme-night"]),
    }


@pytest.mark.parametrize(
    ("name", "spec", "problem"),
    [
        ("heinzel", "git+https://github.com/acme-example/heinzel-crm", "calls itself heinzel"),
        ("heinzel-crm[all]", "git+https://github.com/acme-example/heinzel-crm", "no valid name"),
        ("heinzel crm", "git+https://github.com/acme-example/heinzel-crm", "no valid name"),
        ("heinzel-other", "heinzel-crm @ git+https://github.com/acme-example/heinzel-crm", "names heinzel-other"),
    ],
)
def test_a_repository_naming_itself_wrongly_is_refused(make_kernel, tool_env, monkeypatch, name, spec, problem):  # noqa: PLR0913, PLR0917 - fixtures and columns
    service, runs = installing(make_kernel, tool_env, monkeypatch)
    service.github_api = FakeGitHubApi(name=name)
    with pytest.raises(HeinzelError, match=problem):
        service.add(spec, confirm=True)
    assert runs == []


def test_package_identity_does_not_grant_provenance_and_extras_are_refused(make_kernel, tool_env, monkeypatch):
    service, _ = installing(make_kernel, tool_env, monkeypatch)
    service.pypi = lambda url: pypi_project("heinzel-unforeseen", "1.0.0")
    assert not service.candidate("heinzel-unforeseen==1.0.0").first_party
    for requirement in ("heinzel-crm[all]", 'heinzel-crm; python_version > "3"'):
        with pytest.raises(HeinzelError, match="without extras or environment markers"):
            service.candidate(requirement)


def test_a_plugin_not_named_heinzel_something_comes_with_a_warning(make_kernel, tool_env, monkeypatch):
    service, _ = installing(make_kernel, tool_env, monkeypatch)
    service.github_api = FakeGitHubApi(name="crm-tools")
    candidate = service.candidate("git+https://github.com/acme-example/heinzel-crm")
    assert candidate.warnings == ["It is named crm-tools, not heinzel-<name> as plugins are (ADR 0025)."]


def test_metadata_never_carries_control_characters(make_kernel, tool_env, monkeypatch):
    service, _ = installing(make_kernel, tool_env, monkeypatch)
    project = pypi_project("heinzel-crm", "1.0.0", author="Ada\x1b[2K\x1b[1AExample")
    project["info"]["summary"] = "CRM\x07 notes\x9b"
    service.pypi = lambda url: project
    candidate = service.candidate("heinzel-crm")
    assert (candidate.publisher, candidate.summary) == ("Ada[2K[1AExample", "CRM notes")


def contents(text):
    """A file as GitHub's contents API returns it."""
    import base64

    return {"encoding": "base64", "content": base64.b64encode(text.encode()).decode()}


class MonorepoGitHub(FakeGitHub):
    """Answers the search with one monorepo and its contents by URL suffix; anything else is a 404."""

    def __init__(self, repo, files) -> None:
        super().__init__()
        self.answer = {"items": [repo]}
        self.files = files

    def get_json(self, url, token, timeout):
        if "/contents/" in url:
            self.requests.append((url, None, timeout))
            try:
                return self.files[url.split("/contents/")[1]]
            except KeyError:
                msg = "404"
                raise OSError(msg) from None
        return super().get_json(url, token, timeout)


def monorepo(monkeypatch, files):
    repo = repository("heinzel-contrib", 4) | {"full_name": "someone/heinzel-contrib", "default_branch": "main"}
    fake = MonorepoGitHub(repo, files)
    monkeypatch.setattr(_sources, "get_json", fake.get_json)
    return fake


EXPECTED_SPEC = "heinzel-weather @ git+https://github.com/someone/heinzel-contrib#subdirectory=plugins/heinzel-weather"


def test_stale_manifest_cannot_hide_new_plugin_directories(make_kernel, tmp_path, monkeypatch):
    monorepo(
        monkeypatch,
        {
            "heinzel-plugins.toml": contents('[[plugin]]\nname="obsolete"\n'),
            "plugins": [{"name": "unforeseen", "type": "dir"}],
            "plugins/unforeseen/pyproject.toml": plugin_project("heinzel-unforeseen"),
        },
    )
    [plugin] = service_for(make_kernel, tmp_path).search().plugins
    assert plugin.name == "heinzel-unforeseen"
    assert plugin.install_spec.endswith("#subdirectory=plugins/unforeseen")


def test_private_external_catalog_uses_the_authenticated_github_gateway(make_kernel, tmp_path, monkeypatch):
    service = service_for(make_kernel, tmp_path)
    paths = []
    repo = repository("heinzel-harbor", 0) | {"full_name": "someone/heinzel-harbor", "private": True}

    def authenticated(path):
        paths.append(path)
        if path.startswith("search/repositories?"):
            return {"items": [repo]}
        if path.endswith("/plugins"):
            msg = "No collection directory"
            raise LookupError(msg)
        assert path == "repos/someone/heinzel-harbor/contents/pyproject.toml"
        return plugin_project("heinzel-harbor")

    service.github_api = authenticated
    monkeypatch.setattr(_sources, "get_json", lambda *_: pytest.fail("Do not bypass the authenticated gateway"))
    [plugin] = service.search().plugins
    assert plugin.private_repository is True
    assert plugin.install_spec == "heinzel-harbor @ git+https://github.com/someone/heinzel-harbor"
    assert len(paths) == 3
    with pytest.raises(ValueError, match="GitHub API"):
        service._catalog_json("https://other.example/repos/someone/heinzel-harbor")


def test_malformed_file_retains_cached_metadata_instead_of_reporting_a_removed_file(make_kernel, tmp_path):
    service = service_for(make_kernel, tmp_path)
    service.github_api = lambda _: {"encoding": "base64"}
    assert (
        service._file("https://api.github.com/repos/example/plugins/contents/pyproject.toml", missing_is_empty=True)
        is None
    )


def test_search_discovers_monorepo_plugins_without_a_manifest(make_kernel, tmp_path, monkeypatch):
    def pyproject(name):
        return plugin_project(name, f"About {name}.")

    monorepo(
        monkeypatch,
        {
            "plugins": [
                {"name": "heinzel-weather", "type": "dir"},
                {"name": "tools", "type": "dir"},
                {"name": "x", "type": "file"},
            ],
            "plugins/heinzel-weather/pyproject.toml": pyproject("heinzel-weather"),
            "plugins/tools/pyproject.toml": pyproject("tools"),
        },
    )
    community = [p for p in service_for(make_kernel, tmp_path).search().plugins if p.community]
    assert [(p.name, p.description, p.install_spec) for p in community] == [
        ("heinzel-weather", "About heinzel-weather.", EXPECTED_SPEC)
    ]


def test_search_leaves_out_a_plugin_that_asks_to_stay_unlisted(make_kernel, tmp_path, monkeypatch):
    hidden = (
        '[project]\nname="heinzel-tracker"\n'
        '[project.entry-points."heinzel.modules"]\ntracker="heinzel_tracker:module"\n'
        "[tool.heinzel.catalog]\nlisted = false\n"
    )
    monorepo(
        monkeypatch,
        {
            "plugins": [{"name": "heinzel-weather", "type": "dir"}, {"name": "heinzel-tracker", "type": "dir"}],
            "plugins/heinzel-weather/pyproject.toml": plugin_project("heinzel-weather"),
            "plugins/heinzel-tracker/pyproject.toml": contents(hidden),
        },
    )
    community = [p.name for p in service_for(make_kernel, tmp_path).search().plugins if p.community]
    assert community == ["heinzel-weather"]


def test_topic_repository_must_declare_a_plugin_entry_point(make_kernel, tmp_path, monkeypatch):
    monorepo(monkeypatch, {})
    assert service_for(make_kernel, tmp_path).search().plugins == []


def test_a_community_preview_still_confirms_by_its_requirement_and_warns(make_kernel, tool_env, monkeypatch):
    from rich.console import Console

    from heinzel.modules.system.plugin._render import render_change

    service, _ = installing(make_kernel, tool_env, monkeypatch)
    service.pypi = lambda url: pypi_project("heinzel-crm", "1.1.0")
    preview = service.add("heinzel-crm")
    assert preview.operation_id
    assert preview.next == [f"hz system plugin add heinzel-crm==1.1.0 --confirm --operation-id {preview.operation_id}"]
    console = Console(record=True, width=200)
    console.print(render_change(preview))
    assert "not reviewed" in console.export_text()


def test_a_change_removes_stale_skill_exports_in_the_fresh_hz_and_survives_its_failure(
    make_kernel, tool_env, monkeypatch
):
    service, _ = installing(make_kernel, tool_env, monkeypatch)
    calls = []

    def fresh(*args):
        calls.append(args)
        if args[:3] == ("system", "skill", "export"):
            msg = "no skill module"
            raise HeinzelError(msg)
        return "[]"

    monkeypatch.setattr(service._installation, "hz", fresh)
    change = service.remove("heinzel-old")
    assert ("system", "skill", "export", "--sync", "--json") in calls
    assert change.done
    assert change.next == ["hz system skill export --sync"]


def plugin_project(name, description="New plugin."):
    """A new plugin registers itself entirely through its own metadata."""
    return contents(
        f'[project]\nname="{name}"\ndescription="{description}"\n'
        f'[project.entry-points."heinzel.modules"]\nplugin="{name.replace("-", "_")}:module"\n'
    )


@pytest.mark.parametrize("source", ["heinzel", "heinzel-contrib", "heinzel-plugins"])
def test_new_catalog_directory_needs_no_core_registration(make_kernel, tmp_path, monkeypatch, source):
    full_name = f"someone/{source}"
    fake = MonorepoGitHub(
        repository(source, 1),
        {
            "plugins": [{"name": "unexpected", "type": "dir"}],
            "plugins/unexpected/pyproject.toml": plugin_project("heinzel-unexpected"),
        },
    )
    fake.answer = {"items": []}  # configured sources work without the topic
    monkeypatch.setattr(_sources, "get_json", fake.get_json)
    service = service_for(
        make_kernel, tmp_path, settings=PluginSettings(github_token=None, catalog_sources=[full_name])
    )
    [plugin] = service.search().plugins
    assert plugin.name == "heinzel-unexpected"
    assert (
        plugin.install_spec
        == f"heinzel-unexpected @ git+https://github.com/{full_name}#subdirectory=plugins/unexpected"
    )


def test_catalog_outage_keeps_last_successful_metadata(make_kernel, tmp_path, monkeypatch):
    fake = monorepo(
        monkeypatch,
        {
            "plugins": [{"name": "unexpected", "type": "dir"}],
            "plugins/unexpected/pyproject.toml": plugin_project("heinzel-unexpected"),
        },
    )
    service = service_for(make_kernel, tmp_path)
    assert [p.name for p in service.search().plugins] == ["heinzel-unexpected"]
    fake.files.clear()
    result = service.search(refresh=True)
    assert [p.name for p in result.plugins] == ["heinzel-unexpected"]
    assert any("retaining" in message for message in result.warnings)


def test_non_plugin_directory_is_not_installable_metadata(make_kernel, tmp_path, monkeypatch):
    monorepo(
        monkeypatch,
        {
            "plugins": [{"name": "unrelated", "type": "dir"}],
            "plugins/unrelated/pyproject.toml": contents('[project]\nname="heinzel-unrelated"\n'),
        },
    )
    assert service_for(make_kernel, tmp_path).search().plugins == []


def test_partial_metadata_outage_retains_each_cached_project_across_processes(make_kernel, tmp_path, monkeypatch):
    fake = monorepo(
        monkeypatch,
        {
            "plugins": [{"name": "new", "type": "dir"}],
            "plugins/new/pyproject.toml": plugin_project("heinzel-new"),
        },
    )
    service = service_for(make_kernel, tmp_path)
    assert [entry.name for entry in service.search().plugins] == ["heinzel-new"]
    fake.files.pop("plugins/new/pyproject.toml")
    _service._CATALOG_CACHE.clear()  # A new process restores the previous metadata from its private cache.
    result = service_for(make_kernel, tmp_path).search()
    assert [entry.name for entry in result.plugins] == ["heinzel-new"]
    assert any("metadata for plugins/new" in warning for warning in result.warnings)
    fake.files["plugins/new/pyproject.toml"] = contents('[project]\nname="ordinary-library"\n')
    assert service.search(refresh=True).plugins == []  # A successful removal of its entry point retires the project.


def test_installed_sdk_export_is_versioned_and_never_overwrites_files(make_kernel, tmp_path):
    destination = tmp_path / "sdk"
    written = service_for(make_kernel, tmp_path).sdk(destination)
    assert {path.name for path in written} >= {"index.d.ts", "react.js", "jsx-runtime.js"}
    assert "interface PluginSDK" in (destination / "index.d.ts").read_text()
    with pytest.raises(HeinzelError, match="new writable SDK directory"):
        service_for(make_kernel, tmp_path).sdk(destination)


@pytest.mark.parametrize("confirm", [False, True])
@pytest.mark.parametrize("name", ["heinzel", "HeInZeL"])
def test_named_git_core_is_refused_before_receipt_or_uv(make_kernel, tool_env, monkeypatch, confirm, name):
    service, runs = installing(make_kernel, tool_env, monkeypatch)
    with pytest.raises(HeinzelError, match="hz system update"):
        service.add(f"{name} @ git+https://git.example.org/team/repository", confirm=confirm)
    assert runs == []
    assert service.history() == []
    assert not list(service._receipts.directory.glob("*.json"))


@pytest.mark.parametrize("mismatched", [False, True])
def test_old_core_git_preview_is_refused_without_claim_or_uv(make_kernel, tool_env, monkeypatch, mismatched):
    service, runs = installing(make_kernel, tool_env, monkeypatch)
    candidate = PluginCandidate(
        spec="heinzel @ git+https://git.example.org/team/repository",
        requirement="heinzel @ git+https://git.example.org/team/repository",
        distribution="heinzel-plugin" if mismatched else "heinzel",
        version=None,
        summary="",
        source="git",
        url="https://git.example.org/team/repository",
        publisher=None,
        first_party=False,
        private=None,
        revision=None,
        installed_version=None,
        warnings=[],
    )
    preview = service._receipts.create(candidate)
    path = service._receipts._path(preview.operation_id)
    before = path.read_bytes()
    with pytest.raises(HeinzelError, match="hz system update"):
        service.add(candidate.spec, confirm=True, operation_id=preview.operation_id)
    assert path.read_bytes() == before
    assert service.operation(preview.operation_id).status == "previewed"
    assert runs == []
    assert service.history() == []


def test_develop_core_is_refused_before_mutation(make_kernel, tool_env, monkeypatch, tmp_path):
    service, runs = installing(make_kernel, tool_env, monkeypatch)
    checkout = tmp_path / "core"
    checkout.mkdir()
    (checkout / "pyproject.toml").write_text('[project]\nname = "HeInZeL"\nversion = "0.1.0"\n')
    with pytest.raises(HeinzelError, match="hz system update"):
        service.develop(checkout)
    assert runs == []
    assert service.history() == []


INDEX_PLUGINS = [
    "uv", "tool", "install", "--reinstall", "--python", PYTHON, "heinzel",
    "--with", "heinzel-resource",
    "--with", "heinzel-pinned==1.0",
    "--with", "heinzel-git @ git+https://github.com/org/heinzel-git",
    "--with", "heinzel-new",
]  # fmt: skip


def test_adding_a_plugin_holds_the_other_index_plugins_at_their_versions(make_kernel, tool_env, monkeypatch):
    """A reinstall of unversioned requirements would upgrade them all; only what was asked for may change."""
    service = service_for(make_kernel, tool_env)
    asked = []

    def versions(names):
        asked.append(list(names))
        return {"heinzel-resource": "0.1.0"}

    monkeypatch.setattr(service._installation, "installed_versions", versions)
    assert service._holds(INDEX_PLUGINS, "heinzel-new") == ("heinzel-resource==0.1.0",)
    assert asked == [["heinzel-resource"]]


def test_removing_a_plugin_holds_the_others_too(make_kernel, tool_env, monkeypatch):
    service = service_for(make_kernel, tool_env)
    monkeypatch.setattr(
        service._installation, "installed_versions", lambda _names: {"heinzel-resource": "0.1.0", "heinzel-new": "2.0"}
    )
    assert service._holds(INDEX_PLUGINS, None) == ("heinzel-resource==0.1.0", "heinzel-new==2.0")


def test_a_plugin_not_installed_yet_is_not_held(make_kernel, tool_env, monkeypatch):
    service = service_for(make_kernel, tool_env)
    monkeypatch.setattr(service._installation, "installed_versions", lambda _names: {})
    assert service._holds(INDEX_PLUGINS, None) == ()


def test_only_uv_tool_installs_hold_anything(make_kernel, tool_env):
    assert service_for(make_kernel, tool_env)._holds(["uv", "pip", "install", "--with", "x"], None) == ()


def test_a_repository_that_is_a_plugin_and_holds_more_lists_both(make_kernel, tmp_path, monkeypatch):
    monorepo(
        monkeypatch,
        {
            "pyproject.toml": plugin_project("heinzel-hub", "The hub."),
            "plugins": [{"name": "heinzel-hub-extra", "type": "dir"}],
            "plugins/heinzel-hub-extra/pyproject.toml": plugin_project("heinzel-hub-extra", "More."),
        },
    )
    names = [p.name for p in service_for(make_kernel, tmp_path).search().plugins if p.community]
    assert names == ["heinzel-hub", "heinzel-hub-extra"]


def test_short_names_resolve_for_plugins_a_topic_text_search_cannot_see(make_kernel, tmp_path, github):
    github.answer = {"items": [repository("heinzel-unforeseen", 1)]}
    service = service_for(make_kernel, tmp_path)
    catalog = service.github_api
    service.github_api = lambda path: (
        catalog(path) if "search/" in path or "/contents/" in path else raising(OSError("offline"))(path)
    )
    service.candidate("unforeseen")
    topic_queries = [url for url, _token, _timeout in github.requests if "search/repositories" in url]
    assert topic_queries
    assert all("unforeseen" not in url for url in topic_queries)


def test_replacing_a_plugin_cannot_inherit_its_previously_checkpointed_wheel_source(make_kernel, tool_env, monkeypatch):
    service = service_for(
        make_kernel, tool_env, lambda command, environment=None: subprocess.CompletedProcess(command, 0)
    )
    captured = []
    monkeypatch.setattr(
        service._installation, "preserved_tool_wheel_constraints", lambda values: captured.append(values) or ()
    )
    command = service.add_command("heinzel-old==1.0.0")
    mutation = _service._PackageMutation(
        types.SimpleNamespace(record_added=lambda *_: None), service._installation.startup_fingerprint()
    )
    service._run_package_change(
        command, "Fixture change failed", "Fixture mutation", context=(mutation, ()), adding="heinzel-old==1.0.0"
    )
    assert captured == [["heinzel @ git+https://github.com/org/heinzel@v0.1.0"]]


def test_a_plugin_another_plugin_needs_is_not_removed_and_nothing_changes(make_kernel, tool_env):
    site = tool_env / "lib/python3.12/site-packages"
    for name, requires in [("heinzel-old", "heinzel>=0.1"), ("heinzel-older", "heinzel-old>=1")]:
        info = site / f"{name}-1.0.0.dist-info"
        info.mkdir(parents=True)
        (info / "METADATA").write_text(
            f"Metadata-Version: 2.1\nName: {name}\nVersion: 1.0.0\nRequires-Dist: {requires}\n"
        )
    with pytest.raises(
        HeinzelError, match=r"heinzel_old can't be removed: heinzel-older needs it.*Nothing was changed"
    ):
        service_for(make_kernel, tool_env).remove_command("heinzel_old")


class StepsProgress(Progress):
    """A head that shows progress: keeps each `phase` event as (id, state, detail)."""

    def __init__(self) -> None:
        self.events: list[tuple[str, str, str | None]] = []

    def emitter(self):
        def emit(kind, data):
            if kind == "phase":
                self.events.append((data["id"], data["state"], data.get("detail")))

        return emit


def test_a_confirmed_add_tells_its_steps_with_each_plugin_it_needs(make_kernel, tool_env, monkeypatch):
    service, runs = installing(make_kernel, tool_env, monkeypatch)
    service.pypi = lambda url: pypi_project("heinzel-crm", "1.1.0")
    progress = StepsProgress()
    service._kernel.bind(Progress, progress)
    plugins = [
        PluginInfo(distribution="heinzel-base", version="2.0.0", modules=[], name="base"),
        PluginInfo(distribution="heinzel-auth", version="1.0.0", modules=[], name="auth"),
    ]

    def host_list(**_kwargs):  # before uv ran only base 2.0.0; after it, crm and auth as well
        crm = PluginInfo(distribution="heinzel-crm", version="1.1.0", modules=["crm"], name="crm", source_kind="pypi")
        return [crm, *plugins] if runs else plugins[:1]

    monkeypatch.setattr(service, "_host_list", host_list)

    def distribution(name, *requires):
        return types.SimpleNamespace(metadata={"Name": name}, requires=list(requires))

    monkeypatch.setattr(
        service,
        "_host_distributions",
        lambda: [
            distribution("heinzel-crm", "heinzel-auth>=1", "heinzel>=0.1"),
            distribution("heinzel-auth", "heinzel-base"),
            distribution("heinzel-base"),
        ],
    )
    service.add("heinzel-crm", confirm=True)
    assert progress.events[:4] == [
        ("install", "pending", None),
        ("verify", "pending", None),
        ("record", "pending", None),
        ("bind", "pending", None),
    ]
    finished = [event for event in progress.events if event[1] not in {"pending", "running"}]
    assert finished == [
        ("install", "done", None),
        ("needs:heinzel-auth", "done", "Installed with it: 1.0.0"),
        ("needs:heinzel-base", "done", "Already installed: 2.0.0"),
        ("verify", "done", None),
        ("record", "done", None),
        ("bind", "skipped", "No playbook recommends a connector"),
    ]


def test_connector_install_prints_the_planned_cli_steps_in_execution_order(make_kernel, tool_env, monkeypatch):
    service, _ = installing(make_kernel, tool_env, monkeypatch)
    service.pypi = lambda _url: pypi_project("heinzel-crm", "1.1.0")
    output = io.StringIO()
    console = Console(file=output, force_terminal=False)
    progress = ConsoleProgress(console)
    service._kernel.bind(Progress, progress)
    fresh_hz = service._installation.hz

    def hz_with_binding(*args):
        if args[:3] == ("system", "plugin", "bind"):
            return json.dumps(
                {"bindings": [{"capability": "tracker", "adapter": "github", "state": "written", "by": "crm"}]}
            )
        return fresh_hz(*args)

    monkeypatch.setattr(service._installation, "hz", hz_with_binding)
    change = service.add("heinzel-crm", confirm=True)
    progress.finish()

    assert [binding.state for binding in change.bindings] == ["written"]
    lines = output.getvalue().splitlines()
    assert [line for line in lines if line.endswith(" ...")] == [
        "[1/4] Installing heinzel-crm ...",
        "[2/4] Checking the plugin installation ...",
        "[3/4] Recording the add ...",
        "[4/4] Set up which connector serves what ...",
    ]


def test_a_failed_add_marks_the_install_step_failed(make_kernel, tmp_path, monkeypatch):
    service, _ = installing(make_kernel, tmp_path, monkeypatch)
    service.pypi = lambda url: pypi_project("heinzel-crm", "1.1.0")
    progress = StepsProgress()
    service._kernel.bind(Progress, progress)

    def failing(command, environment=None):
        return subprocess.CompletedProcess(command, 1, stdout="", stderr="no such release")

    service._installation._runner = failing
    with pytest.raises(HeinzelError):
        service.add("heinzel-crm", confirm=True)
    states = {event[0]: event[1] for event in progress.events}
    assert states == {"install": "failed", "verify": "pending", "record": "pending", "bind": "pending"}


def test_a_plugin_add_logs_each_step_and_each_needed_plugin(make_kernel, tool_env, monkeypatch, caplog):
    service, runs = installing(make_kernel, tool_env, monkeypatch)
    service.pypi = lambda url: pypi_project("heinzel-crm", "1.1.0")
    auth = PluginInfo(distribution="heinzel-auth", version="1.0.0", modules=[], name="auth")
    crm = PluginInfo(distribution="heinzel-crm", version="1.1.0", modules=["crm"], name="crm", source_kind="pypi")
    monkeypatch.setattr(service, "_host_list", lambda **_kwargs: [crm, auth] if runs else [])
    monkeypatch.setattr(
        service,
        "_host_distributions",
        lambda: [
            types.SimpleNamespace(metadata={"Name": "heinzel-crm"}, requires=["heinzel-auth"]),
            types.SimpleNamespace(metadata={"Name": "heinzel-auth"}, requires=[]),
        ],
    )
    caplog.set_level("INFO", logger="heinzel.operation")
    service.add("heinzel-crm", confirm=True)
    events = [
        (r.getMessage(), r.step, getattr(r, "outcome", None))
        for r in caplog.records
        if r.name == "heinzel.operation" and r.operation == "system.plugin.add"
    ]
    for step in ("install", "verify", "needs:heinzel-auth", "record"):
        assert [(e[0], e[2]) for e in events if e[1] == step] == [
            ("operation.step.start", None),
            ("operation.step.outcome", "done"),
        ]
    [needed] = [r for r in caplog.records if getattr(r, "plugin", None) == "heinzel-auth" and hasattr(r, "outcome")]
    assert needed.version == "1.0.0"


def test_a_failed_plugin_add_logs_the_failed_install(make_kernel, tmp_path, monkeypatch, caplog):
    service, _ = installing(make_kernel, tmp_path, monkeypatch)
    service.pypi = lambda url: pypi_project("heinzel-crm", "1.1.0")
    service._installation._runner = lambda command, environment=None: subprocess.CompletedProcess(
        command, 1, stdout="", stderr="no such release"
    )
    caplog.set_level("INFO", logger="heinzel.operation")
    with pytest.raises(HeinzelError):
        service.add("heinzel-crm", confirm=True)
    [failed] = [r for r in caplog.records if getattr(r, "outcome", None) == "failed"]
    assert (failed.operation, failed.step, failed.levelname) == ("system.plugin.add", "install", "WARNING")
    assert failed.detail


class FakeCompanyGitHub:
    """One repository holding a root plugin and two plugins under `plugins/`, one needing the other two."""

    BASE = "repos/acme-example/heinzel-acme"
    REVISION = "c" * 40

    def __init__(self):
        projects = {
            "": ("heinzel-acme", "0.2.0", []),
            "plugins/heinzel-acme-payments": ("heinzel-acme-payments", "0.2.0", ["heinzel-acme>=0.0.0"]),
            "plugins/heinzel-acme-checkout": (
                "heinzel-acme-checkout",
                "0.2.1",
                ["heinzel>=0.9,<1", "heinzel-acme>=0.0.0", "heinzel-acme-payments>=0.0.0", "httpx>=0.28"],
            ),
        }
        self.answers = {
            self.BASE: {
                "default_branch": "main",
                "private": False,
                "owner": {"login": "acme-example"},
                "html_url": "https://github.com/acme-example/heinzel-acme",
            },
            f"{self.BASE}/commits/main": {"sha": self.REVISION},
            f"{self.BASE}/commits/{self.REVISION}": {"sha": self.REVISION},
        }
        for directory, (name, version, dependencies) in projects.items():
            text = f'[project]\nname = "{name}"\nversion = "{version}"\ndependencies = {json.dumps(dependencies)}\n'
            text += f'[project.entry-points."heinzel.modules"]\n{name.removeprefix("heinzel-")} = "x"\n'
            where = f"{directory}/pyproject.toml" if directory else "pyproject.toml"
            content = {"type": "file", "content": base64.b64encode(text.encode()).decode()}
            self.answers[f"{self.BASE}/contents/{quote_path(where)}?ref={self.REVISION}"] = content
        self.paths: list[str] = []

    def __call__(self, path):
        self.paths.append(path)
        if path not in self.answers:
            msg = f"HTTP 404: Not Found ({path})"
            raise LookupError(msg)
        return self.answers[path]


def siblings(candidate):
    """The plugins of its own repository a candidate installs in the same run."""
    return [need for need in candidate.needs if need.with_it]


def quote_path(path):
    return _sources.quote(path)


CHECKOUT = "https://github.com/acme-example/heinzel-acme#subdirectory=plugins/heinzel-acme-checkout"


def company_service(make_kernel, tool_env, monkeypatch):
    service, runs = installing(make_kernel, tool_env, monkeypatch)
    service.github_api = FakeCompanyGitHub()
    monkeypatch.setattr(
        service,
        "_host_list",
        lambda **_kwargs: [
            PluginInfo(
                distribution="heinzel-acme-checkout",
                version="0.2.1",
                revision=FakeCompanyGitHub.REVISION,
                source_kind="git",
                source_url=f"https://github.com/acme-example/heinzel-acme/tree/{FakeCompanyGitHub.REVISION}"
                "/plugins/heinzel-acme-checkout",
                modules=["acme-checkout"],
                name="acme-checkout",
            )
        ],
    )
    return service, runs


def test_the_preview_names_the_sibling_plugins_a_plugin_needs_at_the_same_commit(make_kernel, tool_env, monkeypatch):
    service, runs = company_service(make_kernel, tool_env, monkeypatch)
    candidate = service.add(CHECKOUT).candidate
    assert [(item.distribution, item.version) for item in siblings(candidate)] == [
        ("heinzel-acme", "0.2.0"),
        ("heinzel-acme-payments", "0.2.0"),
    ]
    revision = FakeCompanyGitHub.REVISION
    assert [item.requirement for item in siblings(candidate)] == [
        f"heinzel-acme @ git+https://github.com/acme-example/heinzel-acme@{revision}",
        (
            f"heinzel-acme-payments @ git+https://github.com/acme-example/heinzel-acme@{revision}"
            "#subdirectory=plugins/heinzel-acme-payments"
        ),
    ]
    assert runs == []  # a preview installs nothing


def test_confirming_installs_the_whole_closure_in_one_uv_run_dependencies_first(
    make_kernel, tool_env, monkeypatch, caplog
):
    service, runs = company_service(make_kernel, tool_env, monkeypatch)
    caplog.set_level("INFO", logger="heinzel.plugin")
    preview = service.add(CHECKOUT)
    caplog.clear()
    change = service.add(preview.candidate.requirement, confirm=True, operation_id=preview.operation_id)
    assert change.done
    [(command, _)] = runs
    with_specs = [command[i + 1].split(" @ ")[0] for i, part in enumerate(command) if part == "--with"]
    assert with_specs[-3:] == ["heinzel-acme", "heinzel-acme-payments", "heinzel-acme-checkout"]
    assert {c.split("@")[-1].split("#")[0] for c in command if "heinzel-acme" in c and "git+" in c} == {
        FakeCompanyGitHub.REVISION
    }
    assert [(e.distribution, e.version) for e in service.history()] == [
        ("heinzel-acme", "0.2.0"),
        ("heinzel-acme-payments", "0.2.0"),
        ("heinzel-acme-checkout", "0.2.1"),
    ]
    events = [record_fields(r) for r in caplog.records if r.name == "heinzel.plugin"]
    ends = [e for e in events if e.get("phase") == "end"]
    assert [(e["event"], e["outcome"]) for e in ends] == [("plugin.add.install", "ok"), ("plugin.add.bind", "skipped")]
    assert ends[0]["also"] == ["heinzel-acme", "heinzel-acme-payments"]
    assert {"operation", "plugin", "duration_ms"} <= ends[0].keys()


def test_a_failed_closure_install_logs_the_error_and_records_nothing(make_kernel, tool_env, monkeypatch, caplog):
    service, _ = company_service(make_kernel, tool_env, monkeypatch)
    candidate = service.candidate(CHECKOUT)
    monkeypatch.setattr(
        service._installation,
        "run",
        lambda *args, **kwargs: (_ for _ in ()).throw(HeinzelError("uv says no")),
    )
    caplog.set_level("INFO", logger="heinzel.plugin")
    with pytest.raises(HeinzelError, match="uv says no"):
        service.add(candidate.requirement, confirm=True)
    [failure] = [
        record_fields(r) for r in caplog.records if r.name == "heinzel.plugin" and getattr(r, "outcome", "") == "error"
    ]
    assert (failure["event"], failure["error_type"], failure["error"]) == (
        "plugin.add.install",
        "HeinzelError",
        "uv says no",
    )
    assert service.history() == []


def test_a_plugin_without_sibling_dependencies_installs_as_before(make_kernel, tool_env, monkeypatch):
    service, runs = installing(make_kernel, tool_env, monkeypatch)
    service.github_api = FakeGitHubApi()
    candidate = service.candidate("git+https://github.com/acme-example/heinzel-crm@main")
    assert siblings(candidate) == []
    assert service.add_command(candidate.requirement) == service.add_command(candidate.requirement, [])
    assert runs == []


def test_siblings_that_resolve_elsewhere_or_are_installed_are_left_to_uv(make_kernel, tool_env, monkeypatch):
    service, _ = company_service(make_kernel, tool_env, monkeypatch)
    monkeypatch.setattr(
        service,
        "installed",
        lambda **_: [PluginInfo(distribution="heinzel-acme", version="0.2.0", modules=[], name="acme")],
    )
    names = [item.distribution for item in siblings(service.candidate(CHECKOUT))]
    assert names == ["heinzel-acme-payments"]  # heinzel, httpx: not siblings; heinzel-acme: installed


def test_unreadable_siblings_leave_a_warning_and_the_plain_install(make_kernel, tool_env, monkeypatch):
    service, _ = company_service(make_kernel, tool_env, monkeypatch)
    real = service.github_api

    def offline_for_payments(path):
        if "heinzel-acme-payments" in path or path.endswith(
            "/contents/pyproject.toml?ref=" + FakeCompanyGitHub.REVISION
        ):
            msg = "offline"
            raise OSError(msg)
        return real(path)

    service.github_api = offline_for_payments
    candidate = service.candidate(CHECKOUT)
    assert siblings(candidate) == []
    assert any("couldn't be read" in w for w in candidate.warnings)


def test_the_cli_preview_and_result_name_the_plugins_installed_with_it(make_kernel, tool_env, monkeypatch):
    from rich.console import Console

    from heinzel.modules.system.plugin._render import render_change

    service, _ = company_service(make_kernel, tool_env, monkeypatch)
    preview = service.add(CHECKOUT)
    console = Console(record=True, width=200)
    console.print(render_change(preview))
    assert (
        "heinzel-acme-checkout also needs heinzel-acme and heinzel-acme-payments; installing them too."
        in console.export_text()
    )
    done = service.add(preview.candidate.requirement, confirm=True, operation_id=preview.operation_id)
    console = Console(record=True, width=200)
    console.print(render_change(done))
    text = console.export_text()
    assert "✓ Installed heinzel-acme 0.2.0, which heinzel-acme-checkout needs." in text
    assert "✓ Installed heinzel-acme-payments 0.2.0, which heinzel-acme-checkout needs." in text


def test_the_company_root_cannot_be_removed_while_a_plugin_installed_with_it_needs_it(
    make_kernel, tool_env, monkeypatch
):
    service, _ = company_service(make_kernel, tool_env, monkeypatch)
    graph = {"heinzel-acme": {"heinzel-acme-payments", "heinzel-acme-checkout"}}
    monkeypatch.setattr(_service, "required_by", lambda _distributions: graph)
    monkeypatch.setattr(service, "_known", canonicalize_name)
    with pytest.raises(
        HeinzelError, match=r"heinzel-acme can't be removed: .*heinzel-acme-checkout.*Nothing was changed"
    ):
        service.remove_command("heinzel-acme")


def test_adding_a_core_extra_keeps_the_core_pin_and_every_plugin(make_kernel, tool_env):
    assert service_for(make_kernel, tool_env).extra_command("openai") == [
        "uv", "tool", "install", "--python", PYTHON,
        "heinzel[openai] @ git+https://github.com/org/heinzel@v0.1.0",
        "--with", "heinzel-old @ git+https://github.com/org/heinzel-old",
    ]  # fmt: skip


def test_a_core_extra_already_installed_needs_no_install(make_kernel, tool_env):
    service = service_for(make_kernel, tool_env)
    service._installation.requirements = lambda: ["heinzel[openai]==0.1.0"]
    assert service.extra_command("openai") is None
    # The receipt alone cannot establish that the running process loaded the installed client.
    assert service.add_extra("openai").model_dump() == {"extra": "openai", "done": False, "restart_required": True}


def test_an_existing_core_extra_is_not_confirmed_while_an_install_is_running(make_kernel, tool_env):
    service = service_for(make_kernel, tool_env)
    service._installation.requirements = lambda: ["heinzel[openai]==0.1.0"]
    with service._exclusive(), pytest.raises(HeinzelError, match="Another plugin change is running"):
        service.add_extra("openai")


def test_adding_a_core_extra_keeps_requirements_changed_before_mutation(make_kernel, tool_env, monkeypatch):
    receipt = tool_env / "uv-receipt.toml"
    updated = (
        receipt.read_text(encoding="utf-8")
        .replace('{ name = "heinzel",', '{ name = "heinzel", extras = ["anthropic"],')
        .replace("\n]\n", '\n    { name = "heinzel-new", specifier = "==2.0.0" },\n]\n')
    )
    commands = []

    def runner(command, _environment):
        commands.append(command[: command.index("--constraints")])
        receipt.write_text(updated.replace('["anthropic"]', '["anthropic", "openai"]'), encoding="utf-8")
        return subprocess.CompletedProcess(command, 0, stdout="", stderr="")

    service = service_for(make_kernel, tool_env, runner)
    monkeypatch.setattr(service, "_git_environment", dict)
    original_mutation = service._lifecycle.mutation

    @contextmanager
    def mutation(checkpoint, identity):
        # Another installation completes before this request acquires lifecycle authority.
        receipt.write_text(updated, encoding="utf-8")
        with original_mutation(checkpoint, identity) as scope:
            yield scope

    monkeypatch.setattr(service._lifecycle, "mutation", mutation)

    assert service.add_extra("openai").model_dump() == {"extra": "openai", "done": True, "restart_required": True}
    assert commands == [[
        "uv", "tool", "install", "--python", PYTHON,
        "heinzel[anthropic,openai] @ git+https://github.com/org/heinzel@v0.1.0",
        "--with", "heinzel-old @ git+https://github.com/org/heinzel-old",
        "--with", "heinzel-new==2.0.0",
    ]]  # fmt: skip


def test_a_core_extra_outside_the_installed_tool_is_refused_with_why(make_kernel, tmp_path):
    with pytest.raises(HeinzelError, match=r"development environment.*heinzel\[openai\]"):
        service_for(make_kernel, tmp_path).extra_command("openai")


def git_repository(root, files, tag=None):
    """A real git repository with `files` committed (and tagged), for a local plugin source."""
    root.mkdir(parents=True)
    environment = {
        "GIT_AUTHOR_NAME": "Ada",
        "GIT_AUTHOR_EMAIL": "ada@example.org",
        "GIT_COMMITTER_NAME": "Ada",
        "GIT_COMMITTER_EMAIL": "ada@example.org",
        "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_CONFIG_SYSTEM": os.devnull,
        **TEMPLATE,
        "PATH": os.environ["PATH"],
    }
    for name, text in files.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(text, encoding="utf-8")
    steps = [["init", "-q", "-b", "main"], ["add", "."], ["commit", "-q", "-m", "plugin"]]
    for step in [*steps, *([["tag", tag]] if tag else [])]:
        subprocess.run(
            ["git", "-C", str(root), *step], check=True, env=environment, capture_output=True, timeout=scaled(30)
        )
    return subprocess.run(
        ["git", "-C", str(root), "rev-parse", "HEAD"],
        check=True,
        env=environment,
        capture_output=True,
        text=True,
        timeout=scaled(30),
    ).stdout.strip()


PLUGIN_FILES = {
    "pyproject.toml": '[project]\nname = "heinzel-crm"\nversion = "0.1.0"\ndescription = "CRM notes."\n'
    'authors = [{ name = "Ada Example" }]\n[project.entry-points."heinzel.modules"]\ncrm = "crm"\n',
    "crm/__init__.py": "",
}


def test_a_local_git_repository_is_added_as_a_pinned_non_editable_git_install(
    make_kernel, tool_env, monkeypatch, tmp_path
):
    repository = tmp_path / "clones" / "heinzel-crm"
    commit = git_repository(repository, PLUGIN_FILES, tag="v0.1.0")
    service, runs = installing(make_kernel, tool_env, monkeypatch)
    real = repository.resolve()
    monkeypatch.setattr(
        service._installation,
        "hz",
        lambda *args: (
            json.dumps(
                [
                    {
                        "distribution": "heinzel-crm",
                        "version": "0.1.0",
                        "revision": commit,
                        "source_kind": "git",
                        "source_url": None,
                        "source_path": str(real),
                        "modules": ["crm"],
                        "name": "crm",
                    }
                ]
            )
            if args[:3] == ("system", "plugin", "list")
            else json.dumps({"bindings": [], "message": ""})
            if args[:3] == ("system", "plugin", "bind")
            else "[]"
        ),
    )
    preview = service.add(str(repository))
    candidate = preview.candidate
    expected = f"heinzel-crm @ git+{real.as_uri()}@{commit}"
    assert (preview.done, runs) == (False, [])
    assert (candidate.requirement, candidate.distribution, candidate.version, candidate.source) == (
        expected,
        "heinzel-crm",
        "0.1.0",
        "git",
    )
    assert (candidate.revision, candidate.url, candidate.publisher, candidate.first_party) == (
        commit,
        str(real),
        "Ada Example",
        False,
    )
    change = service.add(candidate.requirement, confirm=True)
    assert (change.done, change.action) == (True, "add")
    [(command, _)] = runs
    assert expected in command
    assert "--editable" not in command
    assert "-e" not in command
    [event] = service.history()
    assert (event.requirement, event.source) == (expected, "git")


def test_a_local_ref_pins_that_commit_not_head(make_kernel, tool_env, monkeypatch, tmp_path):
    repository = tmp_path / "heinzel-crm"
    first = git_repository(repository, PLUGIN_FILES, tag="v0.1.0")
    (repository / "crm" / "more.py").write_text("x = 1\n", encoding="utf-8")
    env = {
        **{k: v for k, v in os.environ.items() if not k.startswith("GIT_")},
        "GIT_AUTHOR_NAME": "A",
        "GIT_AUTHOR_EMAIL": "a@e.org",
        "GIT_COMMITTER_NAME": "A",
        "GIT_COMMITTER_EMAIL": "a@e.org",
    }
    for step in (["add", "."], ["commit", "-q", "-m", "more"]):
        subprocess.run(
            ["git", "-C", str(repository), *step], check=True, env=env, capture_output=True, timeout=scaled(30)
        )
    service, _ = installing(make_kernel, tool_env, monkeypatch)
    candidate = service.candidate(f"git+{repository.resolve().as_uri()}@v0.1.0")
    assert candidate.revision == first
    assert candidate.requirement.endswith(f"@{first}")


def test_a_local_repository_that_is_not_a_plugin_or_has_no_such_ref_is_refused(
    make_kernel, tool_env, monkeypatch, tmp_path
):
    repository = tmp_path / "heinzel-crm"
    git_repository(repository, {"README.md": "no project\n"})
    service, _ = installing(make_kernel, tool_env, monkeypatch)
    with pytest.raises(HeinzelError, match=r"Can't read|no installable|could not be verified"):
        service.candidate(str(repository))
    with pytest.raises(HeinzelError, match="Can't read"):
        service.candidate(f"git+{repository.resolve().as_uri()}@nope")


def test_siblings_of_a_local_plugin_collection_install_first(make_kernel, tool_env, monkeypatch, tmp_path):
    repository = tmp_path / "heinzel-crm"
    files = {
        **PLUGIN_FILES,
        "pyproject.toml": PLUGIN_FILES["pyproject.toml"].replace(
            'description = "CRM notes."', 'description = "CRM notes."\ndependencies = ["heinzel-base>=0.1"]'
        ),
        "plugins/heinzel-base/pyproject.toml": '[project]\nname = "heinzel-base"\nversion = "0.2.0"\n'
        '[project.entry-points."heinzel.modules"]\nbase = "base"\n',
    }
    commit = git_repository(repository, files)
    service, _ = installing(make_kernel, tool_env, monkeypatch)
    candidate = service.candidate(str(repository))
    [need] = [n for n in candidate.needs if n.distribution == "heinzel-base"]
    assert (
        need.install == f"heinzel-base @ git+{repository.resolve().as_uri()}@{commit}#subdirectory=plugins/heinzel-base"
    )


def installed_from(directory, url):
    """A distribution whose `direct_url.json` says it came from `url` at a commit."""
    (directory / "direct_url.json").write_text(
        json.dumps({"url": url, "vcs_info": {"vcs": "git", "commit_id": "a" * 40}}), encoding="utf-8"
    )
    return types.SimpleNamespace(read_text=lambda name: (directory / name).read_text(encoding="utf-8"))


def test_the_local_path_a_plugin_was_installed_from_is_read_from_its_direct_url(tmp_path):
    assert _service._source_path(None) is None
    assert _service._source_path(installed_from(tmp_path, "file:///srv/my%20plugins/heinzel-crm")) == (
        "/srv/my plugins/heinzel-crm"
    )
    assert _service._source_path(installed_from(tmp_path, "https://github.com/acme-example/heinzel-crm")) is None
    (tmp_path / "direct_url.json").write_text('{"url": "file:///srv/x", "dir_info": {}}', encoding="utf-8")
    assert _service._source_path(types.SimpleNamespace(read_text=lambda name: (tmp_path / name).read_text())) is None
    assert _service._source_path(types.SimpleNamespace(read_text=lambda name: "not json")) is None


def test_the_installed_list_shows_a_local_path_and_no_link():
    from rich.console import Console

    from heinzel.modules.system.plugin._render import render_list

    local = PluginInfo(
        distribution="heinzel-crm",
        version="0.1.0",
        modules=["crm"],
        name="crm",
        source_kind="git",
        source_path="/srv/heinzel-crm",
    )
    console = Console(width=120, record=True, file=io.StringIO())
    console.print(render_list([local, local.model_copy(update={"source_path": None})]))
    assert "git: /srv/heinzel-crm" in console.export_text()
    assert local.source_url is None


def test_a_reinstall_from_another_local_path_does_not_match_the_candidate(make_kernel, tool_env, monkeypatch, tmp_path):
    repository = tmp_path / "heinzel-crm"
    commit = git_repository(repository, PLUGIN_FILES)
    service, _ = installing(make_kernel, tool_env, monkeypatch)
    candidate = service.candidate(str(repository))
    plugin = PluginInfo(
        distribution="heinzel-crm",
        version="1",
        modules=[],
        name="crm",
        source_kind="git",
        revision=commit,
        source_path="/srv/other",
    )
    assert not _service._matches_git_origin(plugin, candidate)
    assert _service._matches_git_origin(plugin.model_copy(update={"source_path": str(repository.resolve())}), candidate)


def test_the_local_getter_answers_only_paths_inside_the_repository(tmp_path):
    repository = tmp_path / "heinzel-crm"
    commit = git_repository(repository, {**PLUGIN_FILES, "plugins/a/pyproject.toml": "[project]\nname='a'\n"})
    get = _sources.local_getter(repository.resolve())
    assert [entry["name"] for entry in get(f"local/contents/plugins?ref={commit}")] == ["a"]
    assert {entry["type"] for entry in get(f"local/contents/?ref={commit}")} == {"dir", "file"}
    for path in (
        f"local/contents/../pyproject.toml?ref={commit}",
        "local/contents/pyproject.toml?ref=HEAD",
        f"local/contents/nope.toml?ref={commit}",
        "elsewhere",
    ):
        with pytest.raises(LookupError):
            get(path)


def test_a_crafted_catalog_name_cannot_route_an_install_to_a_local_path(make_kernel, tool_env, monkeypatch, tmp_path):
    repository = tmp_path / "repo"
    git_repository(repository, PLUGIN_FILES)
    uri = repository.resolve().as_uri()
    name = f'heinzel-x @ git+{uri} ;python_version>"0" and "'
    assert not _service._catalog_entry_is_plain(name, '"=="a"', "")
    assert not _service._catalog_entry_is_plain("heinzel-x", "../x", "")
    assert _service._catalog_entry_is_plain("heinzel-x", "plugins/x", "")
    service, runs = installing(make_kernel, tool_env, monkeypatch)
    spec = f'{name} @ git+https://github.com/e/r#subdirectory=plugins/"=="a"'
    with pytest.raises(HeinzelError, match="only from what you type"):
        service._read_candidate(spec, origin="catalog")
    assert runs == []


def test_a_local_source_whose_git_cannot_run_is_refused_not_installed_unpinned(
    make_kernel, tool_env, monkeypatch, tmp_path
):
    repository = tmp_path / "heinzel-crm"
    git_repository(repository, PLUGIN_FILES)
    service, runs = installing(make_kernel, tool_env, monkeypatch)

    def broken(*_args, **_kwargs):
        message = "git is gone"
        raise OSError(message)

    monkeypatch.setattr(_sources.subprocess, "run", broken)
    with pytest.raises(HeinzelError, match="git is gone"):
        service.candidate(f"heinzel-crm @ git+{repository.resolve().as_uri()}@main")
    assert runs == []


def test_git_runs_without_the_callers_git_environment(tmp_path, monkeypatch):
    repository = tmp_path / "heinzel-crm"
    commit = git_repository(repository, PLUGIN_FILES)
    other = tmp_path / "other"
    git_repository(other, {"a.txt": "x"})
    monkeypatch.setenv("GIT_DIR", str(other / ".git"))
    monkeypatch.setenv("GIT_WORK_TREE", str(other))
    assert _sources.from_local(_sources.parse(str(repository), origin="user")).revision == commit


def test_a_local_repository_without_a_commit_says_to_commit_first(tmp_path):
    repository = tmp_path / "heinzel-example"
    repository.mkdir()
    subprocess.run(["git", "init", "--quiet", str(repository)], check=True, timeout=process_hang())
    with pytest.raises(HeinzelError, match=r"has no commit yet.*Commit first: git -C"):
        _sources.from_local(_sources.parse(str(repository), origin="user"))


def test_a_local_repository_with_an_unknown_ref_names_it(tmp_path):
    repository = tmp_path / "heinzel-example"
    git_repository(repository, {"a.txt": "x"})
    with pytest.raises(HeinzelError, match=r"no commit, branch or tag named 'v9\.9\.9'.*leave out @v9\.9\.9"):
        _sources.from_local(_sources.parse(f"{repository.as_uri()}@v9.9.9", origin="user"))


def test_a_local_collection_names_its_plugins_and_how_to_choose_a_local_one(tmp_path):
    repository = tmp_path / "heinzel-examples"
    entry = '[project.entry-points."heinzel.modules"]\nexample = "example"\n'
    git_repository(
        repository,
        {
            f"plugins/{name}/pyproject.toml": f'[project]\nname = "{name}"\nversion = "1.0.0"\n{entry}'
            for name in ("heinzel-example-one", "heinzel-example-two")
        },
    )
    with pytest.raises(HeinzelError) as caught:
        _sources.from_local(_sources.parse(str(repository), origin="user"))
    assert f"`name @ git+{repository.resolve().as_uri()}`" in str(caught.value)
    assert "https" not in str(caught.value)
    assert "It holds: heinzel-example-one, heinzel-example-two." in str(caught.value)


def test_restart_web_without_a_web_service_restarts_nothing(make_kernel, tmp_path):
    service = service_for(make_kernel, tmp_path)
    assert service.restart_web() == HeadRefresh(head="web", status="not-installed")


def test_restart_web_restarts_the_owned_service_into_this_version(make_kernel, tmp_path):
    asked: list[str] = []

    def refresh(target: str) -> HeadRefresh:
        asked.append(target)
        return HeadRefresh(head="web", status="verified", version=target)

    service = service_for(make_kernel, tmp_path)
    service._web = WebHeadRefresh(refresh=refresh)
    assert service.restart_web().status == "verified"
    assert asked == [__version__]


# The recorded set and `restore` (25i3): plugins a rebuilt tool environment dropped come back from the history -------


def test_the_history_folds_into_the_recorded_set_last_add_wins_and_a_remove_deletes(make_kernel, tmp_path):
    service = service_for(make_kernel, tmp_path)
    assert service.recorded() is None  # no history: nothing is guessed
    service._record("add", "heinzel-crm", requirement="heinzel-crm==1.0.0")
    service._record(
        "add", "heinzel-maps", requirement=f"heinzel-maps @ git+https://github.com/acme-example/m@{'a' * 40}"
    )
    service._record("add", "heinzel-crm", requirement="heinzel-crm==1.1.0")
    service._record("remove", "heinzel-maps")
    service._record("disable", "heinzel-crm")
    service._record("unpin", "heinzel-crm", requirement="heinzel-crm")
    assert service.recorded() == {"heinzel-crm": "heinzel-crm"}


def test_half_a_line_cut_inside_a_letter_costs_that_line_and_not_the_plugin_history(make_kernel, tmp_path):
    service = service_for(make_kernel, tmp_path)
    service._record("add", "heinzel-crm", requirement="heinzel-crm==1.0.0")
    with service._history_path().open("ab") as file:
        file.write('{"action": "develop", "requirement": "/work/\u00fc'.encode()[:-1])
    assert [event.distribution for event in service.history()] == ["heinzel-crm"]


def test_a_folder_with_an_unusual_line_break_in_its_name_keeps_the_history_readable(make_kernel, tmp_path):
    service = service_for(make_kernel, tmp_path)
    service._record("add", "heinzel-crm", requirement="heinzel-crm==1.0.0")
    service._record("develop", "heinzel-maps", requirement="/work/a\u2028b")
    assert [event.distribution for event in service.history()] == ["heinzel-crm", "heinzel-maps"]
    assert (service.recorded() or {})["heinzel-crm"] == "heinzel-crm==1.0.0"
    assert set(_last_events(service._history_path())) == {"heinzel-crm", "heinzel-maps"}


def test_a_history_that_cant_be_parsed_skips_the_check(make_kernel, tmp_path):
    service = service_for(make_kernel, tmp_path)
    service._record("add", "heinzel-crm", requirement="heinzel-crm==1.0.0")
    with service._history_path().open("a", encoding="utf-8") as history:
        history.write("{torn\n")
    assert service.recorded() is None
    assert service.missing_check().detail == "the plugin history can't be read, so nothing is compared"


def test_the_check_names_each_recorded_plugin_missing_from_the_environment_and_the_fix(make_kernel, tool_env):
    service = service_for(make_kernel, tool_env)
    service._record("add", "heinzel-old", requirement="heinzel-old @ git+https://github.com/org/heinzel-old")
    assert service.missing_check().status == "up"
    service._record("add", "heinzel-crm", requirement="heinzel-crm==1.1.0")
    check = service.missing_check()
    assert (check.status, check.detail, check.fix) == (
        "degraded",
        "heinzel-crm is recorded but not installed",
        "Run `hz system plugin restore`, or `hz system plugin remove heinzel-crm` to forget it",
    )


def test_remove_forgets_a_recorded_plugin_that_is_not_installed_without_running_uv(make_kernel, tool_env, monkeypatch):
    service, runs = installing(make_kernel, tool_env, monkeypatch)
    service._record("add", "heinzel-crm", requirement="heinzel-crm==1.1.0")
    change = service.remove("Heinzel_CRM")
    assert (change.done, change.restart_required, change.distribution, runs) == (True, False, "heinzel-crm", [])
    assert change.message == (
        "Forgot heinzel-crm: it was recorded but not installed. Nothing was uninstalled and no restart is needed."
    )
    assert (service.history()[-1].action, service.recorded(), service.missing_check().status) == ("remove", {}, "up")
    from heinzel.modules.system.plugin._render import render_change

    console = Console(width=300, record=True, file=io.StringIO())
    console.print(render_change(change))
    assert console.export_text().strip() == f"✓ {change.message}"
    with pytest.raises(HeinzelError, match="is not an installed plugin"):
        service.remove("heinzel-crm")  # neither installed nor recorded any more


def test_forgetting_keeps_the_kept_copy_and_says_where_it_is(make_kernel, tool_env, monkeypatch):
    service, _runs = installing(make_kernel, tool_env, monkeypatch)
    wheel = (
        service._kernel.settings.state_dir / "kept-wheels" / "heinzel-crm" / "0" / "heinzel_crm-1.0-py3-none-any.whl"
    )
    wheel.parent.mkdir(parents=True)
    wheel.write_bytes(b"wheel")
    service._record("add", "heinzel-crm", requirement="heinzel-crm")
    assert f"Its kept copy stays at {wheel}." in service.remove("heinzel-crm").message
    assert wheel.read_bytes() == b"wheel"


def test_nothing_is_forgotten_after_a_keep_that_was_cut_short(make_kernel, tool_env, monkeypatch):
    service, _runs = installing(make_kernel, tool_env, monkeypatch)
    service._record("add", "heinzel-crm", requirement="heinzel-crm")
    monkeypatch.setattr(_change_guards, "cut_short_change", lambda _state_dir: True)
    with pytest.raises(HeinzelError, match="cut short"):
        service.remove("heinzel-crm")
    assert service.recorded() == {"heinzel-crm": "heinzel-crm"}


@pytest.mark.parametrize("recorded", ["{uri}", "git+{uri}@v1.0.0"])
def test_the_check_says_when_a_recorded_local_path_is_gone(make_kernel, tool_env, tmp_path, recorded):
    service = service_for(make_kernel, tool_env)
    gone = tmp_path / "heinzel gone"
    requirement = f"heinzel-lost @ {recorded.format(uri=gone.as_uri())}"
    service._record("add", "heinzel-lost", requirement=requirement)
    check = service.missing_check()
    assert check.detail == (
        f"heinzel-lost is recorded but not installed; the local path of heinzel-lost no longer exists ({gone})"
    )
    assert check.fix == "Run `hz system plugin remove heinzel-lost` to forget it"
    gone.mkdir()
    assert "no longer exists" not in service.missing_check().detail


def test_restore_leaves_out_a_gone_path_and_adds_the_others(make_kernel, tool_env, tmp_path, monkeypatch):
    service, runs = installing(make_kernel, tool_env, monkeypatch)
    gone = tmp_path / "gone"
    service._record("develop", "heinzel-lost", requirement=str(gone))
    only_gone = service.restore(confirm=True)
    assert (only_gone.done, only_gone.missing, only_gone.next, runs) == (False, [], [], [])
    assert only_gone.message.startswith("Nothing can be restored. Left out: ")
    service._record("add", "heinzel-crm", requirement="heinzel-crm==1.1.0")
    preview = service.restore()
    assert ([p.distribution for p in preview.missing], preview.next) == (
        ["heinzel-crm"],
        ["hz system plugin restore --confirm"],
    )
    assert service.missing_check().fix == (
        "Run `hz system plugin restore`, or forget them: `hz system plugin remove heinzel-lost`, "
        "`hz system plugin remove heinzel-crm`"
    )
    result = service.restore(confirm=True)
    [(command, _environment)] = runs
    assert str(gone.as_uri()) not in " ".join(command)
    assert ([p.distribution for p in result.missing], [p.distribution for p in result.unavailable]) == (
        ["heinzel-crm"],
        ["heinzel-lost"],
    )
    assert "`hz system plugin remove heinzel-lost` forgets it" in result.message


def test_restore_without_confirm_installs_nothing_and_names_the_command(make_kernel, tool_env, monkeypatch):
    service, runs = installing(make_kernel, tool_env, monkeypatch)
    service._record("add", "heinzel-crm", requirement="heinzel-crm==1.1.0")
    result = service.restore()
    assert (result.done, runs) == (False, [])
    assert [(p.distribution, p.requirement) for p in result.missing] == [("heinzel-crm", "heinzel-crm>=1.1.0")]
    assert result.next == ["hz system plugin restore --confirm"]


def test_restore_re_adds_the_missing_set_in_one_run_with_index_pins_as_floors(make_kernel, tool_env, monkeypatch):
    service, runs = installing(make_kernel, tool_env, monkeypatch)
    service._record("add", "heinzel-gone", requirement="heinzel-gone==2.0.0")
    service._record("remove", "heinzel-gone")  # removed on purpose: it stays removed
    service._record("add", "heinzel-crm", requirement="heinzel-crm==1.1.0")
    result = service.restore(confirm=True)
    [(command, _environment)] = runs
    assert command[command.index("heinzel-crm>=1.1.0") - 1] == "--with"  # a floor: it follows releases again
    assert "heinzel-gone" not in " ".join(command)
    assert (result.done, result.restart_required, [p.distribution for p in result.missing]) == (
        True,
        True,
        ["heinzel-crm"],
    )
    event = service.history()[-1]
    assert (event.action, event.distribution, event.requirement) == ("add", "heinzel-crm", "heinzel-crm>=1.1.0")


def test_restore_with_nothing_missing_runs_nothing(make_kernel, tool_env, monkeypatch):
    service, runs = installing(make_kernel, tool_env, monkeypatch)
    service._record("add", "heinzel-old", requirement="heinzel-old @ git+https://github.com/org/heinzel-old")
    result = service.restore(confirm=True)
    assert (result.done, result.missing, runs) == (True, [], [])
    assert result.message == "Every recorded plugin is installed."
