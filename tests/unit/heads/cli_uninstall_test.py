import io
import json
from pathlib import Path

import pytest

from heinzel import HeinzelError
from heinzel.heads.cli import _uninstall
from heinzel.kernel import OfflineUninstall, UninstallResult

pytestmark = pytest.mark.unit

APP = Path("/Users/ada/Applications/Heinzelmaennchen.app")
PLAN = _uninstall.Plan((("data", Path("/Users/ada/data")), ("configuration", Path("/Users/ada/hz.toml"))), None)


class Service(OfflineUninstall):
    def __init__(self, error=None):
        self.calls, self.error = 0, error

    def uninstall(self, *, on_recovery=None):
        self.calls += 1
        if on_recovery is not None:
            on_recovery("python3 recover.py")
        if self.error is not None:
            raise self.error
        return UninstallResult(daemon_removed=True, web_removed=False)


class Maintenance:
    def __init__(self, service):
        self.service = service

    def resolve_builtin_service(self, kind, owner):
        assert (kind, owner) == (OfflineUninstall, "system")
        return self.service


class Terminal(io.StringIO):
    def isatty(self):
        return True


@pytest.fixture
def host(monkeypatch):
    """A fake maintenance port and plan; fails the test if a preview-only call reaches the removal."""
    service = Service()
    boots = []

    def boot(**options):
        boots.append(options)
        return Maintenance(service)

    monkeypatch.setattr(_uninstall, "boot", boot)
    monkeypatch.setattr(_uninstall, "plan", lambda: PLAN)
    service.boots = boots
    return service


def at_terminal(monkeypatch, answer):
    monkeypatch.setattr("sys.stdin", Terminal(answer))
    monkeypatch.setattr("sys.stderr", error := Terminal())
    return error


def test_dry_run_shows_what_goes_and_stays_and_changes_nothing(host, capsys):
    assert _uninstall.main(["--dry-run"]) == 0

    out = capsys.readouterr().out
    assert host.calls == 0
    assert host.boots == []
    assert "This removes:" in out
    assert "  - data: /Users/ada/data" in out
    assert "  - configuration: /Users/ada/hz.toml" in out
    assert "saved credentials in your keychain" in out
    assert out.endswith("Nothing was changed.\n")


def test_dry_run_json_is_one_object_that_says_nothing_was_removed(host, capsys):
    assert _uninstall.main(["--dry-run", "--format", "json"]) == 0

    preview = json.loads(capsys.readouterr().out)
    assert host.calls == 0
    assert preview["dry_run"] is True
    assert preview["removed"] is False
    assert preview["kept"][0] == {"what": "data", "path": "/Users/ada/data"}
    assert preview["desktop_app"] is None


def test_dry_run_names_the_desktop_app_and_how_to_remove_it_first(host, monkeypatch, capsys):
    monkeypatch.setattr(_uninstall, "plan", lambda: _uninstall.Plan(PLAN.kept, APP))

    assert _uninstall.main(["--dry-run"]) == 0

    out = capsys.readouterr().out
    assert f"The desktop app at {APP} is not removed" in out
    assert "run `hz app uninstall` first" in out


def test_dry_run_fails_without_removal_when_the_configuration_cannot_be_read(host, monkeypatch, capsys):
    def broken():
        msg = "hz.toml is invalid."
        raise HeinzelError(msg)

    monkeypatch.setattr(_uninstall, "plan", broken)

    assert _uninstall.main(["--dry-run"]) == 1

    captured = capsys.readouterr()
    assert host.calls == 0
    assert captured.out == ""
    assert "nothing was changed. hz.toml is invalid." in captured.err


@pytest.mark.parametrize("answer", ["n\n", "\n", "", "maybe\n"])
def test_a_terminal_is_asked_and_anything_but_yes_removes_nothing(host, monkeypatch, capsys, answer):
    error = at_terminal(monkeypatch, answer)

    assert _uninstall.main([]) == 1

    assert host.calls == 0
    assert host.boots == []
    assert "This removes:" in error.getvalue()
    assert "Uninstall Heinzel now? [y/N] " in error.getvalue()
    assert error.getvalue().endswith("Nothing was removed.\n")
    assert capsys.readouterr().out == ""


def test_yes_at_a_terminal_removes_and_says_where_everything_kept_is(host, monkeypatch, capsys):
    error = at_terminal(monkeypatch, "Y\n")

    assert _uninstall.main([]) == 0

    out = capsys.readouterr().out
    assert host.calls == 1
    assert host.boots == [{"builtin_only": True, "cwd": Path.home(), "maintenance": True}]
    assert "Offline recovery if interrupted: python3 recover.py" in error.getvalue()
    assert out.startswith("Heinzel was uninstalled.")
    assert "Kept:\n  - data: /Users/ada/data" in out
    assert out.endswith("Install again any time with `uvx heinzel@latest`.\n")


def test_the_yes_option_skips_the_question_at_a_terminal(host, monkeypatch):
    error = at_terminal(monkeypatch, "")

    assert _uninstall.main(["--yes"]) == 0

    assert host.calls == 1
    assert "Uninstall Heinzel now?" not in error.getvalue()


def test_a_script_is_never_asked(host, capsys):
    assert _uninstall.main([]) == 0

    captured = capsys.readouterr()
    assert host.calls == 1
    assert "Uninstall Heinzel now?" not in captured.err
    assert captured.out.startswith("Heinzel was uninstalled.")


@pytest.mark.parametrize("arguments", [["--json"], ["--format", "json"]])
def test_json_removal_prints_exactly_the_result_reads_no_plan_and_never_asks(host, monkeypatch, capsys, arguments):
    def unread():
        msg = "a JSON removal reads nothing extra"
        raise AssertionError(msg)

    monkeypatch.setattr(_uninstall, "plan", unread)
    error = at_terminal(monkeypatch, "n\n")

    assert _uninstall.main(arguments) == 0

    assert host.calls == 1
    assert "Uninstall Heinzel now?" not in error.getvalue()
    expected = UninstallResult(daemon_removed=True, web_removed=False).model_dump_json() + "\n"
    assert capsys.readouterr().out == expected


def test_after_removal_the_leftover_desktop_app_is_named_with_a_way_forward(host, monkeypatch, capsys):
    monkeypatch.setattr(_uninstall, "plan", lambda: _uninstall.Plan(PLAN.kept, APP))

    assert _uninstall.main([]) == 0

    assert f"The desktop app is still at {APP} and no longer works. Move it to the Trash" in capsys.readouterr().out


def test_an_unreadable_plan_does_not_block_the_removal(host, monkeypatch, capsys):
    def broken():
        msg = "unreadable"
        raise OSError(msg)

    monkeypatch.setattr(_uninstall, "plan", broken)

    assert _uninstall.main([]) == 0

    out = capsys.readouterr().out
    assert host.calls == 1
    assert "Kept:" not in out
    assert out.startswith("Heinzel was uninstalled.")


def test_a_failed_removal_reports_the_error_and_exits_one(monkeypatch, capsys):
    service = Service(HeinzelError("Offline removal needs inspection."))
    monkeypatch.setattr(_uninstall, "boot", lambda **_options: Maintenance(service))
    monkeypatch.setattr(_uninstall, "plan", lambda: PLAN)

    assert _uninstall.main(["--yes"]) == 1

    captured = capsys.readouterr()
    assert captured.out == ""
    assert "Heinzel was not fully uninstalled. Offline removal needs inspection." in captured.err


def test_plan_reads_the_configured_folders_and_existing_configuration_only(tmp_path, monkeypatch):
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setattr(Path, "home", lambda: home)
    monkeypatch.setattr(_uninstall, "_desktop", lambda: APP)
    before = sorted(home.rglob("*"))

    found = _uninstall.plan()

    assert [what for what, _ in found.kept][:4] == ["data", "state and recovery history", "logs", "cache"]
    assert all(path.is_file() for what, path in found.kept if what == "configuration")
    assert found.desktop == APP
    assert sorted(home.rglob("*")) == before


@pytest.mark.parametrize("arguments", [[], ["--json"]])
def test_a_script_without_yes_is_told_that_a_later_release_requires_it(host, capsys, arguments):
    assert _uninstall.main(arguments) == 0

    captured = capsys.readouterr()
    assert host.calls == 1
    assert _uninstall.YES_NOTICE in captured.err
    assert _uninstall.YES_NOTICE not in captured.out


@pytest.mark.parametrize("arguments", [["--yes"], ["--json", "--yes"]])
def test_a_script_with_yes_gets_no_notice(host, capsys, arguments):
    assert _uninstall.main(arguments) == 0

    assert _uninstall.YES_NOTICE not in capsys.readouterr().err


def test_help_names_the_preview_and_the_confirmation(capsys):
    with pytest.raises(SystemExit) as stopped:
        _uninstall.main(["--help"])

    assert stopped.value.code == 0
    text = capsys.readouterr().out
    assert "--dry-run" in text
    assert "--yes" in text
    assert "--format" in text
