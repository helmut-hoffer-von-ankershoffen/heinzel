"""The plugin history, the startup record and the cost file: a failed read loses nothing."""

import errno
import json
import os
from datetime import UTC, datetime

import pytest

pytestmark = pytest.mark.unit


def test_the_plugin_history_that_can_not_be_read_or_is_cut_stops_nothing(tmp_path, failing, capsys):
    from heinzel.heads.install import excluded_plugins

    history = tmp_path / "plugins.jsonl"
    standard = {"heinzel", "heinzel-x", "heinzel-y"}
    assert excluded_plugins(history) == set()  # missing: no removals
    history.write_text(
        json.dumps({"action": "add", "distribution": "heinzel-x"}) + '\n{"at":"2026","action":"remove","distribu',
        encoding="utf-8",
    )
    assert excluded_plugins(history, standard, lambda: {"heinzel-x"}) == {"heinzel-y"}  # base: the installer stopped
    assert "hz system plugin add heinzel-y" in capsys.readouterr().err
    assert excluded_plugins(history, standard, set) == set()  # a new machine: nothing to go by
    history.write_text(json.dumps({"action": "remove", "distribution": "heinzel-y"}) + "\n", encoding="utf-8")
    assert excluded_plugins(history, standard, lambda: {"heinzel-x"}) == {"heinzel-y"}  # a whole history: as before
    failing(history, "ETIMEDOUT", -1)
    assert excluded_plugins(history, standard, lambda: {"heinzel-x"}) == {"heinzel-y"}  # unreadable: as installed
    assert excluded_plugins(history, standard, set) == set()


def test_a_plugin_history_cut_inside_a_letter_does_not_stop_the_installer(tmp_path, capsys):
    from heinzel.heads.install import excluded_plugins

    history = tmp_path / "plugins.jsonl"
    removed = json.dumps({"action": "remove", "distribution": "heinzel-y"}) + "\n"
    history.write_bytes((removed + '{"action":"develop","requirement":"/work/\u00fc').encode()[:-1])
    standard = {"heinzel", "heinzel-x", "heinzel-y"}
    assert excluded_plugins(history, standard, lambda: {"heinzel-x"}) == {"heinzel-y"}
    assert not capsys.readouterr().err  # nothing is left out because of the half line


def test_a_folder_with_an_unusual_line_break_leaves_no_plugin_out(tmp_path, capsys):
    from heinzel.heads.install import excluded_plugins

    history = tmp_path / "plugins.jsonl"
    event = {"action": "develop", "requirement": "/work/one\u2028two", "distribution": "heinzel-x"}
    history.write_text(json.dumps(event, ensure_ascii=False) + "\n", encoding="utf-8")
    assert excluded_plugins(history, {"heinzel", "heinzel-x"}) == set()
    assert not capsys.readouterr().err


def test_one_failed_open_of_the_startup_record_stops_before_the_reinstall(tmp_path, monkeypatch):
    from heinzel import HeinzelError
    from heinzel.services.install import _continuity_records as records

    tool = tmp_path / "tool"
    tool.mkdir()
    (tool / records.RECORD).write_text("generation-1", encoding="utf-8")
    (tool / records.RECORD).chmod(0o600)
    assert records.kept_records(tool / "missing") == {}
    assert records.kept_records(tool) == {records.RECORD: b"generation-1"}
    real = os.open

    def opened(path, *args, **kwargs):
        if path == records.RECORD:
            raise OSError(errno.EIO, "Input/output error", path)
        return real(path, *args, **kwargs)

    monkeypatch.setattr(os, "open", opened)
    with pytest.raises(HeinzelError, match="not started"):  # base: left out, and gone for good after uv
        records.kept_records(tool)


def test_the_cost_file_cut_keeps_a_line_of_a_newer_hz(tmp_path):
    from heinzel import Settings
    from heinzel.modules.ai import _usage as usage
    from heinzel.spec._ai_access import UsageEntry

    ledger = usage.UsageLedger(Settings(state_dir=tmp_path), None)
    ledger.path.parent.mkdir(parents=True)
    entry = UsageEntry(at=datetime.now(UTC), cause="chat", input_tokens=1)
    newer = json.dumps({**json.loads(entry.model_dump_json()), "cause": "Meeting Room", "cost_usd": 9.0})
    ledger.path.write_text("\n".join([entry.model_dump_json()] * 5 + [newer, "{torn"]) + "\n", encoding="utf-8")
    ledger._prune()
    lines = ledger.path.read_text(encoding="utf-8").splitlines()
    assert newer in lines  # base: 6 lines, then 5
    assert len(lines) == 6
