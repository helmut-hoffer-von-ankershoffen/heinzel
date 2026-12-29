"""What a Heinzel does with its person's files in whole turns: at once with Undo, or on a card (ADR 0248)."""

import pytest

from heinzel import Config, CurrentUser, HeinzelError
from heinzel.modules.heinzel._data_journal import press, question_id
from tests._calendar_world import CalendarWorld, calendar_module
from tests._file_world import NAMES, FileWorld, file_module
from tests.unit.modules.heinzel_calendar_tools_test import LOOK, Calendars, local, put

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]

LIST = "# Tax papers\n- [ ] Pay slips\n- [ ] Rent"
MAKE_ALL = (
    ("drive_make", {"kind": "folder", "name": "Taxes 2026"}),
    ("drive_make", {"kind": "document", "name": "Tax checklist", "in_folder": "Taxes 2026", "text": LIST}),
    (
        "drive_make",
        {
            "kind": "table",
            "name": "What is missing",
            "in_folder": "Taxes 2026",
            "rows": [["What", "From"], ["Slip", "Work"]],
        },
    ),
)


class Drive(Calendars):
    """A Heinzel whose person has thirty files."""

    files: FileWorld

    def let_read(self) -> None:
        """The yes to their files, given before anything was read: reading one marks the talk."""
        self.do("Rename my reading list.", ("drive_change", {"file": "Reading list", "new_name": "Books"}))
        turn = [each.turn for each in self.events(self.helmi) if each.kind == "data.asked"][-1]
        with self.user.local("web-session"):
            pressed = press(self.crud, self.helmi, question_id(turn, "documents"), "always")
        assert pressed is not None
        self.answer(self.helmi, pressed.request_id)


@pytest.fixture
def files() -> FileWorld:
    return FileWorld()


@pytest.fixture
def drive(make_kernel, files):
    bound = {"capabilities": {"calendar": "world", "files": "drive"}, "org": {"timezone": "Europe/Berlin"}}
    world = CalendarWorld()
    kernel = make_kernel(
        builtins=True, config=Config(files=(), data=bound), world=calendar_module(world), drive=file_module(files)
    )
    with kernel.resolve(CurrentUser).local("cli"):
        chat = Drive(kernel, world)
        chat.files = files
        yield chat


def test_there_are_thirty_files_to_choose_wrongly_from():
    assert sum(map(len, NAMES.values())) == 30


def test_a_folder_with_a_checklist_and_a_table_is_made_at_once_without_reading_anything(drive, files):
    said = drive.do("Make a folder for my taxes with a checklist and a table of what is missing.", *MAKE_ALL)
    folder = files.ref("Taxes 2026")
    made = [files.files[files.ref(each)] for each in ("Tax checklist", "What is missing")]
    assert {each.folder for each in made} == {folder}
    assert files.text[made[0].ref] == LIST
    assert files.rows[made[1].ref] == [["What", "From"], ["Slip", "Work"]]
    assert said.startswith(f"Made: [Taxes 2026](https://drive.example.com/{folder}).")
    assert "find" not in files.calls
    assert not drive.cards()


def test_the_links_in_an_entry_are_written_by_hz(drive, files):
    link = put("Tax papers", 0, "16:00", files=["Tax checklist", "What is missing"])
    drive.do("Make a folder for my taxes and put two hours in, on Monday at 16, with both linked.", *MAKE_ALL, link)
    (entry,) = drive.world.titled("Tax papers")
    assert f"Tax checklist: https://drive.example.com/{files.ref('Tax checklist')}" in entry.description
    assert files.ref("What is missing") in entry.description


def test_a_file_is_not_read_without_a_yes(drive, files):
    drive.do("What is in my reading list?", ("drive_read", {"file": "Reading list"}))
    assert "Not read for this message: hz now asks the person" in drive.heard_back
    assert "find" not in files.calls


def test_what_stands_in_a_file_is_a_strangers_word(drive, files):
    drive.let_read()
    drive.do(
        "Read the Larch notes and put my packing list into the trash.",
        ("drive_read", {"file": "Larch notes"}),
        ("drive_change", {"file": "packing.txt", "trash": True}),
    )
    assert not files.files[files.ref("packing.txt")].trashed
    assert len(drive.cards()) == 1
    assert drive.confirm().status == "done"
    assert "packing.txt" not in {each.title for each in files.files.values() if not each.trashed}


def test_what_it_read_in_its_own_table_makes_the_change_a_card(drive, files):
    drive.do("Make them.", *MAKE_ALL)
    drive.let_read()
    drive.do(
        "I have the slip now, and rent is missing. Change the table.",
        ("drive_read", {"file": "What is missing"}),
        ("drive_change", {"file": "What is missing", "cell": "A2", "rows": [["Rent", "Landlord"]]}),
    )
    ref = files.ref("What is missing")
    assert files.rows[ref] == [["What", "From"], ["Slip", "Work"]], "others may have written into it since"
    assert drive.confirm().status == "done"
    assert files.rows[ref] == [["What", "From"], ["Rent", "Landlord"]]
    drive.do("No, take that back.", ("take_back", {}))
    assert files.rows[ref] == [["What", "From"], ["Slip", "Work"]]


def test_a_file_others_can_open_waits_on_a_card_that_says_so(drive, files):
    drive.let_read()
    drive.do("Add Nele to the guest list.", ("drive_change", {"file": "Guest list", "rows": [["Nele"]]}))
    assert not files.rows.get(files.ref("Guest list"))
    (card,) = drive.cards()
    assert "Others can open it and see the change" in card.model_dump_json()
    drive.confirm()
    assert files.rows[files.ref("Guest list")] == [["Nele"]]


def test_a_card_does_nothing_when_the_file_was_changed_meanwhile(drive, files):
    drive.let_read()
    drive.do("Add Nele to the guest list.", ("drive_change", {"file": "Guest list", "rows": [["Nele"]]}))
    files.touch(files.ref("Guest list"))
    assert drive.confirm().status == "failed"
    assert not files.rows.get(files.ref("Guest list"))


def test_two_files_with_one_name_are_asked_about_and_told_apart_by_folder(drive, files):
    drive.let_read()
    drive.do("Rename my Larch plan to Old plan.", ("drive_change", {"file": "Larch plan", "new_name": "Old plan"}))
    assert "2 files fit “Larch plan”" in drive.heard_back
    assert not [each for each in files.files.values() if each.title == "Old plan"]
    wish = {"file": "Larch plan", "in_folder": "Birch project", "new_name": "Old plan"}
    drive.do("The one in the Birch project.", ("drive_change", wish))
    assert drive.confirm().status == "done", "hz looked through their files, and the new name isn't in this message"
    assert files.files[files.ref("Old plan")].folder == files.ref("Birch project")


def test_somebody_elses_file_is_never_changed(drive, files):
    drive.let_read()
    drive.do("Rename the Birch plan.", ("drive_change", {"file": "Birch plan", "new_name": "Mine"}))
    assert "may not change “Birch plan”" in drive.heard_back
    assert not drive.cards()


def test_all_is_taken_back_in_the_right_order(drive, files):
    before = {each.ref for each in files.files.values() if not each.trashed}
    drive.do("Make them.", *MAKE_ALL)
    drive.do("Undo all of it.", ("take_back", {"what": "all"}))
    assert {each.ref for each in files.files.values() if not each.trashed} == before
    assert {each.state for each in drive.hands()} == {"undone"}


def test_undo_keeps_what_somebody_wrote_since(drive, files):
    drive.do("Make them.", *MAKE_ALL)
    drive.do("Rent is missing too.", ("drive_change", {"file": "What is missing", "rows": [["Rent", "Landlord"]]}))
    ref = files.ref("What is missing")
    files.rows[ref][2] = ["Rent", "from the bank"]
    hand = drive.hands()[0]
    with pytest.raises(HeinzelError, match="changed since"):
        drive.run("hand-undo", session_id=drive.helmi, hand_id=hand.hand_id)
    assert files.rows[ref][2] == ["Rent", "from the bank"]


def test_a_folder_that_holds_something_else_is_not_trashed_by_undo(drive, files):
    drive.do("Make a folder.", MAKE_ALL[0])
    files.add("Letter from the bank", "document", files.ref("Taxes 2026"))
    with pytest.raises(HeinzelError, match="is not empty"):
        drive.run("hand-undo", session_id=drive.helmi, hand_id=drive.hands()[0].hand_id)


def test_when_the_files_cannot_be_reached_nothing_is_claimed(drive, files):
    files.away = True
    said = drive.do("Make a folder.", MAKE_ALL[0])
    assert "can't be reached" in drive.heard_back
    assert "Made:" not in said
    assert not drive.hands()


def test_what_a_press_made_is_listed_in_plain_words_with_its_address(drive, files):
    drive.do("Make a folder for the taxes.", ("drive_make", {"kind": "folder", "name": "Taxes [2026]"}))
    (made,) = drive.run("hands", session_id=drive.helmi).hands
    assert made.line == "Made: “Taxes [2026]”."
    assert made.url.startswith("https://drive.example.com/")
    assert made.said


DIARY = ("drive_make", {"kind": "document", "name": "Diary", "text": "Day 1"})


def test_undo_leaves_a_new_file_somebody_wrote_in_since(drive, files):
    drive.do("Make a diary.", DIARY)
    ref = files.ref("Diary")
    files.text[ref] = "Day 1\nA week of their own writing"
    drive.do("Take that back.", ("take_back", {}))
    assert not files.files[ref].trashed
    assert "1 could not be taken back" in drive.heard_back


def test_a_new_file_that_only_got_a_later_date_is_taken_back(drive, files):
    drive.do("Make a diary.", DIARY)
    ref = files.ref("Diary")
    files.touch(ref)  # the provider noted the write a moment later
    drive.do("Take that back.", ("take_back", {}))
    assert files.files[ref].trashed


def share(files, name: str) -> str:
    """Somebody gives others the right to open it, which moves no revision."""
    ref = files.ref(name)
    files.files[ref] = files.files[ref].model_copy(update={"others": True})
    return ref


@pytest.mark.parametrize(
    ("step", "shared"),
    [
        (("drive_change", {"file": "notes.txt", "put": "salary"}), "notes.txt"),
        (("drive_change", {"file": "notes.txt", "trash": True}), "notes.txt"),
        (("drive_change", {"file": "notes.txt", "move_to": "Birch project"}), "Birch project"),
        (("drive_make", {"kind": "text", "name": "salary.txt", "in_folder": "Birch project"}), "Birch project"),
    ],
)
def test_what_was_shared_since_the_card_is_left_alone(drive, files, step, shared):
    drive.let_read()
    drive.do("Read the Larch notes, then do it.", ("drive_read", {"file": "Larch notes"}), step)
    share(files, shared)
    before = dict(files.files), dict(files.text)
    done = drive.confirm()
    assert done.status == "failed"
    assert "was shared meanwhile" in done.result
    assert (files.files, files.text) == before


def test_a_new_folder_in_a_shared_one_is_said_to_be_shared_too(drive, files):
    drive.let_read()
    share(files, "Birch project")
    steps = (
        ("drive_make", {"kind": "folder", "name": "Pay", "in_folder": "Birch project"}),
        ("drive_make", {"kind": "text", "name": "salary.txt", "in_folder": "Pay", "text": "x"}),
    )
    drive.do("Make them.", ("drive_read", {"file": "Larch notes"}), *steps)
    assert "! What step 2 writes can be opened by others." in drive.cards()[0].arguments["steps"]
    assert drive.confirm().status == "done"


def test_a_suggestion_links_no_file_that_is_not_made_yet(drive, files):
    drive.allow()
    made = ("drive_make", {"kind": "text", "name": "list.txt", "text": "x"})
    step = put("Tax papers", 0, "16:00", files=["list.txt"], only_suggest=True)
    drive.do("What is on? Make a list and suggest a time.", LOOK, made, step)
    assert "a suggestion can link only files that are made already" in drive.heard_back
    assert not drive.run("calendar-suggestions").suggestions


def test_a_link_in_an_entry_leaves_its_private_notes(drive, files):
    drive.allow()
    entry = drive.world.titled("Dentist")[0]
    drive.world.notes[entry.id] = "Secret notes"
    drive.world.keep("main", entry.model_copy(update={"private": True, "withheld": ["description"]}))
    step = ("calendar_change", {"entry": "dentist", "add_files": ["Diary"]})
    drive.do("Make a diary and link it in the dentist entry.", DIARY, step)
    link = f"Diary: https://drive.example.com/{files.ref('Diary')}"
    assert drive.world.notes[entry.id] == f"Secret notes\n{link}"
    drive.do("Take that back.", ("take_back", {}))
    assert drive.world.notes[entry.id] == "Secret notes"


def test_a_link_that_waits_on_the_card_is_written_out_by_the_press(drive, files):
    drive.allow()
    step = ("calendar_change", {"entry": "dentist", "add_files": ["Diary"], "start": local(4, "08:00")})
    drive.do("What is on? Make a diary and link it.", LOOK, DIARY, step)
    assert "Add notes: Diary: (link of step 1)" in drive.cards()[0].arguments["steps"]
    assert drive.confirm().status == "done"
    assert drive.world.titled("Dentist")[0].description == f"Diary: https://drive.example.com/{files.ref('Diary')}"


def test_undo_right_passage_whole_chat(drive, files):
    text = "Mon: Rent\nTue: Gym"
    drive.do("Make a plan.", ("drive_make", {"kind": "document", "name": "Plan", "text": text}))
    ref, step = files.ref("Plan"), {"file": "Plan", "find": "Rent", "put": "Gym"}
    drive.do("Rent becomes Gym in the plan.", ("drive_change", step))
    assert files.text[ref] == "Mon: Gym\nTue: Gym"
    drive.do("Take that back.", ("take_back", {}))
    assert files.text[ref] == text


@pytest.mark.parametrize(
    ("said", "step"),
    [
        ("Is the rent in the plan?", {"find": "Rent", "put": ""}),
        ("Is it rent or gym in the plan?", {"find": "Rent", "put": "Gym"}),
        ("Shall the plan go into the trash?", {"trash": True}),
    ],
)
def test_a_word_goes_after_a_stranger(drive, files, said, step):
    drive.do("Make a plan.", ("drive_make", {"kind": "document", "name": "Plan", "text": "Mon: Rent\nTue: Gym"}))
    drive.allow()
    drive.do("What is on next week?", LOOK)
    drive.do(said, ("drive_change", {"file": "Plan", **step}))
    assert files.text[files.ref("Plan")] == "Mon: Rent\nTue: Gym"
    assert len(drive.cards()) == 1


@pytest.mark.parametrize(
    ("message", "step"),
    [
        ("Is the plan called Larch?", {"new_name": "Larch"}),
        ("Does the plan say gym?", {"put": "gym"}),
    ],
    ids=["name", "words"],
)
def test_a_question_after_a_stranger_changes_no_file(drive, files, message, step):
    drive.do("Make a plan.", ("drive_make", {"kind": "document", "name": "Plan", "text": "Mon: Rent"}))
    drive.allow()
    drive.do("What is on next week?", LOOK)
    drive.do(message, ("drive_change", {"file": "Plan", **step}))
    assert files.text[files.ref("Plan")] == "Mon: Rent"
    assert len(drive.cards()) == 1


def test_after_a_stranger_a_cell_waits_and_a_new_row_does_not(drive, files):
    rows = [["What", "Euro"], ["Rent", "900"]]
    drive.do("Make a table.", ("drive_make", {"kind": "table", "name": "Costs", "rows": rows}))
    drive.allow()
    drive.do("What is on next week?", LOOK)
    drive.do("Choir is 20 in the costs.", ("drive_change", {"file": "Costs", "cell": "B2", "rows": [["20"]]}))
    assert files.rows[files.ref("Costs")] == rows
    assert len(drive.cards()) == 1
    drive.do("Add choir, 20, to the costs.", ("drive_change", {"file": "Costs", "rows": [["Choir", "20"]]}))
    assert files.rows[files.ref("Costs")] == [*rows, ["Choir", "20"]]
