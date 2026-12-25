"""New files in an hz 0.9.98 that has replaced its own files and has not restarted: they ask only what it holds.

A meeting or work can hold the restart for hours, and everybody on Stable goes through this. The names an import asks
for are checked in `cross_version_imports_test`; here are attributes, arguments and the words of what has to wait.
"""

import importlib
import importlib.util
import sys
from datetime import UTC, datetime
from enum import StrEnum
from http import HTTPStatus
from types import ModuleType, SimpleNamespace
from typing import Any, ClassVar, cast

import pytest

from heinzel import HeinzelError, Kernel
from heinzel.kernel import _claude_code
from heinzel.kernel._claude_code import Denial
from heinzel.modules.heinzel._turn_bounds import reopen
from heinzel.modules.system.daemon._alarming import alarming_jobs
from heinzel.modules.system.daemon._ledger import Ledger
from heinzel.modules.system.updater import _plugin_attestation
from heinzel.modules.system.updater._plugin_releases import PLUGINS_REPOSITORY
from heinzel.modules.system.updater._update_agreed import Held
from heinzel.modules.ui.browser import _relay
from heinzel.services.core._config_problem import user_only
from heinzel.services.core._cookie_bridge import APP_COOKIES, COOKIES
from heinzel.services.core._guarded_settings import SettingNames, setting_refusal
from heinzel.services.core._restart_first import RESTART_FIRST
from tests.unit.cross_version_imports_test import published

pytestmark = pytest.mark.unit

SERVICE = "heinzel.modules.org._attention_service"


class OlderSettings:
    """A settings class of 0.9.98: it names what a project can't set, and has no `user_only_fields`."""

    model_fields: ClassVar[dict[str, object]] = {"channel": None, "colour": None}
    ignored_in_project: ClassVar[frozenset[str]] = frozenset({"channel"})


def test_a_chat_may_change_what_it_could_before_the_update() -> None:
    assert user_only(cast("Any", OlderSettings)) == {"channel"}
    garden = (SimpleNamespace(qualname="garden"), SimpleNamespace(model=OlderSettings))
    kernel = SimpleNamespace(lets=lambda _kind: [garden])
    names = SettingNames.of(cast("Any", kernel))
    assert setting_refusal("garden.colour", names) is None
    assert setting_refusal("garden.channel", names) is not None


def test_the_background_service_is_still_looked_at(tmp_path) -> None:
    job = SimpleNamespace(job="garden:water", problem=None, last_disposition=None, trigger="cron", schedule="* * * * *")
    assert alarming_jobs(cast("Any", [job]), Ledger(tmp_path), datetime(2026, 12, 25, tzinfo=UTC), UTC) == []


def test_an_update_it_can_not_do_says_what_to_do_first() -> None:
    older = cast("Any", Held)
    with pytest.raises(HeinzelError, match="restart it, then try again") as refused:
        older({})
    assert str(refused.value) == RESTART_FIRST


def test_a_new_plugin_release_waits_for_its_age() -> None:
    assert _plugin_attestation.BASE == PLUGINS_REPOSITORY
    assert not _plugin_attestation.attested(lambda _path: pytest.fail("nothing to ask"), "0" * 64)


def test_a_turn_with_its_claude_code_goes_on(monkeypatch) -> None:
    reopen(cast("Any", object()))  # its model can't take a request after an interrupted one
    older = StrEnum("Denial", {reason.name: reason.value for reason in Denial if reason is not Denial.TOO_LONG})
    monkeypatch.setattr(_claude_code, "Denial", older)
    assert {Denial.TIMEOUT, Denial.CLI_ERROR} <= _again("heinzel.modules.heinzel._long_turn")._PROVIDER


class _Kernel:
    settings: ClassVar[Any] = SimpleNamespace(state_dir="unused")

    def provides(self, _kind: object) -> bool:
        return False


def test_the_browser_relay_follows_and_hands_over_as_before(monkeypatch) -> None:
    opened: list[str] = []

    class Relay:
        def __init__(self, *_: object) -> None:
            opened.append("open")

        def close(self) -> None:
            opened.append("closed")

    def forward(_kernel: object, action: str, arguments: dict[str, Any]) -> dict[str, Any]:  # it takes no `app`
        return {"asked": action, **arguments}

    monkeypatch.setattr(_relay, "BrowserRelay", Relay)
    monkeypatch.setattr(_relay, "forward", forward)
    kernel = cast("Kernel", _Kernel())
    follow = _relay.RelayHost(kernel).follow
    for connected in (True, False):
        follow(connected)
    assert opened == ["open", "closed"]
    assert _relay.handle(kernel, COOKIES, "", "cookies_end", {}) == {"result": {"asked": "cookies_end"}}
    assert _relay.handle(kernel, APP_COOKIES, "", "cookies_end", {}) == {"error": RESTART_FIRST}


def _again(name: str) -> ModuleType:
    """The file of `name`, run once more: against what `sys.modules` holds now."""
    spec = importlib.util.find_spec(name)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def countdown(monkeypatch) -> ModuleType:
    """The countdown's file as an hz 0.9.98 loads it: the planner and what goes with it are that hz's own."""
    resident = published("0.9.98-web").resident
    for name in ("services.core._attention", "services.core._meeting_place", "modules.org._attention_drafts"):
        today = importlib.import_module(f"heinzel.{name}")
        older = ModuleType(today.__name__)
        held = resident[today.__name__] - {"__spec__", "__loader__", "__builtins__"}
        vars(older).update({key: value for key, value in vars(today).items() if key in held})
        package, _, last = today.__name__.rpartition(".")
        monkeypatch.setitem(sys.modules, today.__name__, older)
        monkeypatch.setattr(sys.modules[package], last, older)
    return _again(SERVICE)


def test_the_countdown_rests_until_the_restart_and_says_so(countdown, monkeypatch) -> None:
    monkeypatch.setenv("HZ_FEATURES", "attention_countdown")
    unread = cast("Any", lambda: pytest.fail("the calendar is not asked"))
    assert not countdown.countdown_enabled()  # the meeting cards and the reminders go on without it
    with pytest.raises(HeinzelError) as refused:
        countdown.serve_read(unread)
    assert str(refused.value) == RESTART_FIRST
    answer = countdown.serve_act(unread, '{"id": "0123456789abcdef", "rev": 1, "act": "join"}')
    assert (answer.status, answer.body) == (HTTPStatus.SERVICE_UNAVAILABLE, {"v": 1, "error": RESTART_FIRST})
    assert countdown.push_due(unread, cast("Any", None)) == countdown.PUSH_POLL


def test_the_countdown_counts_in_todays_hz(monkeypatch) -> None:
    monkeypatch.setenv("HZ_FEATURES", "attention_countdown")
    assert _again(SERVICE).countdown_enabled()
