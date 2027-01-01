"""A person talks at one computer with a Heinzel that lives on another one of theirs (ADR 0243)."""

import json
import time
from collections.abc import Iterator

import pytest

from heinzel import CurrentUser
from heinzel.modules.heinzel import _between_call
from heinzel.modules.heinzel._between_keys import Keys, new_key, sign_request
from heinzel.modules.heinzel._command_card import leave
from heinzel.modules.heinzel._command_models import Asked
from heinzel.modules.heinzel._job_day import DayAsk
from heinzel.modules.heinzel._job_journal import JobJournal
from heinzel.modules.heinzel._job_limit import ask_day
from heinzel.modules.heinzel._job_models import Access, HeinzelJob, JobWhen, MayRead, NewHeinzel
from heinzel.modules.heinzel._own_view import own_times
from heinzel.modules.heinzel._session_crud import SessionCrud
from heinzel.modules.heinzel._session_models import HeinzelAppearance
from heinzel.modules.heinzel._skill_ask import ask_for_skill
from heinzel.modules.heinzel._skill_models import SkillAsk
from heinzel.modules.heinzel._skill_shelf import SkillShelf
from heinzel.testing import scaled
from tests.integration._two_workspaces import HERE, AcmeTracker, Two, until, workspaces_apart

pytestmark = pytest.mark.integration
KINDS = {"access", "heinzel", "day", "skill"}


@pytest.fixture
def apart(make_kernel, settings, tmp_path, monkeypatch) -> Iterator[Two]:
    """Two connected workspaces; nobody has pressed for chats yet."""
    with workspaces_apart(make_kernel, settings, tmp_path, monkeypatch) as both:
        yield both


@pytest.fixture
def two(apart) -> Two:
    """The person has pressed at birch, once."""
    apart.let(on=True)
    until(lambda: apart.card()["chats"] == "open")
    return apart


def test_without_the_press_no_chat_opens_and_there_is_no_door(apart):
    [neighbour] = apart.larch.get("neighbours")["heinzels"]
    assert neighbour["chats"] is False
    assert apart.get("heinzel/session").json()["code"] == "chats-closed"
    assert apart.get("heinzel/workflow").json()["code"] == "chats-closed"
    assert apart.birch.http.post("/api/_web/between/chat", content=b"{}").status_code == 404


def test_only_the_person_sees_the_current_jobs_through_the_existing_chat_connection(two):
    with two.home.resolve(CurrentUser).local("web-session"):
        journal = JobJournal(two.home.resolve(SessionCrud))
        journal.save(two.heinzel, HeinzelJob(job_id="job-list", title="List", task="Private instructions"))
    response = two.get("heinzel/workflow")
    assert response.status_code == 200, response.text
    assert response.json()["session_id"] == two.heinzel
    assert "List" in [job["title"] for job in response.json()["jobs"]]
    assert "Private instructions" not in response.text
    assert two.get("heinzel/workflow", open="any").status_code != 200
    two.let(on=False)
    assert two.get("heinzel/workflow").status_code != 200


def test_the_chat_streams_here_and_stands_there(two):
    [neighbour] = two.larch.get("neighbours")["heinzels"]
    assert neighbour["chats"] is True
    assert two.get("heinzel/session").json()["session_id"] == two.heinzel
    assert two.say("one", "Hello from larch").status_code == 200
    two.script.on.clear()
    with two.stream("one") as came:
        assert came.headers["content-type"].startswith("text/event-stream")
        seen = ""
        for text in came.iter_text():
            seen += text
            if "event: text" in seen:
                two.script.on.set()  # it came here while the answer was still being written
    assert "event: result" in seen
    [(asker, asked), (_, answer)] = two.talk()
    assert (asker, asked) == ("user", "Hello from larch")
    assert answer.startswith("You said Hello from larch.")
    assert two.larch.http.get("/api/heinzel/sessions", headers=HERE).text.count("Hello from larch") == 0


def test_what_an_answer_changed_is_told_here_and_what_its_ai_had_is_not(two):
    two.script.does = [("note_write", {"title": "Washing", "text": "It is out."})]
    two.say("one", "Note that the washing is out")
    two.answered("one")
    answer = two.get("heinzel/session").json()["messages"][-1]
    done = two.get("heinzel/answer-done", turn_id=answer["turn_id"])
    assert done.status_code == 200, done.text
    assert [(note["title"], note["did"]) for note in done.json()["notes"]] == [("Washing", "new")]
    had = two.get("heinzel/answer-context", turn_id=answer["turn_id"])
    assert had.json()["code"] == "only-there"


def test_stop_here_stops_it_there(two):
    two.say("one", "Tell me something long")
    two.script.on.clear()
    with two.stream("one") as came:
        for text in came.iter_text():
            if "event: text" in text:
                break
        assert two.post("heinzel/stop-chat-turn", request_id="one").status_code == 200
    until(lambda: two.get("heinzel/chat-turn-state", request_id="one").json().get("status") not in {"running", None})
    two.script.on.set()
    assert "And so on. " * 20 not in str(two.talk())


def test_a_card_is_pressed_here_and_done_there_once(two):
    two.say("one", "There is a bug in the export")
    two.answered("one")
    actions = two.there("system/runner/chat/heinzel-actions")
    [chat] = two.larch.http.get(actions, headers=HERE, params={"durable_session": two.heinzel}).json()
    [card] = chat["actions"]
    assert card["status"] == "pending"
    assert AcmeTracker.events == []
    confirm = two.there("system/runner/chat/confirm")
    press = {"session": chat["id"], "action": card["id"]}
    unseen = two.larch.http.post(confirm, headers=HERE, params=press)
    assert unseen.json()["code"] == "only-there", "a yes from here always says what was shown"
    other = two.larch.http.post(confirm, headers=HERE, params={**press, "seen": "0" * 32})
    assert other.status_code != 200
    assert AcmeTracker.events == []
    done = two.larch.http.post(confirm, headers=HERE, params={**press, "seen": card["shown"]})
    assert done.status_code == 200, done.text
    assert done.json()["actions"][0]["status"] == "done"
    two.larch.http.post(confirm, headers=HERE, params={**press, "seen": card["shown"]})
    assert [event for *_, event in AcmeTracker.events] == [AcmeTracker.events[0][2]], "once"


def _asks(two) -> list[dict]:
    """What the Heinzel at birch asks its person: each about something that stays."""
    crud, may = two.home.resolve(SessionCrud), [MayRead(data="mail"), MayRead(data="calendar")]
    job = HeinzelJob(job_id="job-mail", title="Mail", task="Read it.", when=JobWhen(times=["08:00"]))
    steps = SkillAsk(did="new", name="watering", description="Water the garden", text="Look at the sky first.")
    with two.home.resolve(CurrentUser).local("web-session"):
        for access in (Access(may=may), Access()):
            new = NewHeinzel(name="Mia", role="Reads.", appearance=HeinzelAppearance(), jobs=[job], access=access)
            JobJournal(crud).ask(two.heinzel, new, by="heinzel")
        JobJournal(crud).ask(two.heinzel, Access(may=may), by="heinzel")
        ask_day(crud, two.heinzel, DayAsk(no_limit=True), after_reading=False)
        ask_for_skill(crud, two.heinzel, steps, why="", turn="turn-1", after_reading=False)
    return two.get("heinzel/jobs").json()["asks"]


def test_what_would_stay_is_not_allowed_from_here(two):
    asks = _asks(two)
    assert {each for each in KINDS for ask in asks if ask[each]} == KINDS
    before = two.birch.get("sessions")["sessions"]
    for ask in asks:
        pressed = two.post("heinzel/answer-ask", ask_id=ask["ask_id"], digest=ask["digest"], yes=True)
        assert pressed.json()["code"] == "only-there", ask
    assert two.birch.get("sessions")["sessions"] == before, "no new Heinzel is made"
    stands = two.get("heinzel/jobs").json()
    assert (stands["access"]["may"], len(stands["asks"])) == ([], len(asks)), "each still waits"
    for ask in asks:
        said = two.post("heinzel/answer-ask", ask_id=ask["ask_id"], digest=ask["digest"], yes=False)
        assert said.status_code == 200, said.text
    assert two.get("heinzel/jobs").json()["asks"] == [], "a no gives nothing away"


def test_a_wish_written_here_makes_nothing_there_without_a_press(two):
    on = {"model": "Dummy (42)", "version": "42", "effort": "none", "why_model": "It is the only one."}
    job = {"title": "Look at the sky", "task": "Say how it looks.", "every_minutes": 120, **on}
    two.script.does = [
        ("heinzel_make", {"heinzels": [{"name": "Pia", "role": "Watches the sky.", **job}]}),
        ("skill_write", {"name": "water-the-plants", "description": "Water the plants.", "text": "Look first."}),
        ("wake_me", {"do": "add", "what": "say good morning", "prompt": "Say good morning.", "at": ["07:00"], **on}),
    ]
    before = two.birch.get("sessions")["sessions"]
    two.say("one", "Make a Heinzel for the sky and wake every day. Make a skill of the plants.")
    assert "event: result" in two.answered("one")
    assert two.script.does == []
    asks = two.get("heinzel/jobs").json()["asks"]
    assert [[kind for kind in ("heinzel", "skill", "wake") if ask[kind]] for ask in asks] == [
        ["heinzel"],
        ["wake"],
        ["skill"],
    ]
    for ask in asks:
        assert ask["heard"] == ["elsewhere"]
        pressed = two.post("heinzel/answer-ask", ask_id=ask["ask_id"], digest=ask["digest"], yes=True)
        assert pressed.json()["code"] == "only-there"
    assert len(two.birch.get("sessions")["sessions"]) == len(before) == 1, "nobody new is there, so no run begins"
    with two.home.resolve(CurrentUser).local("web-session"):
        assert SkillShelf(two.home).all() == []
        crud = two.home.resolve(SessionCrud)
        assert [each for each in own_times(crud, two.heinzel).entries if each.prompt] == []
    [made] = [ask for ask in asks if ask["heinzel"]]
    answer = {"session_id": two.heinzel, "ask_id": made["ask_id"], "digest": made["digest"], "yes": True}
    done = two.birch.http.post("/api/heinzel/answer-ask", headers=HERE, json=answer)
    assert done.status_code == 200, done.text
    assert len(two.birch.get("sessions")["sessions"]) == 2, "the same card counts where the Heinzel lives"


def test_a_command_waits_for_a_press_there(two):
    asked = Asked(name="Look up the tree", command="echo larch > tree.txt", network=True)
    leave(two.home, two.heinzel, asked)

    def card() -> tuple[dict, dict]:
        actions = two.there("system/runner/chat/heinzel-actions")
        [chat] = two.larch.http.get(actions, headers=HERE, params={"durable_session": two.heinzel}).json()
        return {"session": chat["id"], "action": chat["actions"][0]["id"]}, chat["actions"][0]

    press, waits = card()
    assert (waits["module"], waits["operation"], waits["status"]) == ("heinzel", "run-command", "pending")
    for more in ({}, {"again": True}):
        confirm = two.there("system/runner/chat/confirm")
        pressed = two.larch.http.post(confirm, headers=HERE, params={**press, "seen": waits["shown"], **more})
        assert pressed.json()["code"] == "only-there"
    assert card()[1]["status"] == "pending"
    assert two.larch.http.post(two.there("system/runner/chat/decline"), headers=HERE, params=press).status_code == 200
    assert card()[1]["status"] == "declined"


def test_what_is_written_while_it_is_away_goes_once_and_in_order(two):
    two.wire.cut()
    for number in ("one", "two"):
        kept = two.say(number, f"Message {number}")
        assert (kept.status_code, kept.json()["code"]) == (424, "kept")
    assert two.say("one", "Message one").json()["code"] == "kept", "pressed again, still one"
    query = {"connection": two.connection, "lives": two.heinzel}
    waits = two.larch.http.get("/api/heinzel/kept-messages", headers=HERE, params=query).json()["messages"]
    assert [each["text"] for each in waits] == ["Message one", "Message two"]
    assert two.get("heinzel/session").json()["code"] == "away"
    assert two.talk() == []
    two.wire.mend()
    until(lambda: two.get("heinzel/session").status_code == 200)
    until(lambda: two.card()["kept"] == 0)
    until(lambda: len(two.talk()) == 4)
    assert [text for role, text in two.talk() if role == "user"] == ["Message one", "Message two"]
    assert sorted(two.script.asked) == ["Message one", "Message two"], "each was answered once, with nobody looking"


def test_a_message_whose_answer_got_lost_counts_once(two, monkeypatch):
    two.wire.loses_answers = True
    with monkeypatch.context() as here:  # nothing comes, so the whole patience passes: here two seconds, not ten
        here.setattr(_between_call, "TIMEOUT", scaled(2))
        assert two.say("one", "Only once").json()["code"] == "kept"
    assert [text for _, text in two.talk()] == ["Only once"], "it was there all the time"
    two.wire.loses_answers = False
    until(lambda: two.get("heinzel/session").status_code == 200)
    until(lambda: two.card()["kept"] == 0)
    until(lambda: len(two.talk()) == 2)
    assert two.script.asked == ["Only once"]


def test_a_network_cut_in_the_middle_loses_nothing_and_does_nothing_twice(two):
    two.say("one", "Tell me something long")
    two.script.on.clear()
    seen = ""
    with two.stream("one") as came:
        for text in came.iter_text():
            seen += text
            if "event: text" in seen and two.wire.up:
                two.wire.cut()
    assert "event: result" not in seen
    two.script.on.set()  # birch works on by itself
    until(lambda: len(two.talk()) == 2)
    two.wire.mend()
    until(lambda: two.get("heinzel/session").status_code == 200)
    shown = two.get("heinzel/session").json()["messages"]
    assert [each["role"] for each in shown] == ["user", "assistant"]
    assert "event: result" in two.answered("one"), "asked again it gives the same answer"
    assert two.script.asked == ["Tell me something long"], "the model was asked once"


def test_switching_off_there_ends_what_is_open_at_once(two):
    two.say("one", "Tell me something long")
    two.script.on.clear()
    ended = 0.0
    with two.stream("one") as came:
        off = 0.0
        for text in came.iter_text():
            if "event: text" in text and not off:
                two.let(on=False)
                off = time.monotonic()
        ended = time.monotonic() - off
    assert off
    assert ended < scaled(3)
    assert two.get("heinzel/session").json()["code"] == "chats-closed"
    assert two.say("two", "Still there?").json()["code"] == "chats-closed"
    assert [text for role, text in two.talk() if role == "user"] == ["Tell me something long"]


def test_switching_off_here_ends_it_at_once_and_drops_what_waits(two):
    two.wire.cut()
    two.say("one", "Never mind")
    assert two.card()["kept"] == 1
    two.larch.press("workspace-chats-show", connection=two.connection, on=False)
    assert (two.card()["kept"], two.card()["chats"]) == (0, "shut")
    two.wire.mend()
    assert two.get("heinzel/session").json()["code"] == "chats-closed"
    two.larch.press("workspace-chats-show", connection=two.connection, on=True)
    until(lambda: two.get("heinzel/session").status_code == 200)
    assert two.talk() == []


def test_nothing_but_the_chat_can_be_reached(two):
    for path in ("heinzel/sessions", "heinzel/workspaces", "system/config/show", "heinzel/new-chat", "heinzel/undo"):
        assert two.get(path).json()["code"] == "only-there", path
        assert two.post(path).json()["code"] == "only-there", path
    always = two.post("heinzel/answer-data-question", question="q", answer="always")
    assert always.json()["code"] == "only-there"
    other = two.larch.http.get(two.there("heinzel/session"), headers=HERE, params={"session_id": "hz-" + "0" * 26})
    assert other.json()["code"] == "only-there"


def test_without_the_persons_window_nobody_asks(two):
    path = two.there("heinzel/session")
    query = {"session_id": two.heinzel}
    assert two.larch.http.get(path, params=query).status_code in {401, 403}
    foreign = {**HERE, "Origin": "https://evil.example"}
    body = {"session_id": two.heinzel, "request_id": "x", "message": "Hi"}
    said = two.larch.http.post(two.there("heinzel/chat"), headers=foreign, json=body)
    assert said.status_code in {401, 403}, said.text
    assert two.talk() == []


def test_a_request_that_was_listened_to_does_nothing_a_second_time(two, tmp_path):
    keys = Keys(tmp_path / "larch" / "state" / "heinzel" / "between", None, None)
    said = {"session_id": two.heinzel, "request_id": "one", "message": "Only once"}
    asks = {"heinzel": two.heinzel, "method": "POST", "path": "heinzel/chat", "query": {}, "body": json.dumps(said)}
    body = json.dumps(asks).encode()

    def knock(key, more: bytes = b"", **headers: str) -> int:
        signed = sign_request(key, two.connection, "chat", body).headers | headers
        took.append(signed)
        return two.birch.http.post("/api/_web/between/chat", headers=signed, content=body + more).status_code

    took = list[dict[str, str]]()
    larch = keys.get(two.connection)
    assert knock(new_key()) == 401
    assert knock(larch, b" ") == 401
    assert knock(larch, Cookie="hz=1") in {400, 401}, "it is no way in for a browser"
    assert knock(larch, Origin="https://evil.example") in {400, 401, 403}
    assert two.talk() == []
    assert knock(larch) == 200
    again = two.birch.http.post("/api/_web/between/chat", headers=took[-1], content=body)
    assert again.status_code == 401
    assert [text for _, text in two.talk()] == ["Only once"]
    link = f"/api/there/{two.connection}/{two.heinzel}/heinzel/session?session_id={two.heinzel}"
    assert two.birch.http.get(link, headers=took[-1]).status_code in {401, 403}, "nor a way into the rest"
