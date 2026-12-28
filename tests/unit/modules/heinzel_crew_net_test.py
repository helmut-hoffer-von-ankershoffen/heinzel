"""The crew as a picture: who writes to whom and into which topic, and the words behind each line (ADR 0231)."""

from datetime import timedelta

import pytest

from heinzel import HeinzelError
from heinzel.kernel.ai._agent_writes import Caller, calling
from heinzel.modules.heinzel import _crew_net
from heinzel.modules.heinzel._between import Between
from heinzel.modules.heinzel._crew_net import CrewBook, CrewNet
from heinzel.modules.heinzel._message_models import Address
from heinzel.modules.heinzel._message_road import MessageRoad
from heinzel.modules.heinzel._note_book import NoteBook
from heinzel.modules.heinzel._note_models import NoteBy, Whose
from heinzel.modules.heinzel._note_tags import Tags
from heinzel.modules.heinzel._topics import Topics
from tests.unit.modules.heinzel_message_test import crew  # noqa: F401 - the fixture
from tests.unit.modules.heinzel_topic_test import Road, There, choir, hz  # noqa: F401 - fixtures

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]


class Looks(There):
    """The Heinzels of the other workspaces, without a look hz here knows."""

    def neighbours(self):
        found = super().neighbours()
        for each in found:
            each.look = None
        return found


def book(choir) -> CrewBook:  # noqa: F811
    return CrewBook(choir.kernel, choir.crud)


def lines(net: CrewNet) -> dict[tuple[str, str], tuple[int, bool]]:
    """Each line by the names of its ends, those of two Heinzels in the order of the alphabet."""
    found = {}
    for each in net.lines:
        ends = [each.one.name, each.other.name] if each.other is not None else [each.one.name]
        found[*sorted(ends), *([f"#{each.topic}"] if each.topic else [])] = (each.messages, each.follows)
    return found


@pytest.fixture
def talked(choir):  # noqa: F811
    """Two messages between Helmi and Nele, one long ago, one of Ida into “choir”, one of the person there."""
    old = choir.crud.clock() - timedelta(days=100)
    with pytest.MonkeyPatch.context() as then:
        then.setattr(choir.crud, "clock", lambda: old)
        choir.write("Helmi", "Nele", "Are you new?")
    choir.write("Helmi", "Nele", "Is there soup?")
    choir.write("Nele", "Helmi", "Yes, at noon.")
    choir.messages.write(choir.at("Ida"), [choir.at("Nele")], "I sing along.", topics=["choir"])
    choir.messages.write(None, [], "Rehearsal is at seven.", topics=["choir"])
    return choir


def test_a_line_counts_both_ways_and_a_topic_is_a_line_of_its_own(talked):
    net = book(talked).net(1, None)
    assert lines(net) == {
        ("Helmi", "Nele"): (2, False),
        ("Ida", "#choir"): (1, False),
        ("Nele", "#choir"): (0, True),
        ("Lumi", "#choir"): (0, True),
    }
    assert net.lines[0].messages == 2  # the busiest first
    assert [(each.topic, each.messages) for each in net.topics] == [("choir", 2)]
    assert {each.name for each in net.heinzels} >= {"Helmi", "Nele", "Lumi", "Ida"}
    assert not any(each.gone for each in net.heinzels)
    assert (net.left_out, net.missing) == (0, [])


def test_of_all_time_the_old_ones_count_too(talked):
    assert lines(book(talked).net(60, None))["Helmi", "Nele"] == (2, False)
    assert lines(book(talked).net(None, None))["Helmi", "Nele"] == (3, False)


def test_of_one_heinzel_only_its_own_lines_are_there(talked):
    net = book(talked).net(None, talked.ids["Ida"])
    assert lines(net) == {("Ida", "#choir"): (1, False)}
    assert [each.name for each in net.heinzels] == ["Ida"]


def test_the_words_behind_a_line(talked):
    helmi, nele, ida = (("", talked.ids[name]) for name in ("Helmi", "Nele", "Ida"))

    def said(one, other, topic="", **more):
        return book(talked).talk(one, other, topic, **{"days": None, "before": None, "limit": 200, **more})

    assert [each.text for each in said(nele, helmi).messages] == ["Are you new?", "Is there soup?", "Yes, at noon."]
    assert [each.text for each in said(helmi, nele, days=1).messages] == ["Is there soup?", "Yes, at noon."]
    last = said(helmi, nele, limit=1)
    assert ([each.text for each in last.messages], last.more) == (["Yes, at noon."], True)
    before = said(helmi, nele, before=last.messages[0].message_id)
    assert [each.text for each in before.messages] == ["Are you new?", "Is there soup?"]
    assert not said(ida, nele).messages  # it wrote to the topic, not to Nele
    assert [each.text for each in said(ida, None, "#choir").messages] == ["I sing along."]
    with pytest.raises(HeinzelError, match="no message with that id"):
        said(helmi, nele, before="msg-none")


def test_who_is_gone_or_lives_elsewhere_is_in_it(talked):
    talked.services[MessageRoad], talked.services[Between] = road, _ = Road(), Looks()
    lost = Address(heinzel=f"hz-{'5' * 26}", name="Otto")
    talked.messages.write(lost, [talked.at("Nele")], "Goodbye.")
    road.off = True
    net = book(talked).net(1, None)
    assert {(each.name, each.workspace_name, each.gone) for each in net.heinzels} >= {
        ("Otto", "", True),
        ("Mina", "birch", False),
        ("Nele", "", False),
    }
    assert lines(net)["Mina", "#choir"] == (0, True)
    assert "birch is not there now" in net.missing[0]


def test_with_too_many_lines_the_busiest_stay(talked, monkeypatch):
    monkeypatch.setattr(_crew_net, "MOST_LINES", 1)
    net = book(talked).net(1, None)
    assert (list(lines(net)), net.left_out) == ([("Helmi", "Nele")], 3)


def test_the_topics_of_one_say_since_when_and_what_was_last(talked):
    began = talked.crud.clock()
    Topics(talked.kernel).follow(talked.ids["Ida"], "garden", at_once=True)
    ida = book(talked).topics_of(talked.ids["Ida"])
    [garden] = ida.follows
    assert (garden.topic, garden.at_once, garden.last) == ("garden", True, None)
    assert abs(garden.since - began) < timedelta(minutes=1)
    [wrote] = ida.writes
    assert (wrote.topic, wrote.times, wrote.last.text, wrote.last.by.name) == ("choir", 1, "I sing along.", "Ida")
    assert {each.name for each in wrote.followers} == {"Nele", "Lumi"}
    [followed] = book(talked).topics_of(talked.ids["Nele"]).follows
    assert (followed.last.text, followed.last.by) == ("Rehearsal is at seven.", None)


def test_since_when_stays_when_two_tags_become_one_and_ends_with_the_following(talked):
    nele, topics = talked.ids["Nele"], Topics(talked.kernel)
    since = topics.since(nele)["choir"]
    topics.follow(nele, "choir", at_once=True)
    assert Topics(talked.kernel).since(nele) == {"choir": since}
    assert topics.follow_instead("choir", "singing")
    assert Topics(talked.kernel).since(nele) == {"singing": since}
    Topics(talked.kernel).follow(nele, "singing", stop=True)
    assert not Topics(talked.kernel).since(nele)


def test_a_topic_that_was_joined_is_one_line(talked):
    whose, notes = Whose(NoteBy()), NoteBook(talked.kernel)
    notes.make(whose, "Song", "We sing.", tags=["choir"])
    notes.make(whose, "Hall", "It is cold.", tags=["singing"])
    Tags(notes).join("choir", "singing", NoteBy())
    net = book(talked).net(1, None)
    assert [(each.topic, each.messages) for each in net.topics] == [("singing", 2)]
    assert lines(net)["Ida", "#singing"] == (1, False)


def test_the_person_asks_for_it_and_no_agent(hz):  # noqa: F811
    hz.call("topic-follow", topic="choir", session_id=hz.nele)
    [line] = hz.call("crew-net", days=1).lines
    assert (line.one.name, line.topic, line.follows) == ("Nele", "choir", True)
    assert [each.topic for each in hz.call("topics-of", session_id=hz.nele).follows] == ["choir"]
    assert not hz.call("crew-talk", one=hz.nele, topic="choir").messages
    with pytest.raises(HeinzelError, match="one of them"):
        hz.call("crew-talk", one=hz.nele)
    with calling(Caller("agent", "mcp-stdio", attended=False)), pytest.raises(HeinzelError, match="Only you"):
        hz.call("crew-net")
