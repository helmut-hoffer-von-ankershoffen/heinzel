"""New files in an hz 0.9.98 that has replaced its own files and has not restarted: they ask only what it holds.

A meeting or work can hold the restart for hours, and everybody on Stable goes through this. The names an import asks
for are checked in `cross_version_imports_test`; here are attributes, arguments and the words of what has to wait.
"""

import asyncio
import importlib
import importlib.util
import inspect
import sys
import threading
from collections.abc import Collection
from datetime import UTC, datetime
from enum import StrEnum
from http import HTTPStatus
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Any, ClassVar, cast

import pytest
from annotationlib import Format
from pydantic import BaseModel, ValidationError
from pydantic_ai.messages import ModelRequest, UserPromptPart
from pydantic_ai.models import ModelRequestParameters

from heinzel import HeinzelError, Kernel
from heinzel.kernel import _claude_code
from heinzel.kernel._claude_code import Denial, SubscriptionDeniedError
from heinzel.modules.heinzel import _older_in_memory
from heinzel.modules.heinzel._job_journal import JobJournal
from heinzel.modules.heinzel._job_models import JobWhen
from heinzel.modules.heinzel._job_times import by_day, clock_times, crons, runs_a_week, when_in_words
from heinzel.modules.heinzel._job_tools import JobTools
from heinzel.modules.heinzel._turn_bounds import reopen
from heinzel.modules.system.daemon._alarming import alarming_jobs
from heinzel.modules.system.daemon._ledger import Ledger
from heinzel.modules.system.lifecycle._runtime import runtime_checks
from heinzel.modules.system.notify._push_support import Background
from heinzel.modules.system.updater import _plugin_attestation
from heinzel.modules.system.updater._plugin_releases import PLUGINS_REPOSITORY
from heinzel.modules.system.updater._update_agreed import Held
from heinzel.modules.ui.browser import _relay
from heinzel.services.core._config_problem import of_setting, user_only
from heinzel.services.core._cookie_bridge import APP_COOKIES, COOKIES
from heinzel.services.core._guarded_settings import SettingNames, setting_refusal
from heinzel.services.core._restart_first import RESTART_FIRST
from heinzel.testing import scaled
from tests.unit.cross_version_imports_test import RETIRED_MODULES, VERSIONS, Call, Published, published
from tests.unit.modules.claude_subscription_model_test import FixtureSlots, FixtureVerifier, admission, fake_cli

pytestmark = pytest.mark.unit

SERVICE = "heinzel.modules.org._attention_service"
BUILT_AT_START = {"0.9.66": {"heinzel.heads._compose_owned"}}
"""What an `hz` command loads for its command line, before any update: that record is of the kernel alone."""


def _refused_calls(old: Published, loaded: Collection[str] = ()) -> list[str]:
    """The calls of modules in memory that today's code refuses: a new parameter without a default, one that is gone."""
    problems: list[str] = []
    for call in old.calls:
        if call.importer not in old.resident or call.target in {*old.resident, *RETIRED_MODULES, *loaded}:
            continue
        called = getattr(importlib.import_module(call.target), call.name, None)
        try:
            takes = inspect.signature(called, annotation_format=Format.FORWARDREF) if callable(called) else None
        except ValueError:  # a built-in class without a signature
            continue
        try:
            if takes is None:
                problems.append(f"{call.importer} calls {call.target}.{call.name}: it is gone")
            else:
                takes.bind(*range(call.count), **dict.fromkeys(call.named))
        except TypeError as refused:
            problems.append(f"{call.importer} calls {call.target}.{call.name}: {refused}")
    return problems


@pytest.mark.parametrize("version", VERSIONS)
def test_new_files_take_the_calls_of_the_modules_in_memory(version: str) -> None:
    # On 25 December 2026 an MCP server of 0.9.98 lost its notices to a new parameter of `_push_support.Background`.
    refused = _refused_calls(published(version), BUILT_AT_START.get(version, ()))
    assert refused == [], "give the new parameter a default that is right for the older hz"


def test_a_call_that_new_files_refuse_is_found() -> None:
    held, fresh = "heinzel.held", "heinzel.modules.system.notify._push_support"
    old = Published(resident={held: set()})
    old.calls = [
        Call(held, fresh, "Background", 0),
        Call(held, fresh, "Background", 2),
        Call(held, fresh, "Background", 0, ("colour",)),
        Call(held, fresh, "Foreground", 0),
        Call("heinzel.fresh", fresh, "Background", 2),  # that file is loaded anew too
    ]
    found = _refused_calls(old)
    assert [line.partition(": ")[2] for line in found] == [
        "too many positional arguments",
        "got an unexpected keyword argument 'colour'",
        "it is gone",
    ]


class OlderTimes(BaseModel):
    """When a job runs, as 0.9.99rc74 knows it: no first and no last time of a day."""

    times: list[str] = []
    days: list[str] = []
    every_minutes: int | None = None


class OlderJournal:
    """The jobs of a Heinzel as 0.9.99rc74 keeps them: it saves a whole job and can't change one thing of it."""


@pytest.mark.parametrize("held", [{"JobJournal": OlderJournal}, {"JobWhen": OlderTimes}])
def test_a_heinzel_changes_nothing_by_halves_and_says_what_to_do_first(monkeypatch, held) -> None:
    """An error of any other kind left the turn open, and nobody could write to this Heinzel any more."""
    for name, older in held.items():
        monkeypatch.setattr(_older_in_memory, name, older)
    tools = JobTools(cast("Any", SimpleNamespace()), "helga", None)
    changes = tools.names - {"job_list"}
    assert len(changes) > 5
    for name in changes:
        with pytest.raises(HeinzelError) as refused:
            tools.dispatch(name, {})
        assert str(refused.value) == RESTART_FIRST


def test_the_other_heinzels_are_known_in_each_chat_turn_as_before() -> None:
    """Every turn hears of them, so whoever had two Heinzels could write to none until hz was restarted."""
    jobs = ["the paper"]
    older = SimpleNamespace(standing=lambda _session: SimpleNamespace(jobs=jobs))
    assert _older_in_memory.jobs_of(cast("Any", older), "anton") == jobs


def test_the_newest_hz_refuses_no_change() -> None:
    assert hasattr(JobJournal, "update")
    _older_in_memory.refuse_until_restarted()


@pytest.mark.parametrize(
    "said", [{"every_minutes": 60}, {"every_minutes": 45}, {"times": ["07:00", "19:00"], "days": ["mon"]}, {}]
)
def test_the_times_of_a_job_are_read_as_before(said) -> None:
    older, now = cast("JobWhen", OlderTimes(**said)), JobWhen(**said)
    for reads in (when_in_words, clock_times, crons, runs_a_week, by_day):
        assert reads(older) == reads(now)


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


def test_a_wrong_setting_is_still_explained() -> None:
    class Older(BaseModel):  # it has no `user_only_fields`
        ignored_in_project: ClassVar[frozenset[str]] = frozenset({"plots"})
        plots: int = 1

    with pytest.raises(ValidationError) as wrong:
        Older.model_validate({"plots": "many"})
    said = of_setting(wrong.value, cast("Any", [(Older, "garden")]), {})
    assert said is not None
    assert said[0].startswith("garden.plots: ")


def test_the_background_service_is_still_looked_at(tmp_path) -> None:
    job = SimpleNamespace(job="garden:water", problem=None, last_disposition=None, trigger="cron", schedule="* * * * *")
    assert alarming_jobs(cast("Any", [job]), Ledger(tmp_path), datetime(2026, 12, 25, tzinfo=UTC), UTC) == []


@pytest.mark.parametrize("given", [({},), ({"heinzel": "0.9.99"}, None, None, None), ({}, b"", None, None, None)])
def test_an_update_it_can_not_do_says_what_to_do_first(given: tuple[Any, ...]) -> None:
    older = cast("Any", Held)  # it gave no receipt, or a copy to put back as well
    with pytest.raises(HeinzelError) as refused:
        older(*given)
    assert str(refused.value) == RESTART_FIRST


def test_the_notices_and_the_doctor_go_on() -> None:
    ran = threading.Event()
    sender = Background()  # as `notify._service` of 0.9.98 makes it
    sender.kick(ran.set)
    assert ran.wait(scaled(5))
    none = cast("Any", SimpleNamespace(installed=False))
    behind = cast("Any", SimpleNamespace(installed=True, ready=True, version="0.9.66", pid=1, port=2))
    for seen, status in ((none, "up"), (behind, "up")):  # as `ui` of 0.9.66 asks
        assert [check.status for check in runtime_checks(lambda seen=seen: seen, Path("/tools"), "0.9.66")] == [status]


def test_a_new_plugin_release_waits_for_its_age() -> None:
    assert _plugin_attestation.BASE == PLUGINS_REPOSITORY
    assert not _plugin_attestation.attested(lambda _path: pytest.fail("nothing to ask"), "0" * 64)


def test_a_turn_with_its_claude_code_goes_on(monkeypatch) -> None:
    reopen(cast("Any", object()))  # its model can't take a request after an interrupted one
    older = StrEnum("Denial", {reason.name: reason.value for reason in Denial if reason is not Denial.TOO_LONG})
    monkeypatch.setattr(_claude_code, "Denial", older)
    assert {Denial.TIMEOUT, Denial.CLI_ERROR} <= _again("heinzel.modules.heinzel._long_turn")._PROVIDER


@pytest.fixture
def older_model(monkeypatch, tmp_path) -> Any:
    """Today's Claude Code model over the reasons of 0.9.98; its command never answers in time."""
    older = StrEnum("Denial", {reason.name: reason.value for reason in Denial if reason is not Denial.TOO_LONG})
    monkeypatch.setattr(_claude_code, "Denial", older)

    def run(*_: object, **__: object) -> None:
        raise SubscriptionDeniedError(cast("Any", older)["TIMEOUT"])

    policy = admission()
    model = _again("heinzel.modules.heinzel._claude_subscription_model").ClaudeSubscriptionModel
    executable, verifier = fake_cli(tmp_path), FixtureVerifier()
    return model(executable, policy, verifier, lambda: policy, slots=FixtureSlots(), turn_id="t", execute=run)


@pytest.mark.parametrize(("text", "reason"), [("Hello", "timeout"), ("x" * 5_000_000, "refused")])
def test_a_failed_request_is_still_refused_in_words(older_model, text: str, reason: str) -> None:
    request = [ModelRequest(parts=[UserPromptPart(content=text)])]
    with pytest.raises(SubscriptionDeniedError) as refused:
        asyncio.run(older_model.request(request, None, ModelRequestParameters()))
    assert refused.value.reason == reason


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
    for read in (lambda: countdown.serve_read(unread), lambda: countdown.read_events(unread, unread)):
        with pytest.raises(HeinzelError) as refused:
            read()
        assert str(refused.value) == RESTART_FIRST
    answer = countdown.serve_act(unread, '{"id": "0123456789abcdef", "rev": 1, "act": "join"}')
    assert (answer.status, answer.body) == (HTTPStatus.SERVICE_UNAVAILABLE, {"v": 1, "error": RESTART_FIRST})
    assert countdown.push_due(unread, cast("Any", None)) == countdown.PUSH_POLL


def test_a_countdown_that_is_switched_off_waits_for_no_restart(countdown, monkeypatch) -> None:
    monkeypatch.setenv("HZ_FEATURES", "")
    unread = cast("Any", lambda: pytest.fail("the calendar is not asked"))
    assert countdown.serve_read(unread).object is None
    assert countdown.serve_act(unread, "{}").status == HTTPStatus.NOT_FOUND


def test_the_countdown_counts_in_todays_hz(monkeypatch) -> None:
    monkeypatch.setenv("HZ_FEATURES", "attention_countdown")
    assert _again(SERVICE).countdown_enabled()
