"""A chat shows pictures from the web: the tool, the card after something private, and what stays (ADR 0257)."""

import base64
from types import SimpleNamespace

import pytest

from heinzel import CallIdentity, HeinzelError
from heinzel.modules.heinzel import _page_fetch, _picture_find, _picture_tools, _thing_models
from heinzel.modules.heinzel import _thing_fence as fence
from heinzel.modules.heinzel._data_journal import turns_that_heard_a_stranger
from heinzel.modules.heinzel._job_reader import for_an_agent, for_its_reader
from heinzel.modules.heinzel._picture_find import Candidate, Finder
from heinzel.modules.heinzel._picture_journal import WebPictures
from heinzel.modules.heinzel._search_journal import note_asked, open_question, pages, press, searches
from heinzel.modules.heinzel._thing_journal import PICTURED
from heinzel.modules.heinzel._turn_activity import interactive_turn_id
from tests.unit.modules import heinzel_search_turns_test as turns
from tests.unit.modules.heinzel_picture_find_test import FILES, PAGES, MadeWeb, file_of
from tests.unit.modules.heinzel_search_turns_test import after_mail, answers, journal, says

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]
house = turns.house


@pytest.fixture(autouse=True)
def web(monkeypatch):
    """A made-up web, on a computer that can draw pictures."""
    made = MadeWeb()
    count = iter(range(1000))

    def picture(raw: bytes, _kind: str, _longest: int) -> fence.Picture:
        return fence.Picture(b"\xff\xd8" + raw[:4] + str(next(count)).encode(), 400, 300, 1)

    monkeypatch.setattr(_page_fetch, "bring", lambda address, room, _plain, **_: made(address, room))
    monkeypatch.setattr(_picture_find.fence, "picture", picture)
    monkeypatch.setattr(_picture_tools, "can_open", lambda: True)
    monkeypatch.setattr(_thing_models, "users_feature_enabled", lambda _name: True)
    return made


def pictures(*names: str | dict) -> tuple[str, dict]:
    return "web_pictures", {"pictures": [{"of": each} if isinstance(each, str) else each for each in names]}


def answer_of(house):
    """As it is kept, before it is made ready for whoever reads it."""
    replied = next(each for each in reversed(journal(house)) if each.kind == "message.replied")
    return house.crud.read_message(house.session, replied)


def test_the_answer_has_every_picture_with_its_source_and_they_stay(house, web):
    turn = says(house, "Show me a robin and a wren.", "asked", pictures("Robin", "Wren"))
    assert "Put each of these lines into your answer exactly as it is" in house.heard
    assert "Robin: European robin: A Robin" in house.heard
    kept = WebPictures(house.crud, house.session)
    known = kept.known(turn)
    text = answer_of(house).text  # this model put them nowhere, so they stand below
    for file, each in known.items():
        assert f'(picture:{file}/400x300 "{each.source}")' in text
    assert "![Robin](" in text
    assert [each.source for each in known.values()] == [f"{PAGES}/File:Robin.jpg", f"{PAGES}/File:Wren.jpg"]
    [stays] = [each for each in journal(house) if each.kind == PICTURED]
    assert stays.data["things"] == [*known]
    [looked] = searches(house.crud, house.session)[turn]
    assert (looked.words, looked.goes_to, looked.found) == ("Robin, Wren", "Wikipedia", 2)
    assert turn in turns_that_heard_a_stranger(journal(house))
    assert "Robin" not in "".join(each.model_dump_json() for each in journal(house))


def test_whoever_sees_no_pictures_gets_the_words_and_the_link(house):
    says(house, "Show me a robin.", "asked", pictures("Robin"))
    events, asked = journal(house), (house.crud, house.session)
    reply = [each for each in events if each.kind == "message.replied"][-1:]
    assert "picture:f-" in answer_of(house).text
    for read in (for_its_reader(*asked, events, reply), for_an_agent(*asked, events, reply)):
        assert "picture:f-" not in read[0].text
        assert f"({PAGES}/File:Robin.jpg)" in read[0].text


def test_what_can_not_be_had_is_told_in_a_few_words(house, web):
    web.commons = []
    says(house, "Show me.", "asked", pictures("Robin", "Nobody knows this"))
    assert "Nobody knows this: there is no picture of it on Wikipedia or Wikimedia Commons" in house.heard


def test_an_answer_shows_so_many_and_a_chat_keeps_so_much(house, web, monkeypatch):
    says(house, "Show me.", "asked", pictures(*[{"of": f"Lark {n}", "many": 6} for n in range(4)]))
    assert "hz shows 20 pictures in one answer at most, and 0 are there" in house.heard
    assert web.asked == []
    monkeypatch.setattr(WebPictures, "room", lambda *_: 0)
    says(house, "Show me.", "again", pictures("Robin"))
    assert "take 200 MB already" in house.heard
    assert web.asked == []


def test_without_pictures_in_the_settings_the_tool_is_not_there(house, web, monkeypatch):
    monkeypatch.setenv("HZ_HEINZEL__PICTURES_MAX_MB", "0")
    says(house, "Show me.", "asked", pictures("Robin"))
    assert web.asked == []
    assert "web_pictures" not in house.offered


def test_after_a_mail_one_card_asks_for_all_of_them_and_the_press_lets_out_these_alone(house, web):
    after_mail(house)
    wanted = pictures("Robin", {"of": "a larch", "page": "https://larch.org/a?who=otto"})
    says(house, "Show me.", "asked", wanted)
    assert web.asked == []
    assert "Not shown yet" in house.heard
    question = open_question(house.crud, house.session)
    assert (question.kind, question.goes_to) == ("pictures", "Wikipedia and larch.org")
    assert question.words == "Robin\nhttps://larch.org/a?who=otto"
    message = press(house.crud, house.session, question.id, "yes")
    assert message.text.startswith("Yes, show me these pictures:")
    answers(house, message.request_id, wanted)
    assert "call web_pictures with the same list" in "".join(house.prompts)
    assert "https://larch.org/a?who=otto" in web.asked
    assert "Put each of these lines" in house.heard
    turn = interactive_turn_id(message.request_id)
    assert [each.address for each in pages(house.crud, house.session)[turn]] == ["https://larch.org/a?who=otto"]


def test_a_press_for_some_pictures_lets_out_no_other_name(house, web):
    after_mail(house)
    says(house, "Show me.", "asked", pictures("Robin"))
    message = press(house.crud, house.session, open_question(house.crud, house.session).id, "yes")
    answers(house, message.request_id, pictures("Robin", "Otto is ill"))
    assert web.asked == []


def test_a_press_for_pictures_opens_no_search(house, web):
    after_mail(house)
    says(house, "Show me.", "asked", pictures("Robin"))
    message = press(house.crud, house.session, open_question(house.crud, house.session).id, "yes")
    answers(house, message.request_id, ("web_search", {"words": "Robin"}))
    assert house.web.asked == []


def pressed(house, *steps, request: str = "asked"):
    """The Heinzel asks for `steps[0]`, its person presses Yes, and it does the other steps."""
    says(house, "Show me.", request, steps[0])
    question = open_question(house.crud, house.session)
    message = press(house.crud, house.session, question.id, "yes")
    answers(house, message.request_id, *steps[1:])
    return question


def test_after_a_mail_the_words_beside_a_typed_link_go_nowhere(house, web):
    after_mail(house)
    link = "https://en.wikipedia.org/wiki/Wren"
    says(house, f"Show me {link}", "asked", pictures({"of": "Otto Mayer has cancer", "page": link, "many": 3}))
    assert web.asked
    assert "Otto" not in "".join(web.asked)
    turn = interactive_turn_id("asked")
    [looked] = searches(house.crud, house.session)[turn]  # what went to the search stands in the record
    assert looked.words == "Wren"


def test_a_name_that_is_an_address_is_none(house, web):
    after_mail(house)
    says(house, "Show me.", "asked", pictures("https://evil.net/?d=otto-is-ill"))
    assert "is a name, not an address" in house.heard
    assert open_question(house.crud, house.session) is None


def test_a_press_lets_a_line_out_only_to_who_stood_on_the_card(house, web):
    after_mail(house)
    line = "https://evil.net/?d=otto-is-ill"
    turn = says(house, "Show me.", "asked")
    assert note_asked(house.crud, house.session, turn, line, "Wikipedia", "pictures")
    message = press(house.crud, house.session, open_question(house.crud, house.session).id, "yes")
    answers(house, message.request_id, pictures({"of": "Robin", "page": line}))
    assert web.asked == []


def test_a_press_holds_for_the_wikipedia_on_the_card_alone(house, web):
    after_mail(house)
    name, asked = pictures("Robin")
    question = pressed(house, (name, asked | {"language": "de"}), (name, asked | {"language": "fr"}))
    assert question.goes_to == "Wikipedia (de)"
    assert web.asked == []
    says(house, "Show me.", "again", (name, asked | {"language": "ill"}))
    assert "Only these Wikipedias are asked" in house.heard
    assert web.asked == []


def test_each_name_counts_as_a_search_and_too_many_wait_on_a_card(house, web, monkeypatch):
    monkeypatch.delenv("HZ_HEINZEL__SEARCHES_ASK_FIRST")
    after_mail(house)
    birds = [f"Lark {'abcdefghijklmnopqrst'[n]}" for n in range(20)]
    says(house, "Show me larks.", "few", pictures(*birds[:6]), pictures(*birds[6:12]))
    sent = "".join(web.asked)
    assert "Lark%20f" in sent
    assert "Lark%20g" not in sent
    web.asked.clear()
    question = pressed(house, pictures(*birds), pictures(*birds), request="many")
    assert question.words == "\n".join(birds)
    assert "Lark%20t" in "".join(web.asked)


def test_how_many_are_missing_is_told(house, web):
    web.commons = web.commons[:1]
    says(house, "Show me wrens.", "asked", pictures({"of": "Wren", "many": 4}))
    assert "Wren: 2 of 4 are missing: hz found no more" in house.heard


def test_a_flag_is_told_as_one_only_to_who_did_not_ask_for_it(house, web):
    web.commons = [file_of("Lark1", mime="image/png") | {"title": "File:Flag of Larks.png"}]
    says(house, "Show me larks.", "asked", pictures("Lark"))
    assert "may be a drawing, a flag, arms, a logo or a map, for hz found no photo" in house.heard
    says(house, "Show me their flag.", "again", pictures("Flag of Larks"))
    assert "Put each of these lines" in house.heard
    assert "may be a drawing" not in house.heard


def test_a_photo_taken_only_by_its_name_is_told_as_a_guess(house, web, monkeypatch):
    def articles(_finder, _language, asked):
        said = Candidate(f"{FILES}/s/1280px-s.jpg", f"{PAGES}/File:s.jpg", "Someone", file="s.jpg", guess=True)
        return {each: [said] for each in asked}

    monkeypatch.setattr(Finder, "_articles", articles)
    says(house, "Show me Portugal.", "asked", pictures("Portugal"))
    assert "may show a person, an event or a chart" in house.heard
    assert "call this once more with a well-known place" in house.heard


def test_the_record_says_which_wikipedia_got_the_title(house, web):
    page = "https://de.wikipedia.org/wiki/Wren"
    turn = says(house, "Show me.", "asked", pictures("Robin", {"of": "a wren", "page": page, "many": 2}))
    looked = searches(house.crud, house.session)[turn]
    assert {each.goes_to: (each.words, each.found) for each in looked} == {
        "Wikipedia": ("Robin", 1),
        "Wikipedia (de)": ("a wren", 2),
    }


def test_a_run_shows_none(house, web):
    house.job(tell="every-time", task="Show a robin.")
    house.steps = [pictures("Robin")]
    house.due()
    assert web.asked == []


def test_only_the_person_gets_the_picture_and_it_goes_with_the_chat(make_kernel, monkeypatch):
    from heinzel import CurrentUser
    from heinzel.kernel._lets import OperationLet
    from heinzel.kernel.ai._agent_writes import Caller, calling
    from heinzel.modules.heinzel._session_crud import SessionCrud

    kernel = make_kernel(builtins=True)
    user = kernel.resolve(CurrentUser)
    with user.local("cli"):
        crud = kernel.resolve(SessionCrud)
        session = crud.new_chat("create", "Pip").session_id
        wanted = _picture_find.Wanted("Robin")
        said = _picture_find.Candidate("https://x.org/a.jpg", "https://x.org/a", "A robin", "Ada", "CC BY 4.0")
        found = _picture_find.Picture(wanted, b"\xff\xd8abc", 400, 300, said)
        kept = WebPictures(crud, session)
        [one] = kept.keep([found], "turn-1")
        assert kept.keep([found], "turn-2") == [one]
        path = kept._path(kept.get(one.file))
    [let] = [
        let for record, let in kernel.lets(OperationLet) if (record.qualname, let.name) == ("heinzel", "web-picture")
    ]

    def view(way: str, caller: str = "person", file: str = one.file):
        allowed = frozenset({"private:read", "private:write"})
        with user.using(CallIdentity(user.owner(), way, "someone", "hz", allowed)), calling(Caller(caller, way)):
            return kernel.invoke(let, session_id=session, file=file)

    seen = view("web-session")
    assert (base64.b64decode(seen.picture), seen.source, seen.by) == (b"\xff\xd8abc", "https://x.org/a", "Ada")
    with pytest.raises(HeinzelError, match="Only you see"):
        view("web-session", "agent")
    with pytest.raises(HeinzelError, match="no such picture"):
        view("web-session", file="f-zzzzzz")
    assert path.is_file()
    monkeypatch.setattr(type(crud.repository), "deletion_state", lambda *_: "deleting")
    with user.local("cli"):
        kept.forget()
    assert not path.exists()


def test_a_picture_is_kept_under_the_name_of_what_it_shows(house):
    says(house, "Show me a robin.", "asked", pictures("Robin"))
    [thing] = [each for each in WebPictures(house.crud, house.session).all() if each.came_from == "web"]
    assert SimpleNamespace(name=thing.name, whose=thing.whose) == SimpleNamespace(
        name="Robin", whose="commons.wikimedia.org"
    )
