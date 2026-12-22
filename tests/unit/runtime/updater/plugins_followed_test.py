"""The plugin history follows every way a plugin moves, so a restore offers what was installed last (vtyej)."""

import json
from types import SimpleNamespace

import pytest

from heinzel import Settings
from heinzel.kernel import Installation
from heinzel.modules.system.plugin import _restore
from heinzel.modules.system.plugin._follow import append, follow, moved
from heinzel.modules.system.plugin._models import PluginEvent
from heinzel.modules.system.updater._update import UpdateService
from tests.unit.runtime.updater.system_announced_test import (
    CRM_COMMIT,
    CRM_REPO,
    NEW_COMMIT,
    tagged,
    tagged_news,
)

pytestmark = pytest.mark.unit

OLD, NEW = (f"heinzel-crm @ git+{CRM_REPO}@{commit}" for commit in (CRM_COMMIT, NEW_COMMIT))


def _line(name, requirement, **fields):
    """One line as released versions of hz wrote it."""
    base = {"at": "2026-12-01T10:00:00Z", "action": "add", "distribution": name, "requirement": requirement}
    return json.dumps(base | {"source": "git", "version": "0.3.0", "publisher": "someone"} | fields) + "\n"


def _tool(requirements, versions, *, settled=True):
    return SimpleNamespace(
        requirements=lambda: None if requirements is None else ["heinzel", *requirements],
        installed_versions=lambda names: {n: versions[n] for n in names if n in versions},
        startup_state_matches=lambda: settled,
        startup_fingerprint=lambda: "0" * 64,
    )


@pytest.fixture
def history(tmp_path):
    path = tmp_path / "data" / "plugins.jsonl"
    path.parent.mkdir()
    return path


def _offers(history):
    """What a restore into an empty tool asks for."""
    return {p.distribution: p.requirement for p in _restore.missing(_restore.recorded(history) or {}, set())}


def _updating(tmp_path, monkeypatch, history):
    """The update service with its data folder; its uv also writes the new commit into the receipt."""
    update, tool, _, _ = tagged(tmp_path, monkeypatch, ("0.4.0", NEW_COMMIT))
    update._follow = lambda settled: follow(tool, history, settled=settled)
    install = tool.run
    monkeypatch.setattr(tool, "run", lambda *a, **k: (install(*a, **k), _updated(tool))[1])
    return update


def _updated(tool):
    """uv's receipt after the update: the plugin at its new commit."""
    receipt = tool.prefix / "uv-receipt.toml"
    receipt.write_text(receipt.read_text().replace(CRM_COMMIT, NEW_COMMIT))


def test_an_automatic_update_of_a_pinned_plugin_is_what_a_restore_offers(tmp_path, monkeypatch, history):
    history.write_text(_line("heinzel-crm", OLD, private_repository=True))
    update = _updating(tmp_path, monkeypatch, history)
    result = update.apply_announced(tagged_news(), current="1.0.0", folder=tmp_path / "state", trial=lambda _: True)
    assert result.updated
    assert _offers(history)["heinzel-crm"] == NEW
    last = json.loads(history.read_text().splitlines()[-1])
    assert (last["action"], last["version"], last["publisher"]) in {
        ("add", "0.4.0", "someone"),
        ("add", "1.0.0", None),  # heinzel-clock, which no line named yet
    }


def test_an_update_that_was_put_back_records_nothing(tmp_path, monkeypatch, history):
    history.write_text(before := _line("heinzel-crm", OLD))
    update = _updating(tmp_path, monkeypatch, history)
    assert not update.apply_announced(
        tagged_news(), current="1.0.0", folder=tmp_path / "state", trial=lambda _: False
    ).updated
    assert history.read_text() == before


def test_the_server_start_follows_what_an_older_hz_or_the_installer_moved(tmp_path, monkeypatch, history):
    history.write_text(_line("heinzel-crm", OLD))
    update, tool, _, _ = tagged(tmp_path, monkeypatch, ("0.4.0", NEW_COMMIT))
    update._follow = lambda settled: follow(tool, history, settled=settled)
    _updated(tool)
    assert update.recover_announced(tmp_path / "state") is False
    assert _offers(history)["heinzel-crm"] == OLD  # not as last recorded: another change may be in the middle of it
    tool.record_startup_state(expected=tool.startup_fingerprint())
    assert update.recover_announced(tmp_path / "state") is False
    assert _offers(history)["heinzel-crm"] == NEW
    written = history.read_text()
    update.recover_announced(tmp_path / "state")
    assert history.read_text() == written  # nothing moved since: no line at every start


def test_a_history_that_cannot_be_written_never_fails_the_update(tmp_path, monkeypatch, history):
    update = _updating(tmp_path, monkeypatch, history)
    history.mkdir()
    assert update.apply_announced(
        tagged_news(), current="1.0.0", folder=tmp_path / "state", trial=lambda _: True
    ).updated


@pytest.mark.parametrize(
    ("known", "installed", "version", "wanted"),
    [
        ("heinzel-x==0.9.17", "heinzel-x==0.9.17", "0.9.17", None),
        ("heinzel-x>=0.9.17", "heinzel-x>=0.9.17", "0.9.17", None),
        ("heinzel-x==0.9.17", "heinzel-x>=0.9.17", "0.9.18", "heinzel-x==0.9.18"),
        ("heinzel-x", "heinzel-x", "0.9.18", "heinzel-x==0.9.18"),
        ("heinzel-x[a]==1.0", "heinzel-x[a]", "1.1", "heinzel-x[a]==1.1"),
        ("heinzel-x<2,>=1", "heinzel-x<2,>=1", "1.5", None),
        (None, "heinzel-x", "1.0", "heinzel-x==1.0"),
        ("heinzel-x @ git+https://example.test/x@main", "heinzel-x @ git+https://example.test/x@main", "3", None),
        (
            "heinzel-x @ git+https://example.test/x@aaa",
            "heinzel-x @ file:///kept/heinzel_x-1-py3-none-any.whl",
            "1",
            None,
        ),
    ],
)
def test_only_a_plugin_that_moved_gets_a_line(history, known, installed, version, wanted):
    if known:
        history.write_text(_line("heinzel-x", known))
    lines = moved(_tool([installed], {"heinzel-x": version}), history)
    assert [line.requirement for line in lines] == ([wanted] if wanted else [])
    append(history, lines)
    assert moved(_tool([installed], {"heinzel-x": version}), history) == []


def test_an_unreadable_history_or_no_uv_tool_is_left_alone(history):
    history.write_text("{ torn\n")
    assert moved(_tool(["heinzel-x"], {"heinzel-x": "1.0"}), history) == []
    history.unlink()
    assert moved(_tool(None, {}), history) == []


def test_the_system_module_gives_the_update_service_the_history_of_the_data_folder(make_kernel, tmp_path):
    settings = Settings(state_dir=tmp_path / "state", cache_dir=tmp_path / "cache", data_dir=tmp_path / "data")
    kernel = make_kernel(builtins=True, settings_=settings)
    kernel.bind(Installation, _tool(["heinzel-x"], {"heinzel-x": "1.0"}))
    kernel.resolve(UpdateService)._follow_plugins(settled=True)
    assert _offers(tmp_path / "data" / "plugins.jsonl") == {"heinzel-x": "heinzel-x>=1.0"}


def test_a_line_says_the_updater_wrote_it_and_older_lines_say_nobody_special(history):
    history.write_text(_line("heinzel-x", "heinzel-x==1.0", version="1.0"))
    append(history, moved(_tool(["heinzel-x"], {"heinzel-x": "1.1"}), history))
    events = [PluginEvent.model_validate_json(line) for line in history.read_text().splitlines()]
    assert [(event.requirement, event.recorded_by) for event in events] == [
        ("heinzel-x==1.0", None),
        ("heinzel-x==1.1", "updater"),
    ]


def test_an_unpinned_plugin_that_stayed_where_it_is_gets_no_line(history):
    pinned = _line("heinzel-x", "heinzel-x==1.0", version="1.0")
    history.write_text(pinned + _line("heinzel-x", "heinzel-x", action="unpin", version="1.0"))
    assert moved(_tool(["heinzel-x"], {"heinzel-x": "1.0"}), history) == []
    (line,) = moved(_tool(["heinzel-x"], {"heinzel-x": "1.1"}), history)
    assert (line.requirement, line.publisher) == ("heinzel-x==1.1", "someone")


def test_a_removed_plugin_stays_removed(history):
    history.write_text(_line("heinzel-x", "heinzel-x==1.0") + _line("heinzel-x", None, action="remove"))
    assert moved(_tool([], {}), history) == []
    assert _offers(history) == {}
