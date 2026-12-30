"""Suggest a change through the heads (ADR 0141): the app and a terminal file the same issue in the tracker that
`suggest.tracker` names, in the owner's name; switched off, or without that choice or a person nothing is filed. The
tracker bound for the person's work is there in every test, and none may ask it for anything."""

import base64
import json
from collections.abc import Callable, Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import ClassVar

import pytest
from fastapi.testclient import TestClient

from heinzel import Config, HeinzelError, Issue, JobInactive, Kernel, Module, ModuleSettings, NothingDue
from heinzel.heads._exposure import exposed
from heinzel.kernel import CAPABILITIES, CapabilityView, ConfigFile, CurrentUser
from heinzel.modules import suggest
from heinzel.modules.suggest import BODY_LIMIT, FEATURE, Suggestions, SuggestSettings, progress
from heinzel.modules.system.capability._service import CapabilityService
from heinzel.modules.system.config import ConfigService
from heinzel.modules.system.connector import ConnectorService
from heinzel.testing.heads import operate
from heinzel.testing.transports import WebHarness
from tests.integration.tracker_test import AcmeTracker, acme

pytestmark = pytest.mark.integration

TOKEN = "s3ssion-token-for-tests"
AUTH = {"Authorization": f"Bearer {TOKEN}"}
PNG = b"\x89PNG\r\n\x1a\n" + b"made up"
SAID = {"to_tracker": "acme", "to_project": "heinzel"}
"""Where the page said it goes; Send repeats it."""
WISH = {"text": "Show the seconds. I count them.", "page": "Today", "element": "Clock", "theme": "dark", **SAID}
UNCHOSEN = "No tracker is chosen for your suggestions. Choose one in Settings."


class WorkTracker:
    """The tracker the person's work is in, such as an employer's: it notes whoever builds it or asks it anything."""

    asked: ClassVar[list[str]] = []

    def __init__(self) -> None:
        self.asked.append("built")


def _noted(name: str) -> Callable[..., None]:
    def method(_self: WorkTracker, *_: object, **__: object) -> None:
        WorkTracker.asked.append(name)

    return method


for _name in CAPABILITIES["tracker"].methods:
    setattr(WorkTracker, _name, _noted(_name))


def office() -> Module:
    module = Module("office", "The tracker of the person's work.")
    module.provides("tracker", modes={"read", "write"}, hosts=["work.invalid"])(WorkTracker)
    return module


@pytest.fixture(autouse=True)
def _empty_trackers() -> None:
    """Both trackers live in their classes, so a test would find what another one on the same worker had filed."""
    AcmeTracker.reset()
    WorkTracker.asked.clear()


@pytest.fixture
def booted(make_kernel, monkeypatch: pytest.MonkeyPatch) -> Iterator[Callable[..., Kernel]]:
    """Boots with `office` bound for the person's work and `acme`, if installed, chosen for what they suggest."""
    AcmeTracker.clock[0] = datetime.now(UTC)  # its made-up clock starts in the past, where no look asks
    monkeypatch.delenv("HZ_FEATURES", raising=False)  # it is on for everybody, without any setting

    def boot(installed: Module | None = None, config: Config | None = None, /, **suggest: object) -> Kernel:
        chosen = {"tracker": "acme"} if installed else {}
        data = {"capabilities": {"tracker": "office"}, "suggest": {**chosen, **suggest}}
        extra = {"acme": installed} if installed else {}
        return make_kernel(builtins=True, config=config or Config(files=(), data=data), office=office(), **extra)

    yield boot
    assert WorkTracker.asked == [], "the tracker of the person's work was used for a suggestion"


def client(kernel: Kernel) -> TestClient:
    return WebHarness(kernel, token=TOKEN, port=8000).client()


def job(kernel: Kernel) -> object:
    return kernel.call(progress)


def states(web: TestClient) -> list[tuple[str, str, bool]]:
    shown = web.get("/api/suggest/list", headers=AUTH).json()["suggestions"]
    return [(each["key"], each["state"], each["done"]) for each in shown]


def notices(web: TestClient) -> list[dict[str, str]]:
    return web.get("/api/system/notify/list", headers=AUTH).json()["notices"]


def test_the_app_files_a_wish_with_its_place_and_picture_in_the_owners_name(booted):
    kernel = booted(acme(), project="ACME")
    web = client(kernel)
    assert web.get("/api/suggest/ready", headers=AUTH).json() == {
        "ready": True,
        "reason": None,
        "settings": None,
        "tracker": "ACME",
        "adapter": "acme",
        "project": "ACME",
        "choices": [],
        "unusable": None,
    }

    wish = {**WISH, "to_project": "ACME", "picture": base64.b64encode(PNG).decode()}
    answer = web.post("/api/suggest/send", headers=AUTH, json=wish)

    assert answer.status_code == 200, answer.text
    assert answer.json() == {
        "key": "ACME-1",
        "title": "Show the seconds",
        "url": "https://acme.invalid/ACME-1",
        "picture": "attached",
        "problem": None,
        "followed": True,
    }
    owner = kernel.resolve(CurrentUser).owner().id
    issue = AcmeTracker.issues["ACME-1"]
    assert (issue.reporter, issue.labels) == (owner, ["from-hz", "wish"])
    assert AcmeTracker.files == {"issues/ACME-1/picture.png": PNG}
    assert {actor for _, actor, _ in AcmeTracker.events} == {owner}
    created = AcmeTracker.events[0][2]
    assert created.startswith("create: Show the seconds. I count them.\n\n- Page: Today\n- Element: Clock\n")
    assert created.endswith("- Look: dark type=feature")


def test_a_terminal_files_a_bug_with_a_picture_from_a_file(booted, tmp_path: Path):
    (tmp_path / "shot.png").write_bytes(PNG)
    result = operate(
        "cli", booted(acme()), "suggest.send", text="It hangs.", kind="bug", picture=str(tmp_path / "shot.png")
    )
    assert result.status == 0, result.detail
    assert AcmeTracker.issues["heinzel-1"].labels == ["from-hz", "bug"]
    assert list(AcmeTracker.files.values()) == [PNG]


def test_the_app_never_reads_a_file_of_this_computer_for_a_caller(booted, tmp_path: Path):
    (tmp_path / "shot.png").write_bytes(PNG)
    answer = client(booted(acme())).post(
        "/api/suggest/send", headers=AUTH, json={**WISH, "picture": str(tmp_path / "shot.png")}
    )
    assert answer.status_code == 400
    assert "base64" in answer.json()["error"]
    assert AcmeTracker.issues == {}


def test_switched_off_nothing_is_offered_and_nothing_is_filed(booted, monkeypatch):
    monkeypatch.setenv("HZ_POINT_AT_IT", "false")
    monkeypatch.setenv("HZ_FEATURES", FEATURE)  # who had named the preview can switch it off too
    web = client(booted(acme()))
    ready = web.get("/api/suggest/ready", headers=AUTH).json()
    assert ready["ready"] is False
    assert ready["reason"].endswith("switched off. Switch on “Suggest a change” under System in Settings.")
    assert (ready["settings"], ready["choices"]) == (None, [])  # so the app hides the entry
    answer = web.post("/api/suggest/send", headers=AUTH, json=WISH)
    assert (answer.status_code, answer.json()["error"]) == (400, ready["reason"])
    terminal = operate("cli", booted(acme()), "suggest.send", text="Larger letters.")
    assert "or run `hz system config set hz.point_at_it true`" in terminal.detail
    assert AcmeTracker.issues == {}


@pytest.mark.parametrize("on", [True, False])
def test_the_file_of_a_project_switches_nothing(booted, monkeypatch, tmp_path: Path, on):
    own, project = ("", "false") if on else ("point_at_it = false", "true")
    monkeypatch.setenv("HZ_CONFIG_HOME", str(tmp_path / "user"))
    (tmp_path / "user").mkdir()
    (tmp_path / "user/config.toml").write_text(f"[hz]\n{own}\n", encoding="utf-8")
    (tmp_path / "repository").mkdir()
    (tmp_path / "repository/hz.toml").write_text(f"[hz]\npoint_at_it = {project}\n", encoding="utf-8")
    monkeypatch.chdir(tmp_path / "repository")
    kernel = booted(acme())
    assert client(kernel).get("/api/suggest/ready", headers=AUTH).json()["ready"] is on
    assert client(kernel).post("/api/suggest/send", headers=AUTH, json=WISH).status_code == (200 if on else 400)


def test_the_first_press_can_ask_who_gets_it_and_the_choice_is_kept(booted, tmp_path: Path, monkeypatch):
    """The app offers what `ready` names and saves the pressed one, as Settings would; nothing is chosen before."""
    monkeypatch.setenv("HZ_CONFIG_HOME", str(tmp_path))
    file = tmp_path / "config.toml"
    file.write_text('[capabilities]\ntracker = "office"\n', encoding="utf-8")
    config = Config(files=(ConfigFile("user", file),), data={}).reread()
    web = client(booted(acme(), config))
    ready = web.get("/api/suggest/ready", headers=AUTH).json()
    assert (ready["ready"], ready["settings"], ready["adapter"], ready["unusable"]) == (False, "suggest", None, None)
    assert ready["choices"] == [
        {"name": "acme", "label": "ACME"},
        {"name": "office", "label": "Office (your work is in it)"},
    ]
    assert web.post("/api/suggest/send", headers=AUTH, json=WISH).status_code == 400

    chosen = {"key": "suggest.tracker", "value": "acme", "scope": "user"}
    assert web.post("/api/system/config/set", headers=AUTH, params=chosen).status_code == 200
    assert web.post("/api/suggest/send", headers=AUTH, json=WISH).json()["key"] == "heinzel-1"
    again = client(booted(acme(), Config(files=(ConfigFile("user", file),), data={}).reread()))
    ready = again.get("/api/suggest/ready", headers=AUTH).json()
    assert (ready["ready"], ready["tracker"], ready["choices"]) == (True, "ACME", [])
    assert states(again) == [("heinzel-1", "open", False)]


def read_only() -> Module:
    module = Module("acme", "A tracker that only reads.")
    module.provides("tracker", modes={"read"}, hosts=["acme.invalid"])(AcmeTracker)
    return module


def findings(kernel: Kernel) -> list[tuple[str, str, str]]:
    """What doctor finds about suggestions: the check, what is wrong, and the command that puts it right."""
    return [
        (check.name, check.detail, check.action.command if check.action else "")
        for check in kernel.resolve(CapabilityService).checks()
        if check.status != "up" and "suggest" in f"{check.name} {check.detail}"
    ]


def refused(kernel: Kernel) -> tuple[str, str, str | None]:
    """Why nothing can be suggested: in a terminal, in the app, and the page of Settings the app opens for it."""
    web = client(kernel)
    ready = web.get("/api/suggest/ready", headers=AUTH).json()
    assert (ready["ready"], ready["tracker"], ready["adapter"]) == (False, None, None)
    assert "hz " not in ready["reason"]
    assert web.post("/api/suggest/send", headers=AUTH, json=WISH).status_code == 400
    terminal = operate("cli", kernel, "suggest.send", text="Larger letters.")
    assert terminal.status != 0
    assert AcmeTracker.issues == {}
    return json.loads(terminal.detail)["error"], ready["reason"], ready["settings"]


@pytest.mark.parametrize(
    ("chosen", "fix"),
    [
        ({"tracker": ""}, "acme or office (your work is in it) with `hz system config set suggest.tracker NAME`"),
        (
            {"tracker": "none"},
            "acme or office (your work is in it) with `hz system config set suggest.tracker NAME`",
        ),
        ({}, "office (your work is in it) with `hz system config set suggest.tracker office`"),
    ],
    ids=["empty", "none", "only-the-bound-one"],
)
def test_with_no_tracker_chosen_nothing_is_sent_and_the_bound_one_never_steps_in(booted, chosen, fix):
    kernel = booted(acme() if chosen else None, **chosen)
    assert refused(kernel) == (f"No tracker is chosen for Suggest a change: choose {fix}.", UNCHOSEN, "suggest")
    assert client(kernel).get("/api/suggest/list", headers=AUTH).json() == {"suggestions": [], "problem": None}
    assert isinstance(job(kernel), NothingDue)
    [use] = [use for use in kernel.resolve(CapabilityService).uses() if use.requester == "suggest send"]
    assert (use.adapter, use.hosts, use.setting, use.chosen) == (None, [], "suggest.tracker", None)
    assert findings(kernel) == []


@pytest.mark.parametrize(
    ("installed", "why"),
    [(None, "is not installed"), (read_only(), "can only be read")],
    ids=["not-installed", "read-only"],
)
def test_a_chosen_tracker_that_cannot_take_it_is_named_once_and_no_other_one_is_used(booted, installed, why):
    kernel = booted(installed, tracker="acme")
    command, named = "hz system config set suggest.tracker office", f"`suggest.tracker` names acme, which {why}"
    assert refused(kernel) == (
        f"{named}: choose office (your work is in it) with `{command}`.",
        f"The tracker chosen for your suggestions, acme, {why}. Choose one in Settings.",
        "suggest",
    )
    ready = client(kernel).get("/api/suggest/ready", headers=AUTH).json()
    assert ready["unusable"] == f"The tracker chosen for your suggestions, acme, {why}."
    assert [each["name"] for each in ready["choices"]] == ["office"]
    assert findings(kernel) == [("suggest.tracker", named, command)]
    [check] = [each for each in kernel.resolve(CapabilityService).checks() if each.name == "suggest.tracker"]
    assert check.fix == "Choose another connector in suggest.tracker (office (your work is in it))"


@pytest.mark.parametrize("installed", [{}, {"acme": read_only()}], ids=["none", "read-only"])
def test_without_any_tracker_that_takes_issues_it_says_how_to_find_one(make_kernel, installed):
    find = "`hz system plugin search --text tracker`"
    kernel = make_kernel(builtins=True, config=Config(files=(), data={}), **installed)
    assert client(kernel).get("/api/suggest/ready", headers=AUTH).json()["choices"] == []
    assert findings(kernel) == []  # nobody has to have one
    assert refused(kernel) == (
        f"No tracker is chosen for Suggest a change: no installed tracker fits, so find a plugin with {find}.",
        "No tracker is chosen for your suggestions. Add a plugin in Settings that takes new issues.",
        "plugins",
    )


def test_the_matrix_and_doctor_see_the_tracker_that_gets_it(booted):
    kernel = booted(acme())
    uses = {use.requester: use for use in kernel.resolve(CapabilityService).uses() if use.setting}
    assert {name: (use.adapter, use.hosts) for name, use in uses.items()} == dict.fromkeys(
        ("suggest send", "suggest list", "suggest look"), ("acme", ["acme.invalid"])
    )
    assert findings(kernel) == []


def test_connectors_shows_it_in_use_and_never_advises_to_bind_it_for_the_work(booted):
    def listed(kernel: Kernel) -> tuple[str, list[str]]:
        [connector] = [each for each in kernel.resolve(ConnectorService).report().connectors if each.name == "acme"]
        return connector.state, connector.bind

    assert listed(booted(acme())) == ("unknown", [])  # in use; it has no sign-in to report
    advice = ["hz system config set capabilities.tracker acme"]
    assert listed(booted(acme(), tracker="")) == ("not-bound", advice)


def test_settings_offers_the_trackers_that_take_issues_by_their_names(booted):
    def offered(kernel: Kernel) -> dict[str, object]:
        with kernel.resolve(CurrentUser).local("cli"):
            settings = kernel.resolve(ConfigService).report(options=True).settings
        [schema] = [s.json_schema for s in settings if (s.section, s.key) == ("suggest", "tracker")]
        return (schema or {})["x-options"]

    assert offered(booted(acme())) == {
        "source": "values",
        "values": ["acme", "office"],
        "labels": {"acme": "ACME", "office": "Office (your work is in it)"},
        "free": False,
    }
    assert offered(booted(read_only()))["values"] == ["office"]


def test_what_one_tracker_got_is_never_looked_up_in_another(booted):
    client(booted(acme())).post("/api/suggest/send", headers=AUTH, json=WISH)
    AcmeTracker().close("heinzel-1", "builder", "Another issue by the same key.")
    other = Module("acme", "Another tracker with issues by the same keys.")
    other.provides("tracker", modes={"read", "write"}, hosts=["other.invalid"], name="other")(AcmeTracker)
    moved = booted(other, tracker="other")
    assert states(client(moved)) == [("heinzel-1", "open", False)]
    reason = "No suggestion is open in the tracker chosen now; 1 from before is not followed any more."
    assert job(moved) == NothingDue(result=JobInactive(reason=reason), unless=(moved.resolve(Suggestions).path,))
    assert notices(client(moved)) == []
    back = booted(acme())
    assert states(client(back)) == [("heinzel-1", "closed", True)]
    assert job(back) == {"told": 1}


def test_paired_page_needs_the_chosen_tracker_set_up_before_sending(booted, tmp_path: Path, monkeypatch):
    monkeypatch.setenv("HZ_CONFIG_HOME", str(tmp_path))

    class BoardSettings(ModuleSettings):
        tracker: str = "none"

        def adapter_configured(self, capability: str, adapter: str) -> bool:
            if self.tracker == "broken":
                msg = "private setup detail"
                raise ValueError(msg)
            return (capability, adapter) != ("tracker", "board") or self.tracker != "none"

    installed = Module("acme", "A board with a choice of trackers.")
    installed.settings(BoardSettings)
    installed.provides("tracker", name="board", modes={"read", "write"}, automatic=False)(AcmeTracker)
    file = tmp_path / "config.toml"

    def choose(tracker: str) -> None:
        file.write_text(
            f'[capabilities]\ntracker = "office"\n[suggest]\ntracker = "board"\n[acme]\ntracker = "{tracker}"\n',
            encoding="utf-8",
        )

    choose("none")
    config = Config(files=(ConfigFile("user", file),), data={}).reread()
    web = client(booted(installed, config))
    paired = web.post("/api/_web/device", headers=AUTH, json={"name": "Tablet"}).json()
    device = {"Authorization": f"Bearer {paired['token']}"}

    def ready():
        return web.get("/api/suggest/ready", headers=device).json()

    missing = ready()
    assert (missing["ready"], missing["settings"], missing["choices"]) == (False, "acme", [])
    assert missing["tracker"] == "Board"
    assert "Board" in missing["reason"]
    assert "Settings" in missing["reason"]
    chosen = {"key": "acme.tracker", "value": "local", "scope": "user"}
    assert web.post("/api/system/config/set", headers=device, params=chosen).status_code == 200
    assert ready()["ready"] is True
    choose("broken")
    assert ready() == missing
    choose("none")
    refused = web.post("/api/suggest/send", headers=device, json={**WISH, "to_tracker": "board"})
    assert (refused.status_code, refused.json()["error"]) == (400, missing["reason"])
    assert AcmeTracker.issues == {}


def test_another_choice_counts_at_once_without_a_restart(booted, tmp_path: Path):
    file = tmp_path / "config.toml"

    def choose(text: str) -> None:
        file.write_text(f'[capabilities]\ntracker = "office"\n[suggest]\n{text}\n', encoding="utf-8")

    choose("")
    files = (ConfigFile("user", file),)
    kernel = booted(acme(), Config(files=files, data={}).reread())
    web = client(kernel)

    def ready() -> tuple[bool, str | None, str | None]:
        answer = web.get("/api/suggest/ready", headers=AUTH).json()
        return answer["ready"], answer["tracker"], answer["project"]

    assert ready() == (False, None, None)
    choose('tracker = "acme"\nproject = "ACME"')
    assert ready() == (True, "ACME", "ACME")
    wish = {**WISH, "to_project": "ACME"}
    assert web.post("/api/suggest/send", headers=AUTH, json=wish).json()["key"] == "ACME-1"
    choose('project = "ACME"')
    assert ready() == (False, None, None)
    assert web.post("/api/suggest/send", headers=AUTH, json=wish).status_code == 400
    assert list(AcmeTracker.issues) == ["ACME-1"]


def test_a_stranger_and_a_foreign_page_file_nothing(booted):
    web = client(booted(acme()))
    assert web.post("/api/suggest/send", json=WISH).status_code == 401
    assert (
        web.post("/api/suggest/send", headers={**AUTH, "Origin": "https://evil.example"}, json=WISH).status_code == 403
    )
    assert web.get("/api/suggest/ready").status_code == 401
    assert AcmeTracker.issues == {}


def test_a_request_past_the_limit_is_refused_unread(booted):
    answer = client(booted(acme())).post(
        "/api/suggest/send", headers=AUTH, json={**WISH, "picture": "A" * (BODY_LIMIT + 1)}
    )
    assert answer.status_code == 413
    assert AcmeTracker.issues == {}


def test_the_app_shows_how_each_one_stands_and_a_notice_says_once_when_it_is_done(booted):
    kernel = booted(acme())
    web = client(kernel)
    assert web.get("/api/suggest/list", headers=AUTH).json() == {"suggestions": [], "problem": None}
    assert isinstance(job(kernel), NothingDue)
    web.post("/api/suggest/send", headers=AUTH, json=WISH)
    tracker = AcmeTracker()
    tracker.transition("heinzel-1", "in_progress", "builder")
    assert states(web) == [("heinzel-1", "in_progress", False)]
    assert job(kernel) == {"told": 0}

    tracker.close("heinzel-1", "builder", "Shown now.")
    assert states(web) == [("heinzel-1", "closed", True)]
    assert notices(web) == []  # asking for the list tells nothing: the background job does
    assert job(kernel) == {"told": 1}
    [notice] = notices(web)
    assert (notice["title"], notice["body"], notice["route"]) == (
        "Done: Show the seconds",
        "You suggested this. Shown now.",
        "/?panel=suggestions",
    )
    rests = job(kernel)  # a closed one has one look a day
    assert isinstance(rests, NothingDue)
    assert rests.until is not None
    assert timedelta(hours=23) < rests.until - datetime.now(UTC) <= timedelta(days=1)

    tracker.transition("heinzel-1", "in_progress", "builder")  # opened again, long before that look
    assert isinstance(job(kernel), NothingDue)
    assert states(web) == [("heinzel-1", "in_progress", False)]  # who opens the list is not told "Done"


def test_one_closed_as_not_wanted_never_reads_done(booted):
    kernel = booted(acme())
    web = client(kernel)
    web.post("/api/suggest/send", headers=AUTH, json=WISH)
    AcmeTracker().close("heinzel-1", "builder", "Too small for a clock.")
    AcmeTracker.issues["heinzel-1"] = AcmeTracker.issues["heinzel-1"].model_copy(update={"state": "not_planned"})
    assert states(web) == [("heinzel-1", "not_planned", False)]
    assert job(kernel) == {"told": 1}
    [notice] = notices(web)
    assert (notice["title"], notice["body"]) == (
        "Not planned: Show the seconds",
        "You suggested this. Too small for a clock.",
    )
    shown = operate("cli", kernel, "suggest.list")
    assert shown.payload["suggestions"][0]["closed_at"] is not None


def test_a_tracker_that_is_away_is_named_and_is_no_failed_job(booted, monkeypatch):
    kernel = booted(acme())
    web = client(kernel)
    web.post("/api/suggest/send", headers=AUTH, json=WISH)

    def away(*_: object) -> list[Issue]:
        msg = "The tracker is away"
        raise HeinzelError(msg)

    monkeypatch.setattr(AcmeTracker, "issues_updated", away)
    assert job(kernel) == {"told": 0, "problem": "The tracker is away"}
    answer = web.get("/api/suggest/list", headers=AUTH).json()
    assert answer["problem"] == "This is how they stood before. Your tracker did not answer now: The tracker is away."
    assert [shown["key"] for shown in answer["suggestions"]] == ["heinzel-1"]


def test_switched_off_or_without_a_tracker_the_job_asks_nobody(booted, monkeypatch):
    client(booted(acme())).post("/api/suggest/send", headers=AUTH, json=WISH)
    without = booted()
    listed = client(without).get("/api/suggest/list", headers=AUTH).json()
    assert [shown["key"] for shown in listed["suggestions"]] == ["heinzel-1"]
    assert listed["problem"] == f"{UNCHOSEN} This is how they stood before."
    command = (
        "No tracker is chosen for Suggest a change: choose office (your work is in it) with `hz system config set "
    )
    assert operate("cli", without, "suggest.list").payload["problem"].startswith(command)
    assert job(without).reason.startswith(command)
    monkeypatch.setenv("HZ_POINT_AT_IT", "false")
    assert isinstance(job(booted(acme())), NothingDue)


def test_an_older_hz_that_updates_itself_files_nothing_until_it_is_restarted(booted, monkeypatch):
    """Its kernel, still in memory, knows no tracker of a module's own: it hands out the one bound for the work."""
    monkeypatch.setattr(suggest, "OWN_TRACKER", False)
    monkeypatch.setattr(SuggestSettings, "own_adapters", {})
    kernel = booted(acme())
    monkeypatch.delattr(CapabilityView, "takers")  # it came with the tracker of a module's own
    restart = "Heinzel was updated: restart it, then suggest a change."
    assert refused(kernel) == (restart, restart, None)
    assert set(WorkTracker.asked) == {"built"}  # by that kernel for `send`, which then asked it for nothing
    WorkTracker.asked.clear()


def test_no_agent_sees_it(booted):
    assert not [item for item in exposed(booted(acme()), "mcp") if "suggest" in item.path]
