"""Count what talking costs as Heinzels, topics, messages and notes grow.

    uv run python scripts/talk_bench.py FOLDER [SIZE ...]      SIZE: small, middle, large (all three when none is said)

Each size is a made-up workspace below FOLDER, which has to be new or empty, in a process of its own. For each thing a
Heinzel does it prints the milliseconds and, what does not depend on the machine, how many files it opened and how many
folders it listed. No AI, no network, no hz that runs. Building a size stops growing after `BUILD` seconds, and the line
says how far it came.
"""

# Project-bound: runs in the project environment (`uv run python`) because it imports hz itself.
import argparse
import json
import subprocess
import sys
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from dream_bench import folder_of_its_own, kernel_in

SIZES = {
    "small": {"heinzels": 10, "topics": 10, "messages": 100, "notes": 1_000},
    "middle": {"heinzels": 100, "topics": 500, "messages": 1_000, "notes": 10_000},
    "large": {"heinzels": 1_000, "topics": 5_000, "messages": 5_000, "notes": 48_000},
}
BUILD = 40.0
"""Seconds for each part of building a size, so that a whole size stays within a few minutes."""
LONGEST = 600
"""Seconds one size may take, building and measuring, before it is ended."""
COUNTED = {"open": "files", "os.scandir": "folders", "os.listdir": "folders"}
counts = {"files": 0, "folders": 0}


def _count(event: str, _args: tuple[Any, ...]) -> None:
    if (name := COUNTED.get(event)) is not None:
        counts[name] += 1


def measured(what: Callable[[], object], times: int = 5) -> dict[str, float]:
    """Do it once to warm up, then `times` times: the middle of the milliseconds, and the work of the last one."""
    what()
    spent = list[float]()
    for _ in range(times):
        counts.update(files=0, folders=0)
        began = time.perf_counter()
        what()
        spent.append((time.perf_counter() - began) * 1000)
    return {"ms": round(sorted(spent)[len(spent) // 2], 2), **counts}


def build(many: int, make: Callable[[int], object]) -> int:
    """Make `many`, or as many as there is time for."""
    began = time.monotonic()
    for number in range(many):
        if time.monotonic() - began > BUILD:
            return number
        make(number)
    return many


def note_file(folder: Path, number: int) -> None:
    """A note as a person or a Mac would put it there."""
    tail = "The quince jam needs sugar." if number % 1_000 == 0 else "Nothing to add."
    (folder / f"Note {number}.md").write_text(f"# Note {number}\n\nAbout row {number}. {tail}\n", "utf-8")


def looked(book: Any, ask: Callable[[Any], object]) -> Callable[[], object]:  # noqa: ANN401 - a `NoteBook`
    """One question to the notes as they are now."""

    def now() -> object:
        with book.looking() as look:
            return ask(look)

    return now


def one(where: Path, size: str) -> dict[str, Any]:  # noqa: PLR0915 - one workspace, step by step
    """One workspace of this size, and what each thing costs in it."""
    folder_of_its_own(where)
    kernel = kernel_in(where)
    from heinzel import CurrentUser  # noqa: PLC0415 - only after the folders are set
    from heinzel.modules.heinzel._message_journal import MessageJournal  # noqa: PLC0415
    from heinzel.modules.heinzel._message_models import Address  # noqa: PLC0415
    from heinzel.modules.heinzel._message_names import Names  # noqa: PLC0415
    from heinzel.modules.heinzel._note_book import NoteBook  # noqa: PLC0415
    from heinzel.modules.heinzel._note_models import NoteBy, Whose  # noqa: PLC0415
    from heinzel.modules.heinzel._session_crud import SessionCrud  # noqa: PLC0415
    from heinzel.modules.heinzel._topics import Topics  # noqa: PLC0415

    wanted, user = SIZES[size], kernel.resolve(CurrentUser)
    with user.local("cli"):
        crud, book = kernel.resolve(SessionCrud), NoteBook(kernel)
        journal, ids = MessageJournal(crud), list[str]()
        names = list[str]()

        def heinzel(number: int) -> None:
            name = f"Helmi {number}"
            ids.append(crud.new_chat(f"bench-{number}", name).session_id)
            names.append(name)
            Topics(kernel).follow(ids[-1], f"topic-{number % wanted['topics']}")

        build(wanted["heinzels"], heinzel)

        def message(number: int) -> None:
            by, to = number % len(ids), (number + 1) % len(ids)
            journal.write(
                Address(heinzel=ids[by], name=names[by]),
                [Address(heinzel=ids[to], name=names[to])],
                f"Message {number} about the bake sale.",
                topics=[f"topic-{number % wanted['topics']}"],
                own_word=True,
            )

        said = build(wanted["messages"], message)
        notes = book.folder.root / book.folder.own
        notes.mkdir(parents=True, exist_ok=True)

        noted = build(wanted["notes"], lambda number: note_file(notes, number))
        began = time.perf_counter()
        looked(book, lambda look: len(look.all()))()
        indexed = round((time.perf_counter() - began) * 1000)
        me, last = ids[0], len(ids) - 1
        written = [0]

        def publish() -> None:
            written[0] += 1
            topics = Topics(kernel)
            named = topics.named("topic-0")
            to = [who for who, _ in topics.followers([named]) if who.heinzel != me]
            journal.write(Address(heinzel=me, name=names[0]), to, f"News {written[0]}", topics=[named], own_word=True)

        def send() -> None:
            written[0] += 1
            found = Names(crud, me, kernel).find([names[last]])
            journal.write(Address(heinzel=me, name=names[0]), found, f"Word {written[0]}", own_word=True)

        def receive() -> None:
            facts = journal.facts()
            for each in facts.news(ids[1])[-20:]:
                journal.message(facts, each)

        def write_note() -> None:
            written[0] += 1
            book.make(Whose(NoteBy()), f"Fresh {written[0]}", "A new line.")

        def write_tagged() -> None:
            written[0] += 1
            book.make(Whose(NoteBy()), f"Tagged {written[0]}", "A new line.", ["topic-0"])

        def read_note() -> None:
            with book.looking() as look:
                book.open(look, "Note 7")

        return {
            "size": size,
            "built": {"heinzels": len(ids), "messages": said, "notes": noted, "first_index_ms": indexed},
            "publish": measured(publish),
            "follow": measured(lambda: Topics(kernel).follow(me, "topic-1")),
            "all_topics": measured(lambda: Topics(kernel).all(), 3),
            "discover": measured(lambda: Names(crud, me, kernel).everybody(), 3),
            "send": measured(send),
            "receive": measured(receive),
            "note_search": measured(looked(book, lambda look: look.search(["quince"]))),
            "note_read": measured(read_note),
            "note_write": measured(write_note),
            "note_write_tagged": measured(write_tagged),
        }


def main() -> int:
    """Measure the sizes, each in a process of its own, and print one line of JSON for each."""
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("folder", type=Path)
    parser.add_argument("size", nargs="*", choices=[[], *SIZES], default=[])
    asked = parser.parse_args()
    where, sizes = asked.folder.expanduser().resolve(), asked.size or list(SIZES)
    if len(sizes) == 1:
        sys.addaudithook(_count)
        print(json.dumps(one(where, sizes[0])), flush=True)
        return 0
    again = [sys.executable, __file__]
    return max(subprocess.call([*again, str(where / size), size], timeout=LONGEST) for size in sizes)  # noqa: S603 - this script


if __name__ == "__main__":
    sys.exit(main())
