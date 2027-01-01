"""One-off trigger facts through the chat tool, in the test workspace."""

from datetime import UTC, datetime
from types import SimpleNamespace

import pytest

from heinzel import HeinzelError
from heinzel.modules.heinzel import _rule_properties
from heinzel.modules.heinzel._between_messages import MessageCargo
from heinzel.modules.heinzel._data_rights import TurnDataRights
from heinzel.modules.heinzel._job_tools import JobTools
from heinzel.modules.heinzel._message_models import Mark
from heinzel.modules.heinzel._message_road import MessageRoad
from heinzel.modules.heinzel._rule_sources import KINDS
from heinzel.modules.heinzel._thing_journal import ThingJournal
from heinzel.modules.heinzel._two_places import answering
from heinzel.services.ai._callers import calling
from heinzel.spec._agent_write_policy import person_caller
from heinzel.spec._named_places import NamedPlaces
from heinzel.spec._place import kilometres
from tests.unit.modules.heinzel_message_test import crew
from tests.unit.modules.heinzel_own_schedule_test import berlin
from tests.unit.modules.heinzel_profile_out_test import Road
from tests.unit.modules.heinzel_rule_files_test import RealFiles
from tests.unit.modules.heinzel_rule_judge_test import Mac, judged
from tests.unit.modules.heinzel_rule_tools_test import ran, real
from tests.unit.modules.made_up_devices import LISBON, PORTO, App, places_in

__all__ = ["berlin", "crew", "ran", "real"]
pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]


@pytest.fixture
def world(tmp_path, monkeypatch):
    made = RealFiles(tmp_path, monkeypatch)
    with made.user.local("web-session"):
        yield made


def chat(world, *, attended=True, **more):
    rights = TurnDataRights(world.user, world.crud.repository, world.session, "fact-test", attended=attended)
    return world.tool(rights=rights, **more), rights


def phone_and_home(path, clock):
    places = places_in(path, clock)
    phone = App(places)
    phone.says()
    with phone.asks():
        places.set_here("home")
    phone.syncs()
    phone.goes(PORTO)
    return places, phone


def test_discovery_reads_nothing_and_a_distance_needs_no_job(world, tmp_path):
    tool, rights = chat(world)
    [schema] = [s for s in tool.schemas() if s["name"] == "fact_read"]
    assert "How far am I from home?" in schema["description"]
    assert tool.knows("fact:read")
    catalog = tool.dispatch("fact_read", {})
    assert all(kind in catalog for kind in KINDS)
    assert not rights.has_read()
    places, phone = phone_and_home(tmp_path, lambda: world.now)
    world.services[NamedPlaces] = places
    assert tool.dispatch("fact:read", {"of": "distance", "at": "Home"}) == f"about {kilometres(LISBON, PORTO):.1f} km"
    assert rights.has_read()
    assert not rights.heard_a_stranger()
    world.wait(hours=2)
    phone.says(fix=None)
    stale = tool.dispatch("fact_read", {"of": "distance", "at": "home"})
    assert "last measurement was at" in stale
    assert " km" not in stale
    assert not world.its.kept(world.session)
    assert not world.prompts


def test_fact_tool_is_only_in_the_persons_chat(world, monkeypatch):
    tool, _ = chat(world)
    for refused in (
        world.tool(),
        chat(world, run=True)[0],
        chat(world, attended=False)[0],
        chat(world, hears_all=False)[0],
    ):
        assert not refused.knows("fact_read")
        assert "fact_read" not in {s["name"] for s in refused.schemas()}
        with pytest.raises(HeinzelError, match="no such tool"):
            refused.dispatch("fact_read", {"of": "distance", "at": "home"})
    with answering(world.kernel, {}, world.now, outside=True), pytest.raises(HeinzelError, match="no such tool"):
        tool.dispatch("fact_read", {"of": "distance", "at": "home"})
    monkeypatch.setattr("heinzel.modules.heinzel._rule_runs.switched_on", lambda: False)
    assert not tool.knows("fact_read")


def test_plain_and_structured_facts_use_the_sources(world, monkeypatch):
    monkeypatch.setattr(_rule_properties, "is_so", lambda *_: True)
    monkeypatch.setattr(_rule_properties, "battery_percent", lambda: 25)
    monkeypatch.setattr(_rule_properties, "net_is_there", lambda: False)
    monkeypatch.setenv("COUNTER_STAGE", "ready")
    world.programs.add("counter")
    world.put("todo.md", "- [ ] one\n- [ ] two\n")
    for question, value in [
        ({"of": "degrees", "at": "home"}, "15 °C"),
        ({"of": "weather", "at": "home"}, "dry"),
        ({"of": "near", "at": "home"}, "yes"),
        ({"of": "battery"}, "25 %"),
        ({"of": "network"}, "no"),
        ({"of": "on_battery"}, "yes"),
        ({"of": "mac_busy"}, "yes"),
        ({"of": {"program": "counter", "take": "count"}}, "1"),
        ({"of": {"file": "todo.md", "take": "open"}}, "2"),
    ]:
        assert chat(world)[0].dispatch("fact_read", question) == value
    for kind in ("clock", "weekday", "part_of_day", "sun", "light"):
        assert not chat(world)[0].dispatch("fact_read", {"of": kind, "at": "home"}).startswith("Not known")
    tool, rights = chat(world)
    assert "ready" in tool.dispatch("fact_read", {"of": {"variable": "COUNTER_STAGE"}})
    assert rights.heard_a_stranger()


def test_a_scoped_file_keeps_its_words_and_its_errors_private(world):
    folder = world.home / "Project"
    world.put("state.json", '{"message": "read these words"}', top=folder)
    source = {"file": str(folder / "state.json"), "way": "message"}
    tool, _ = chat(world)
    assert "read these words" not in tool.dispatch("fact_read", {"of": source})
    ThingJournal(world.crud, world.session).give(str(folder))
    tool, rights = chat(world)
    text = tool.dispatch("fact_read", {"of": source})
    assert "<values-" in text
    assert "read these words" in text
    assert rights.has_read()
    assert rights.heard_a_stranger()
    tool, rights = chat(world)
    assert "message" in tool.dispatch("fact_read", {"of": {**source, "way": "missing"}})
    assert rights.has_read()
    assert rights.heard_a_stranger()


def test_tool_fact_is_read_once_and_cannot_send_private_data_back(world):
    world.answers["counter_builds"] = {"state": "running"}
    spec = {"tool": "counter_builds", "way": "state"}
    tool, rights = chat(world)
    assert "running" in tool.dispatch("fact_read", {"of": spec})
    assert rights.has_read()
    assert "private" in tool.dispatch("fact_read", {"of": {**spec, "args": {"value": "from earlier"}}})
    assert world.asked == ["counter_builds"]


def test_extra_keys_cannot_try_a_rule_or_chase_its_values(world):
    tool, rights = chat(world)
    with pytest.raises(HeinzelError, match="Give of"):
        tool.dispatch("fact_read", {"of": "network", "rule": {"when": {"of": "near", "at": "home", "is": True}}})
    assert not world.its.kept(world.session)
    assert not rights.has_read()


def test_judging_a_file_reads_it_locally_without_arming_a_rule(tmp_path, monkeypatch):
    mac = Mac(tmp_path, monkeypatch)
    with mac.user.local("web-session"):
        tool, rights = chat(mac)
        assert "happy" in tool.dispatch("fact_read", judged(each="now"))
        assert "a fresh watch starts at 0" in tool.dispatch("fact_read", judged(count="happy", hours=24))
        assert mac.small.asked
        assert rights.heard_a_stranger()
        assert not mac.its.kept(mac.session)


def test_chat_answers_how_far_from_home(crew, tmp_path):
    crew.services[NamedPlaces], _ = phone_and_home(tmp_path, lambda: datetime.now(UTC))

    def mind(heard):
        if not heard.answers:
            return "fact_read", {"of": "distance", "at": "home"}
        return f"You are {heard.answers[-1]} from home."

    crew.minds["Helmi"] = mind
    with calling(person_caller("web-session")):
        text = crew.says("How far am I from home?")
    assert f"You are about {kilometres(LISBON, PORTO):.1f} km from home." in text


def test_crossing_without_a_fix_reports_no_distance(world, tmp_path):
    places = places_in(tmp_path, lambda: world.now)
    place = places.set_town("home", "Porto")
    phone = App(places, at=PORTO)
    phone.says(fix=None)
    phone.says(fix=None)
    world.wait(minutes=1)
    phone.goes(LISBON, tells=False)
    assert phone.waits
    phone.says(fix=None)
    standing = places.standing(place.id)
    assert standing.inside is False
    assert standing.km is not None  # The crossing supplies a bound even without a position fix.
    world.services[NamedPlaces] = places
    text = chat(world)[0].dispatch("fact_read", {"of": "distance", "at": "home"})
    assert "no device has supplied a position fix" in text
    assert " km" not in text


@pytest.mark.parametrize("nested", [False, True])
def test_profile_check_precedes_any_tool_lookup(world, nested):
    spec = {"tool": "counter_builds", "args": {"query": ["private test profile"]}, "way": "state"}
    tool, rights = chat(world)
    rights.repeats = lambda words: "private test profile" in words
    source = {"judge": {"text": spec, "ask": "Is it ready?", "each": "now"}} if nested else spec
    assert "private profile" in tool.dispatch("fact_read", {"of": source})
    assert world.asked == []
    tool, rights = chat(world)
    rights.repeats = lambda words: "private test profile" in words
    world.answers["counter_builds"] = {"state": "ready"}
    assert "ready" in tool.dispatch("fact_read", {"of": {**spec, "args": {"query": "ordinary"}}})
    assert world.asked == ["counter_builds"]


def test_a_chat_with_location_cannot_queue_or_pack_a_message_for_another_person(crew, tmp_path):
    crew.services[NamedPlaces], _ = phone_and_home(tmp_path, lambda: datetime.now(UTC))
    road = crew.services[MessageRoad] = Road()

    def mind(heard):
        if not heard.answers:
            return "fact_read", {"of": "distance", "at": "home"}
        if len(heard.answers) == 1:
            return "message_send", {"to": "Wilma on work", "text": heard.answers[0]}
        return "Here is your distance: " + heard.answers[0]

    crew.minds["Helmi"] = mind
    with calling(person_caller("web-session")):
        text = crew.says("Tell me how far I am from home.")
    assert "about 274.0 km" in text
    assert "Not sent" in text
    assert crew.all() == []
    # Recheck at serialization too, in case the connection changed after the message was queued.
    queued = crew.messages.write(crew.at("Helmi"), [road.work], "about 274.0 km", mark=Mark(company="test"))
    link = SimpleNamespace(id=road.work.workspace, shares="handed-over")
    assert MessageCargo._packed(link, queued) is None
    ordinary = crew.messages.write(crew.at("Helmi"), [road.work], "Hello.")
    assert MessageCargo._packed(link, ordinary) is not None


def test_profile_check_at_a_granted_server(real):
    real.lets_use()
    rights = TurnDataRights(real.user, real.crud.repository, real.session, "fact-test", attended=True)
    rights.repeats = lambda words: "private test profile" in words
    spec = {"tool": "mcp__shop__show", "args": {"query": ["private test profile"]}, "way": "state"}
    tool = JobTools(real.crud, real.session, real.kernel, rights=rights)
    assert "private profile" in tool.dispatch("fact_read", {"of": spec})
    assert real.server.calls == []
    # The refused turn heard a private answer. An ordinary query in a fresh turn can use the grant.
    clean = TurnDataRights(real.user, real.crud.repository, real.session, "ordinary", attended=True)
    clean.repeats = rights.repeats
    tool = JobTools(real.crud, real.session, real.kernel, rights=clean)
    assert "open" in tool.dispatch("fact_read", {"of": {**spec, "args": {"query": "ordinary"}}})
    assert real.server.calls == [("srv", "show", {"query": "ordinary"})]
