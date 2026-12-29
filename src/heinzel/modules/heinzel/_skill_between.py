"""Skills on the other Macs of a person: what goes there, and what happens when one arrives (ADR 0237).

How they travel is not said here (ADR 0246). A skill that arrives waits for the person's yes on this Mac, whatever was
said on the other one. Later changes need none as long as only the person made them; one by a Heinzel, or by somebody
who had read a stranger's words or private data, waits again. Whoever carries skills never writes into their folder: hz
would take that for a change by the person's own hand.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._news_parts",
    "heinzel.modules.heinzel._skill_folder",
    "heinzel.modules.heinzel._skill_lock",
    "heinzel.modules.heinzel._skill_text",
]

import contextlib
import hashlib
import json
import unicodedata
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Final

from pydantic import AwareDatetime, ConfigDict, Field, TypeAdapter, ValidationError

from heinzel import HeinzelError, NoticeKind, Notifications
from heinzel.modules.heinzel._news_parts import tell_shelf
from heinzel.modules.heinzel._note_models import NoteBy
from heinzel.modules.heinzel._skill_folder import Contents
from heinzel.modules.heinzel._skill_lock import nudge
from heinzel.modules.heinzel._skill_records import (
    ChangedMeanwhileError,
    Kept,
    Known,
    ThereAlreadyError,
    about_of,
    checked,
    known_of,
    print_of,
)
from heinzel.modules.heinzel._skill_shelf import SkillShelf
from heinzel.modules.heinzel._skill_text import as_file, cleaned, name_for, taken_apart, title_of
from heinzel.spec._model import BaseModel
from heinzel.spec._skill_declarations import MAX_FILE, MAX_FILES, MAX_SKILL_FILE, SKILL_FILE

if TYPE_CHECKING:
    import sqlite3
    from collections.abc import Collection, Mapping


_WRITTEN: Final = frozenset({"made", "changed"})
"""How a version came about that the person wrote in hz. Going back brings older words, and whatever can write into the
folder is taken for the person at home only: neither counts as them on another Mac."""
_STEPS: Final = 20
"""How many versions go along; a yes for an older one is asked again."""
_AT_ONCE: Final = 3
"""How many skills other Macs may take away in a day without a press."""
_FILES: Final = TypeAdapter(dict[str, str])
MOST: Final = 2 * (MAX_SKILL_FILE + MAX_FILES * MAX_FILE)
"""The most bytes of a whole skill on its way."""


class Going(BaseModel):
    """What stands here: one line for each skill."""

    name: str
    print: str = Field(default="", description="The hash of its text as it travels; empty when there is none to read.")
    gone: bool = Field(default=False, description="Somebody deleted it here; it goes on the other Macs too.")
    held: bool = Field(default=False, description="It stays here for now and is not deleted: it waits for a yes.")
    kept: int = Field(default=0, description="How often the person kept it here after another Mac had deleted it.")


class WaitsForPressError(HeinzelError):
    """Too many were deleted on the other Mac at once, or one by a Heinzel: it stays here until the person says so."""


class Step(BaseModel):
    """One version on the way to the one that is sent."""

    print: str
    person: bool = Field(description="Whether the person wrote it, with nothing of others or private before them.")


class Facts(BaseModel):
    """What goes beside the text of a skill: a claim of one of the person's own Macs, never a yes."""

    model_config = ConfigDict(extra="ignore")  # what a later hz adds

    by: NoteBy = Field(default_factory=NoteBy)
    at: AwareDatetime
    source: str = Field(default="", max_length=500, description="Where it was brought in from, if it was.")
    after_reading: bool = False
    steps: list[Step] = Field(
        default_factory=list[Step],
        max_length=_STEPS,
        description="Its versions, the oldest first; none: ask again.",
    )


class SkillsBetween(SkillShelf):
    """The same skills, for the way to and from another Mac."""

    def _changed(self) -> None:
        """What arrives is there already: nobody has to go for it."""

    def going(self) -> list[Going]:
        """Every skill here, also those that don't go."""
        every = self.all()
        with self._alone() as db:
            kept = {row["skill"]: int(row["kept"]) for row in db.execute("SELECT skill, kept FROM leaves")}
        found = dict[str, Going]()
        for each in every:
            if each.state == "retired":
                # Only what hz itself put there after a yes. A folder that is missing may be moved, or not there yet.
                gone = each.was == "on" and self.folder.in_trash(each.id)
                found.setdefault(each.name, Going(name=each.name, gone=gone, held=not gone))
                continue
            stands = ""
            with contextlib.suppress(HeinzelError):  # one that can't be read, or that can't travel, stays here
                stands = _hash(self._packed(each))
            held = each.state != "on" or not stands
            found[each.name] = Going(name=each.name, print=stands, held=held, kept=kept.get(each.id, 0))
        return list(found.values())

    def packed(self, name: str) -> bytes:
        """The whole of one that goes, always the same bytes for the same skill.

        Raises:
            HeinzelError: If it doesn't go, or not any more.
        """
        return self._packed(self._on(name))

    def facts(self, name: str) -> Facts:
        """What goes beside it; also for one that was deleted.

        Raises:
            HeinzelError: If it doesn't go.
        """
        there = [each for each in self.all() if each.name == name]
        if there and all(each.state == "retired" for each in there):
            return Facts(by=_plain(there[0].by), at=there[0].gone or there[0].at)
        on = self._on(name)
        kept = self.versions(on)[:_STEPS]
        return Facts(
            by=_plain(on.by),
            at=on.at,
            source=on.source,
            after_reading=on.after_reading,
            steps=[Step(print=_hash(pack(each.files)), person=_by_the_person(each)) for each in reversed(kept)],
        )

    def _on(self, name: str) -> Known:
        for each in self.all():
            if each.name == name and each.state == "on":
                return each
        msg = f"“{name[:80]}” doesn't go to another Mac"
        raise HeinzelError(msg)

    def _packed(self, known: Known) -> bytes:
        """What stands here.

        Raises:
            HeinzelError: If it can't be read just now, is only half there, or can't travel.
        """
        kept = self._version(known.id, known.version)
        if kept is None or print_of(self.folder.read(known.name).texts) != known.print:
            msg = f"The text of “{known.name}” can't be read just now"
            raise HeinzelError(msg)
        return pack(checked(kept.files))

    def arrived(  # noqa: PLR0913 - what came, from where, and over what
        self,
        name: str,
        packed: bytes | None,
        facts: Facts,
        *,
        mac: str,
        was: str | None,
        together: int,
        beside: str = "",
    ) -> str:
        """Put a skill from another Mac in place, whole and just as it was sent; None puts it in the trash.

        `mac`: how the person knows that Mac. `was`: the `Going.print` that stood here when it was asked for, None for
        none. `together`: how many skills this visit takes away; hz counts those of the last day too. The answer is
        the print that stands here now, empty for none. `beside`: both Macs changed it, and what stands here goes on
        under this second name, so that the one that comes can have the first.

        Raises:
            ChangedMeanwhileError: If something else stands here by now.
            ThereAlreadyError: If what stands here was never on both Macs. It is another skill then: one that comes
                needs another name, and a deletion doesn't mean this one.
            WaitsForPressError: If so many are to go, or a Heinzel deleted it, that the person says it first.
            HeinzelError: If it can't be a skill here. Nothing is written in any of these cases.
        """
        if name_for(name) != name:
            msg = f"“{name[:80]}” is no name of a skill"
            raise HeinzelError(msg)
        files, mac = None if packed is None else unpack(packed), _line(mac) or "another Mac"
        facts = facts.model_copy(update={"at": min(facts.at, datetime.now(UTC))})
        with self._alone() as db:
            line = db.execute("SELECT id FROM skills WHERE name = ? AND state != 'retired'", (name,)).fetchone()
            now = None if line is None else known_of(self._row(db, line["id"]))
            if now is not None and now.state == "waits" and not now.came:
                raise ThereAlreadyError(now)
            stands = None if now is None else _hash(self._packed(now))
            if stands != was:
                raise ChangedMeanwhileError(name)
            after = None if files is None else _hash(pack(files))
            if now is not None and stands not in {after, self._shared(db, now.id, mac)}:
                if files is None or not beside:
                    raise ThereAlreadyError(now)
                self._set_beside(db, now, beside)
            else:
                beside = ""
            if files is None:
                said = self._away(db, now, facts, mac, together) if now is not None else ""
            else:
                said = self._later(db, now, facts, files, mac) if now else self._first(db, facts, name, files, mac)
        self._tell(said, name, mac, facts, beside)
        if said in {"asks", "asks-one"}:
            msg = f"“{name}” was deleted on {mac}; it stays here until your person says so"
            raise WaitsForPressError(msg)
        return after or ""

    def _set_beside(self, db: "sqlite3.Connection", now: Known, name: str) -> None:
        """Keep what stands here under a second name, just as it is: its yes, its marks, its writer, for whom it is off.

        Raises:
            HeinzelError: If that name is taken, or it can't be written.
        """
        files, last = unpack(renamed(self._packed(now), name)), self._version(now.id, now.version)
        line = db.execute("SELECT id FROM skills WHERE name = ? AND state != 'retired'", (name,)).fetchone()
        if line is not None and self._packed(known_of(self._row(db, line["id"]))) == pack(files):
            skill = str(line["id"])  # hz ended after this one
        else:
            facts = Facts(by=now.by, at=now.at, source=now.source, after_reading=now.after_reading)
            skill = self._put(db, facts, name, files, what=last.what if last is not None else "came", mac=now.came)
        db.execute("INSERT OR IGNORE INTO off SELECT ?, heinzel FROM off WHERE skill = ?", (skill, now.id))
        if now.state == "on":  # else it waits already, or an earlier try has settled it
            db.execute("UPDATE skills SET state = 'on' WHERE id = ?", (skill,))
        db.commit()

    def both_have(self, name: str, stands: str, *, mac: str) -> None:
        """Keep that `mac` has this text of a skill too: it took it from here, or it had the same already.

        Only then can that Mac change or delete it here. `stands`: the `Going.print` of that text; one that was never
        here changes nothing.
        """
        with self._alone() as db:
            line = db.execute("SELECT id FROM skills WHERE name = ? AND state != 'retired'", (name,)).fetchone()
            known = None if line is None else known_of(self._row(db, line["id"]))
            if known is not None and any(_hash(pack(each.files)) == stands for each in self.versions(known)):
                self._share(db, known.id, _line(mac) or "another Mac", stands)

    @staticmethod
    def _shared(db: "sqlite3.Connection", skill: str, mac: str) -> str | None:
        """The last text this Mac and that one both had."""
        row = db.execute("SELECT print FROM shared WHERE skill = ? AND mac = ?", (skill, mac)).fetchone()
        return None if row is None else str(row["print"])

    @staticmethod
    def _share(db: "sqlite3.Connection", skill: str, mac: str, stands: str) -> None:
        db.execute("INSERT OR REPLACE INTO shared VALUES (?, ?, ?)", (skill, mac, stands))

    def _later(self, db: "sqlite3.Connection", now: Known, facts: Facts, files: dict[str, str], mac: str) -> str:
        """The next version. It waits before the folder is touched: if hz ends halfway, nothing counts without a yes.

        Raises:
            HeinzelError: If it can't be written.
        """
        yes = was = _hash(self._packed(now))
        if now.state == "waits":  # what the person said yes to before, if there was anything
            yes = str(db.execute("SELECT yes FROM came WHERE skill = ?", (now.id,)).fetchone()["yes"])
        keeps = self._still_yes(now, facts, files, yes)
        marked = facts.after_reading or now.after_reading  # a mark never goes on the way
        source, about = _line(facts.source) or now.source, self._row(db, now.id)["about"]
        db.execute(
            "UPDATE skills SET state = 'waits', source = ?, about = json_set(about, '$.after_reading', json(?))"
            " WHERE id = ?",
            (source, json.dumps(marked), now.id),
        )
        self._came(db, now.id, mac, yes)
        db.execute("UPDATE leaves SET mac = '' WHERE skill = ?", (now.id,))  # a change wins over a deletion
        db.commit()
        try:
            self._next(db, now, _plain(facts.by), now.name, files, what="came", after_reading=marked, at=facts.at)
        except HeinzelError:
            with contextlib.suppress(HeinzelError):
                if _hash(self._packed(now)) == was:  # nothing was written, so it is what it was
                    back = (now.state, now.source, about, now.id)
                    db.execute("UPDATE skills SET state = ?, source = ?, about = ? WHERE id = ?", back)
                    db.commit()
            raise
        if marked and not now.after_reading:
            self._mark(db, now.id)
        db.execute("UPDATE skills SET state = ? WHERE id = ?", ("on" if keeps else "waits", now.id))
        self._share(db, now.id, mac, _hash(pack(files)))
        return "" if keeps else "changed"

    def _mark(self, db: "sqlite3.Connection", skill: str) -> None:
        """Keep that it was written after reading, also with a text that stood here already: that is no new version."""
        known = known_of(self._row(db, skill))
        kept = self._version(skill, known.version)
        if kept is not None and not kept.after_reading:
            self._keep(skill, kept.model_copy(update={"after_reading": True}))
        db.execute("UPDATE skills SET about = json_set(about, '$.after_reading', json('true')) WHERE id = ?", (skill,))

    def _first(self, db: "sqlite3.Connection", facts: Facts, name: str, files: dict[str, str], mac: str) -> str:
        skill = self._put(db, facts, name, files, what="came", mac=mac)
        self._share(db, skill, mac, _hash(pack(files)))
        return "new"

    def _put(  # noqa: PLR0913 - all of a new one
        self, db: "sqlite3.Connection", facts: Facts, name: str, files: dict[str, str], *, what: str, mac: str
    ) -> str:
        """A new one that waits. It stands in the list before its folder does, so it is never taken for another.

        Raises:
            HeinzelError: If it can't be written, or its name is taken.
        """
        if self.folder.there(name):
            msg = f"A folder “{name}” is there already and can't be read as a skill; it needs another name"
            raise HeinzelError(msg)
        self._is_free(db, name)
        kept = Kept(
            number=1,
            name=name,
            files=files,
            by=_plain(facts.by),
            at=facts.at,
            what=what,
            after_reading=facts.after_reading,
        )
        about = about_of(taken_apart(files[SKILL_FILE]), Contents(files, []), marked=facts.after_reading)
        skill = self._insert(db, kept, about, state="waits", source=_line(facts.source))
        if mac:
            self._came(db, skill, mac, "")
        db.commit()
        try:
            self.folder.write(name, files)
        except HeinzelError:
            self.folder.throw_away(name, skill)
            self._forget(db, skill)
            db.commit()
            raise
        db.execute("UPDATE skills SET seen = ? WHERE id = ?", (json.dumps(self.folder.print(name)), skill))
        return skill

    def _away(self, db: "sqlite3.Connection", now: Known, facts: Facts, mac: str, together: int) -> str:
        asked = db.execute("SELECT 1 FROM leaves WHERE skill = ? AND mac != ''", (now.id,)).fetchone()
        today = datetime.now(UTC)
        db.execute("DELETE FROM taken WHERE at < ?", ((today - timedelta(days=1)).isoformat(),))
        taken = db.execute("SELECT COUNT(*) AS many FROM taken").fetchone()["many"]
        many, heinzel = max(together, taken + 1) > _AT_ONCE, facts.by.heinzel or facts.by.name
        if many or heinzel or asked:  # asked once, it goes on waiting when fewer are left too
            db.execute(
                "INSERT INTO leaves VALUES (?, ?, 0) ON CONFLICT (skill) DO UPDATE SET mac = excluded.mac",
                (now.id, mac),
            )
            return "asks" if many or not heinzel else "asks-one"
        self._throw(db, now, _plain(facts.by))
        db.execute("INSERT OR REPLACE INTO taken VALUES (?, ?)", (now.id, today.isoformat()))
        return "gone"

    def _still_yes(self, now: Known, facts: Facts, files: dict[str, str], yes: str) -> bool:
        """Whether the yes for the text `yes` holds for these files.

        It is that text; or the person alone wrote every version since, and nothing but the words of its SKILL.md is
        different: what commands run and what it asks for is read here each time.
        """
        if not yes or facts.source or facts.after_reading:
            return False
        after = _hash(pack(files))
        if after == yes:
            return True
        prints = [each.print for each in facts.steps]
        read = next((each.files for each in self.versions(now) if _hash(pack(each.files)) == yes), None)
        if read is None or yes not in prints or prints[-1] != after:
            return False
        since = facts.steps[len(prints) - prints[::-1].index(yes) :]
        return all(each.person for each in since) and _beside(read) == _beside(files)

    def _tell(self, said: str, name: str, mac: str, facts: Facts, beside: str) -> None:
        """One line for the person, in hz's words: which skill, and which Mac."""
        titles = {
            "new": ("The skill “{title}” came from {mac}", "It is off until you have read it and say yes."),
            "changed": (
                "The skill “{title}” was changed on {mac}",
                "It is off until you have read it and say yes. A job that uses it can't run until then.",
            ),
            "gone": ("The skill “{title}” was deleted on {mac}", "Here it is in the trash for 30 days."),
            "asks-one": (
                "A Heinzel deleted the skill “{title}” on {mac}",
                "It stays here until you say so on the page Skills.",
            ),
            "asks": ("Several skills were deleted on {mac}", "They stay here until you say so on the page Skills."),
        }
        if said not in titles:
            return
        title, body = titles[said]
        if beside:
            body = f"Your text of this Mac goes on as “{title_of(beside)}”. {body}"
        many = said == "asks"  # one line for all of them, once a day
        with contextlib.suppress(HeinzelError, NotImplementedError):  # a lost line keeps no skill back
            self._kernel.resolve(Notifications).emit(
                NoticeKind.HEINZEL,
                title.format(title=title_of(name), mac=mac),
                body,
                route="/heinzel/skills" if said in {"asks", "asks-one", "gone"} else f"/heinzel/skill/{name}",
                command="hz heinzel skills",
                key=f"skill-{said}-{mac if many else name}-{facts.at.isoformat()[: 10 if many else 19]}",
            )

    # Several that were deleted there ----------------------------------------------------------------------------------

    def leaving(self) -> dict[str, str]:
        """The skills that were deleted on another Mac and wait here for a press, by id, with that Mac."""
        with self._alone() as db:
            return {row["skill"]: row["mac"] for row in db.execute("SELECT skill, mac FROM leaves WHERE mac != ''")}

    def decide(self, names: "Collection[str]", *, keep: bool) -> None:
        """Let those of `names` that wait for it go here too, or keep them; then they go back to the other Macs."""
        waits = self.leaving()
        for each in self.all():
            if each.id in waits and each.name in names and each.state != "retired":
                with self._alone() as db:
                    db.execute("UPDATE leaves SET mac = '', kept = kept + ? WHERE skill = ?", (int(keep), each.id))
                    if not keep:
                        self._throw(db, known_of(self._row(db, each.id)), NoteBy())
        nudge(self._kernel)
        tell_shelf(self.own.parents[2])  # what waited stands in no version

    @staticmethod
    def _came(db: "sqlite3.Connection", skill: str, mac: str, yes: str) -> None:
        db.execute("INSERT OR REPLACE INTO came VALUES (?, ?, ?)", (skill, mac, yes))


def pack(files: "Mapping[str, str]") -> bytes:
    """The files of a skill as they travel: one text with sorted paths, the same on every Mac."""
    named = {unicodedata.normalize("NFC", path): text for path, text in files.items()}
    return json.dumps(named, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode(errors="replace")


def unpack(packed: bytes) -> dict[str, str]:
    """The files in `packed`.

    Raises:
        HeinzelError: If they are no skill, or could not stand here letter for letter.
    """
    if len(packed) > MOST:
        msg = "This is too long for a skill"
        raise HeinzelError(msg)
    try:
        files = _FILES.validate_json(packed, strict=True)
    except ValidationError:
        msg = "This is no skill from another Mac"
        raise HeinzelError(msg) from None
    if SKILL_FILE not in files:
        msg = f"A skill came without its {SKILL_FILE}"
        raise HeinzelError(msg)
    if len({path.casefold() for path in files}) != len(files):
        msg = "Two files of a skill from another Mac have one name here"
        raise HeinzelError(msg)
    if pack(checked(files)) != packed:
        msg = "A skill from another Mac has letters in it that nobody can see"
        raise HeinzelError(msg)
    taken_apart(files[SKILL_FILE])
    return files


def renamed(packed: bytes, name: str) -> bytes:
    """The same skill under another name, which also stands in its text.

    Raises:
        HeinzelError: If it is no skill, or that is no name.
    """
    if name_for(name) != name:
        msg = f"“{name[:80]}” is no name of a skill"
        raise HeinzelError(msg)
    files = unpack(packed)
    return pack(files | {SKILL_FILE: as_file(name, taken_apart(files[SKILL_FILE]))})


def _hash(packed: bytes) -> str:
    return hashlib.sha256(packed).hexdigest()


def _beside(files: "Mapping[str, str]") -> object:
    """All of a skill but the words of its SKILL.md: the other files, and what it asks for."""
    rest = {path: text for path, text in files.items() if path != SKILL_FILE}
    head = {key: value for key, value in taken_apart(files[SKILL_FILE]).head.items() if key != "description"}
    return rest, head


def _by_the_person(version: Kept) -> bool:
    own = version.by.heinzel is None and not version.by.name
    return own and version.what in _WRITTEN and not version.after_reading


def _plain(by: NoteBy) -> NoteBy:
    """The writer without the answer in a chat, which is on the other Mac."""
    return NoteBy(heinzel=by.heinzel and _line(by.heinzel), name=_line(by.name))


def _line(text: str) -> str:
    return " ".join(cleaned(text).split())[:200]


__all__ = ["Facts", "Going", "SkillsBetween", "Step", "WaitsForPressError", "pack", "renamed", "unpack"]
