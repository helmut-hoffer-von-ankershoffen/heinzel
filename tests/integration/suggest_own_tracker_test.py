"""A suggestion goes where the page said, and is never mixed up with what another tracker got (ADR 0141)."""

import importlib.util
import io
import json
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, ClassVar

import pytest
from rich.console import Console

from heinzel import Config, HeinzelError, Issue, Kernel, Module, ModuleSettings, NothingDue
from heinzel.kernel import CapabilityView, ConfigFile
from heinzel.modules import suggest
from heinzel.modules.suggest import FEATURE, SuggestionList, Suggestions, render_list
from heinzel.modules.system.capability._service import CapabilityService
from heinzel.modules.system.doctor import doctor
from heinzel.spec._feature_flags import FEATURES
from heinzel.testing.heads import operate
from tests.integration.suggest_test import (  # noqa: F401 - `booted` is a fixture
    AUTH,
    WISH,
    booted,
    client,
    findings,
    job,
    notices,
)
from tests.integration.tracker_test import AcmeTracker, acme

pytestmark = pytest.mark.integration

AT_WORK = "https://work.invalid/browse/heinzel-1"


class OtherTracker(AcmeTracker):
    """A second tracker, which counts its issues from 1 too."""

    issues: ClassVar[dict[str, Issue]] = {}


def other() -> Module:
    module = Module("other", "Another tracker with issues by the same keys.")
    module.provides("tracker", modes={"read", "write"}, hosts=["other.invalid"])(OtherTracker)
    return module


def rewrite(kernel: Kernel, change: Callable[[list[dict[str, Any]]], object]) -> None:
    file = kernel.resolve(Suggestions).path
    book = json.loads(file.read_text(encoding="utf-8"))
    change(book["sent"])
    file.write_text(json.dumps(book), encoding="utf-8")


def sent(web: Any) -> dict[str, Any]:
    """Send the wish as the page does: it says where it said that it goes."""
    return web.post("/api/suggest/send", headers=AUTH, json=WISH).json()


def shown(web: Any) -> list[tuple[str, str, str, str | None]]:
    answer = web.get("/api/suggest/list", headers=AUTH).json()
    return [(each["title"], each["url"], each["state"], each["unfollowed"]) for each in answer["suggestions"]]


def in_a_terminal(kernel: Kernel) -> str:
    listed = SuggestionList.model_validate(operate("cli", kernel, "suggest.list").payload)
    console = Console(width=200, record=True, file=io.StringIO())
    console.print(render_list(listed))
    return console.export_text()


def closed(key: str, **parts: object) -> None:
    now = datetime.now(UTC)
    change = {"state": "closed", "closed_at": now, "updated_at": now, **parts}
    AcmeTracker.issues[key] = AcmeTracker.issues[key].model_copy(update=change)


def test_an_entry_from_before_never_becomes_the_issue_of_a_stranger(booted):  # noqa: F811
    kernel = booted(acme())
    web = client(kernel)
    sent(web)

    def before(entries):  # it went to the tracker bound then, which has the same project and counts from 1 too
        entries[0].pop("tracker")
        entries[0]["shown"]["url"] = AT_WORK

    rewrite(kernel, before)
    closed("heinzel-1", title="A stranger's issue")
    as_it_was = [("Show the seconds", AT_WORK, "open", "older")]
    assert shown(web) == as_it_was
    assert job(kernel) == {"told": 0}
    assert notices(web) == []
    assert shown(web) == as_it_was
    assert "Sent with an older hz" in in_a_terminal(kernel)

    asked = len(AcmeTracker.events)
    rests = job(kernel)  # the answer is written down: this tracker is not asked for it again
    assert isinstance(rests, NothingDue)
    assert "1 from before is not followed any more" in rests.result.reason
    assert len(AcmeTracker.events) == asked


@pytest.mark.parametrize("looked", [False, True], ids=["never-looked-at", "looked-at-by-the-older-hz"])
def test_an_entry_from_before_is_followed_in_the_tracker_that_has_its_address(booted, looked):  # noqa: F811
    """Also when nothing changed since the last look of the older hz: the whole time is asked about once."""
    kernel = booted(acme())
    web = client(kernel)
    sent(web)

    def before(entries):
        entries[0].pop("tracker")
        entries[0]["shown"]["sent_at"] = (datetime.now(UTC) - timedelta(days=3)).isoformat()
        entries[0]["looked_at"] = datetime.now(UTC).isoformat() if looked else None

    rewrite(kernel, before)
    AcmeTracker.issues["heinzel-1"] = AcmeTracker.issues["heinzel-1"].model_copy(
        update={"updated_at": datetime.now(UTC) - timedelta(days=2)}
    )
    [(_, _, state, unfollowed)] = shown(web)
    assert (state, unfollowed) == ("open", None)
    assert job(kernel) == {"told": 0}
    [kept] = kernel.resolve(Suggestions).read().sent
    assert (kept.tracker, kept.not_in) == ("acme", [])
    closed("heinzel-1")
    assert job(kernel) == {"told": 1}


def test_an_entry_whose_project_the_tracker_lacks_holds_back_no_other(booted, monkeypatch):  # noqa: F811
    kernel = booted(acme())
    web = client(kernel)
    sent(web)

    def before(entries):
        entries[0].pop("tracker")
        entries[0]["project"] = "WORK"

    rewrite(kernel, before)
    sent(web)
    AcmeTracker().close("heinzel-2", "builder", "Shown now.")
    real = AcmeTracker.issues_updated

    def strict(self, project, window):
        if project == "WORK":
            msg = "There is no project WORK"
            raise HeinzelError(msg)
        return real(self, project, window)

    monkeypatch.setattr(AcmeTracker, "issues_updated", strict)
    assert [(state, unfollowed) for _, _, state, unfollowed in shown(web)] == [("closed", None), ("open", "older")]
    assert web.get("/api/suggest/list", headers=AUTH).json()["problem"] is None  # it may never have been in there
    assert job(kernel) == {"told": 1}


def test_a_project_that_is_gone_holds_back_no_other_and_is_named(booted, monkeypatch):  # noqa: F811
    kernel = booted(acme())
    web = client(kernel)
    sent(web)
    rewrite(kernel, lambda entries: entries[0].update(project="OLD"))
    sent(web)
    AcmeTracker().close("heinzel-2", "builder", "Shown now.")
    real = AcmeTracker.issues_updated

    def strict(self, project, window):
        if project == "OLD":
            msg = "There is no project OLD."
            raise HeinzelError(msg)
        return real(self, project, window)

    monkeypatch.setattr(AcmeTracker, "issues_updated", strict)
    assert web.get("/api/suggest/list", headers=AUTH).json()["problem"] == (
        "Some are shown as they stood before. Your tracker did not answer now: There is no project OLD."
    )
    assert job(kernel) == {"told": 1, "problem": "There is no project OLD."}


@pytest.fixture
def chosen(make_kernel, monkeypatch, tmp_path: Path):
    """A running app over a settings file: `choose(tracker, project)` changes it as a terminal would."""
    monkeypatch.setenv("HZ_FEATURES", FEATURE)
    AcmeTracker.reset()
    OtherTracker.issues = {}
    file = tmp_path / "config.toml"

    def choose(tracker: str, project: str = "heinzel") -> None:
        file.write_text(f'[suggest]\ntracker = "{tracker}"\nproject = "{project}"\n', encoding="utf-8")

    choose("acme")

    def boot(**more: Module) -> Kernel:
        config = Config(files=(ConfigFile("user", file),), data={}).reread()
        return make_kernel(builtins=True, config=config, acme=acme(), other=other(), **more)

    return boot, choose


@pytest.mark.parametrize(
    ("changed", "goes"),
    [(("other",), "Other, project heinzel"), (("acme", "NEXT"), "ACME, project NEXT")],
    ids=["tracker", "project"],
)
def test_send_refuses_when_it_would_go_elsewhere_than_the_page_said(chosen, changed, goes):
    boot, choose = chosen
    web = client(boot())

    def said() -> dict[str, str]:
        ready = web.get("/api/suggest/ready", headers=AUTH).json()
        return {**WISH, "to_tracker": ready["adapter"], "to_project": ready["project"]}

    wish = said()
    choose(*changed)  # in a terminal, or on another device
    answer = web.post("/api/suggest/send", headers=AUTH, json=wish)
    assert (answer.status_code, answer.json()["error"]) == (
        400,
        f"It would go to {goes}, now. Press Send again and it goes there.",
    )
    assert OtherTracker.issues == AcmeTracker.issues == {}
    assert web.post("/api/suggest/send", headers=AUTH, json=said()).status_code == 200
    assert (len(OtherTracker.issues), len(AcmeTracker.issues)) == ((1, 0) if changed == ("other",) else (0, 1))


@pytest.mark.parametrize("left_out", [("to_tracker",), ("to_project",), ("to_tracker", "to_project")])
def test_a_page_that_does_not_say_where_it_goes_sends_nothing(chosen, left_out):
    """A page loaded before the update shows a tracker, but does not say which."""
    web = client(chosen[0]())
    wish = {name: value for name, value in WISH.items() if name not in left_out}
    answer = web.post("/api/suggest/send", headers=AUTH, json=wish)
    assert (answer.status_code, answer.json()["error"]) == (
        400,
        "The page did not show where it goes. Load it again, then press Send.",
    )
    assert AcmeTracker.issues == {}


def test_a_terminal_sends_where_it_goes_unless_it_names_another_place(chosen):
    kernel = chosen[0]()
    refused = operate("cli", kernel, "suggest.send", text="Larger letters.", to_tracker="other")
    assert refused.status != 0
    assert "It would go to ACME, project heinzel, now." in refused.detail
    assert "Press Send" not in refused.detail
    assert operate("cli", kernel, "suggest.send", text="Larger letters.").status == 0
    assert (len(AcmeTracker.issues), len(OtherTracker.issues)) == (1, 0)


def test_a_choice_that_changes_while_the_tracker_is_built_sends_nothing(chosen):
    """The tracker was handed out for the old choice: filed there, it would stand in the list under the new one."""
    boot, choose = chosen
    holder: dict[str, Kernel] = {}

    class Slow(AcmeTracker):
        def __init__(self) -> None:
            choose("other")
            holder["kernel"].refresh_live_bindings()  # another request of the same server

    slow = Module("slow", "Takes a while.")
    slow.provides("tracker", modes={"read", "write"}, hosts=["slow.invalid"])(Slow)
    choose("slow")
    kernel = holder["kernel"] = boot(slow=slow)
    answer = client(kernel).post("/api/suggest/send", headers=AUTH, json={**WISH, "to_tracker": "other"})
    assert (answer.status_code, answer.json()["error"]) == (
        400,
        "It would go to Other, project heinzel, now. Press Send again and it goes there.",
    )
    assert AcmeTracker.issues == OtherTracker.issues == {}
    assert kernel.resolve(Suggestions).read().sent == []


def test_the_list_says_which_ones_it_did_not_ask_about(booted):  # noqa: F811
    web = client(booted(acme()))
    sent(web)
    sent(web)
    AcmeTracker().close("heinzel-1", "builder", "Done.")
    kernel = booted(other(), tracker="other")
    answer = client(kernel).get("/api/suggest/list", headers=AUTH).json()
    assert [(each["state"], each["unfollowed"]) for each in answer["suggestions"]] == [("open", "moved")] * 2
    assert answer["problem"] == (
        "2 of these went to ACME, which is not chosen any more: this is how they stood before."
    )
    assert "Not followed any more" in in_a_terminal(kernel)
    assert "2 from before are not followed any more" in job(kernel).result.reason


def test_the_job_asks_only_about_what_the_chosen_tracker_got_and_counts_the_others(booted):  # noqa: F811
    kernel = booted(acme())
    web = client(kernel)
    sent(web)
    rewrite(kernel, lambda entries: entries.append({**entries[0], "tracker": "other"}))
    AcmeTracker().close("heinzel-1", "builder", "Shown now.")
    assert job(kernel) == {"told": 1, "not_followed": 1}
    assert [(kept.tracker, kept.shown.state) for kept in kernel.resolve(Suggestions).read().sent] == [
        ("acme", "closed"),
        ("other", "open"),
    ]


def test_it_notices_a_kernel_that_knows_no_tracker_of_its_own(monkeypatch):
    """The only guard while an older hz updates itself; the module is loaded over that kernel as it is then."""
    monkeypatch.setattr(CapabilityView, "serves", lambda _self, _requirement: ("work", None))
    spec = importlib.util.spec_from_file_location("suggest_over_an_older_kernel", suggest.__file__)
    assert spec is not None
    assert spec.loader is not None
    older = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(older)
    assert older.OWN_TRACKER is False


def test_two_plugins_under_the_chosen_name_get_nothing(make_kernel, monkeypatch):
    monkeypatch.setenv("HZ_FEATURES", FEATURE)
    AcmeTracker.reset()
    twin = Module("twin", "Another plugin with the same adapter name.")
    twin.provides("tracker", modes={"read", "write"}, hosts=["twin.invalid"], name="acme")(AcmeTracker)
    config = Config(files=(), data={"suggest": {"tracker": "acme"}})
    kernel = make_kernel(builtins=True, config=config, acme=acme(), twin=twin)
    answer = client(kernel).post("/api/suggest/send", headers=AUTH, json=WISH)
    assert answer.status_code == 400
    assert answer.json()["error"].startswith("`suggest.tracker` names acme, which 2 plugins provide under this name")
    assert (
        client(kernel)
        .get("/api/suggest/ready", headers=AUTH)
        .json()["reason"]
        .startswith("The tracker chosen for your suggestions, acme, comes from several plugins.")
    )
    assert AcmeTracker.issues == {}


def test_doctor_never_advises_to_bind_a_tracker_for_suggestions(booted):  # noqa: F811
    kernel = booted(acme(), tracker="")
    said = [check.detail for check in kernel.resolve(CapabilityService).checks() if "suggest" in check.name]
    assert said
    assert all("hz system config set suggest.tracker" in detail for detail in said)
    assert findings(kernel) == []


@pytest.mark.parametrize("wrong", [("tracker",), {"tracker"}, None])
def test_a_plugin_that_wants_a_connector_of_its_own_is_a_finding_of_doctor(make_kernel, wrong):
    class Wrong(ModuleSettings):
        own_adapters: ClassVar[Any] = wrong

    module = Module("bad", "A plugin.")
    module.settings(Wrong)
    kernel = make_kernel(builtins=True, bad=module)
    found = [check for checks in kernel.call(doctor).checks.values() for check in checks if check.name == "plugin bad"]
    assert [(check.status, "own_adapters" in check.detail) for check in found] == [("degraded", True)]


def test_the_preview_says_that_a_tracker_is_chosen_for_it():
    assert "in the tracker you choose for it in `suggest.tracker`" in FEATURES[FEATURE]
