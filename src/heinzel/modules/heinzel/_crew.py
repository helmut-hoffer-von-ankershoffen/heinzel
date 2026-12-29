"""All Heinzels of the person as one of them knows them, and what an answer changes about them at once (ADR 0220).

Nothing is private between the Heinzels of one person, so one can read all of another. What a stranger may have
written keeps its mark all the same. The list of all holds only what nobody else wrote: names, what each is there for,
times, and what a run said that could read nothing. The rest is told by reading one of them, and marks the turn that
hears it.

Who may change something at once is decided before (`_crew_tools`). A file of its own, which no published hz has loaded
(ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._about_itself",
    "heinzel.modules.heinzel._changes",
    "heinzel.modules.heinzel._crew_beside",
    "heinzel.modules.heinzel._crew_words",
    "heinzel.modules.heinzel._data_journal",
    "heinzel.modules.heinzel._job_first",
    "heinzel.modules.heinzel._job_model",
    "heinzel.modules.heinzel._job_records",
    "heinzel.modules.heinzel._job_runs_on",
    "heinzel.modules.heinzel._job_setup",
    "heinzel.modules.heinzel._job_times",
    "heinzel.modules.heinzel._message_told",
    "heinzel.modules.heinzel._new_self",
    "heinzel.modules.heinzel._older_in_memory",
    "heinzel.modules.heinzel._other_heinzels",
    "heinzel.modules.heinzel._own_view",
    "heinzel.modules.heinzel._said_changes",
    "heinzel.modules.heinzel._said_language",
    "heinzel.modules.heinzel._session_crud",
    "heinzel.modules.heinzel._turn_activity",
    "heinzel.modules.heinzel._turn_talk",
    "heinzel.modules.heinzel._with_sound",
]

import contextlib
import json
import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from functools import cached_property
from typing import TYPE_CHECKING, Any, Final, Literal

from pydantic import JsonValue, ValidationError

from heinzel import HeinzelError, SessionEvent, ThemeLet
from heinzel.modules.heinzel._about_itself import LEFT_OUT, withheld
from heinzel.modules.heinzel._change_models import Author, ChangedElsewhere, HeinzelChange
from heinzel.modules.heinzel._changes import Changes
from heinzel.modules.heinzel._crew_beside import lives_at, mood_of, tags_of, written
from heinzel.modules.heinzel._crew_words import SEEN, Stand, change_line, look_words, never_seen, worn_already
from heinzel.modules.heinzel._data_journal import of_a_connector
from heinzel.modules.heinzel._job_first import FIRST
from heinzel.modules.heinzel._job_journal import JobJournal, StandingJob
from heinzel.modules.heinzel._job_model import in_words, runs_words
from heinzel.modules.heinzel._job_records import CREW, STARTED, open_asks
from heinzel.modules.heinzel._job_runs_on import runs_on_in
from heinzel.modules.heinzel._job_setup import setup_lines, setup_of
from heinzel.modules.heinzel._job_times import next_time, when_in_words
from heinzel.modules.heinzel._message_told import heard_outside
from heinzel.modules.heinzel._new_self import restyle
from heinzel.modules.heinzel._older_in_memory import profile_of
from heinzel.modules.heinzel._other_heinzels import Living, Others
from heinzel.modules.heinzel._own_view import own_times
from heinzel.modules.heinzel._said_changes import paused_for_the_model
from heinzel.modules.heinzel._said_language import by_person
from heinzel.modules.heinzel._session_crud import is_retired
from heinzel.modules.heinzel._turn_activity import interactive_turn_id
from heinzel.modules.heinzel._turn_talk import moment_said
from heinzel.modules.heinzel._with_sound import rings

if TYPE_CHECKING:
    from heinzel.kernel import Kernel
    from heinzel.modules.heinzel._job_models import HeinzelJob, JobRun
    from heinzel.modules.heinzel._job_runs_on import RunsOn
    from heinzel.modules.heinzel._own_models import OwnTime
    from heinzel.modules.heinzel._session_crud import SessionCrud
    from heinzel.modules.heinzel._session_models import HeinzelAppearance
    from heinzel.spec._private_data import DataKind

HERE: Final = "this one"
"""What stands as the workspace of a Heinzel that lives in this hz (ADR 0219 brings others)."""
_A_LINE: Final = 200
"""How many letters of what one is there for, or of what it said last, a list holds."""
_REPORT: Final = 1_500
"""How many letters of a report it hears when it reads one Heinzel."""
_LATELY: Final = 6
"""How many of its latest runs that are."""
_ROOM: Final = 24_000
"""How many bytes a list of all takes; the ones after that are named."""
_LOOKED_AT: Final = 40
"""How many of the latest things done with others the person's list of changes goes through."""
_NOT_ASKED: Final = (
    "hz's records; nobody was asked. If your person said to ask or tell them, this is no answer of theirs: write to "
    "them with message_send now."
)
_HIDDEN: Final = (
    "{count} {entries}: what for is left out here. So it has something to do: say that, and don't say what."
)
_ITS_OWN: Final = "none but what is in wakes_itself"
_ITS_NAME: Final = "A Heinzel goes by its name, or is “it”, in German “es”: never he or she."
_DONE: Final = 80
"""How many things a look back at one Heinzel tells; the latest of them."""
_CHANGED: Final = frozenset({"profile.updated", "job.role", "job.saved"})

type Did = Literal["made", "changed", "retired"]


@dataclass(slots=True)
class Heard:
    """What is told of one Heinzel, and whose words are in it."""

    said: dict[str, Any]
    kinds: "set[DataKind]" = field(default_factory=set["DataKind"])
    """The kinds of the person's data that a report in it may repeat."""
    foreign: bool = False
    """Whether words are in it that a stranger may have written."""
    private: bool = False
    """Whether it repeats what was written after the person's data was read."""
    connector: bool = False
    """Whether that may be what a connector of the person's Claude account answered."""


def _first_line(text: str) -> str:
    line = next((line.strip() for line in text.splitlines() if line.strip()), "")
    return line if len(line) <= _A_LINE else f"{line[: _A_LINE - 1].rstrip()}…"


def _state(jobs: Iterable[StandingJob]) -> str:
    paused = [job.paused for job in jobs]
    return "has no work of its own" if not paused else "paused" if all(paused) else "on"


def _due(job: StandingJob) -> str | None:
    due = next_time(job.job.when, datetime.now(UTC)) if not job.paused else None
    return moment_said(due) if due is not None else None


def _report(run: "JobRun") -> tuple[str, bool]:
    """The words of the Heinzel in a report, and whether it was a sample; hz writes a line above that."""
    sample = run.run_id.startswith(FIRST)
    above, _, below = run.report.partition("\n\n")
    return (below if sample and below and above.endswith(":") else run.report), sample


class Crew:
    """All living Heinzels of one person, for the one that is spoken to."""

    def __init__(
        self, journal: JobJournal, session: str, *, hears_all: bool = True, kernel: "Kernel | None" = None
    ) -> None:
        """`session`: the one that is spoken to; `hears_all`: its chat may hear what repeats private data.

        `kernel`: where the pages with their tags are.
        """
        self._journal, self._crud, self._session, self._hears_all = journal, journal.crud, session, hears_all
        self.others, self._kernel = Others(journal, session, hears_all=hears_all), kernel

    def new_in(self, today: "HeinzelAppearance", look: "Mapping[str, JsonValue] | None") -> dict[str, JsonValue]:
        """What of a wished `look` can't be seen today: the usual hat is a red one, so “a red hat” is there already.

        Where a theme draws the usual parts in its own way, hz can't tell what the person sees, and all of it is new.
        """
        themed = self._kernel is None or any(let.theme.heinzel is not None for _, let in self._kernel.lets(ThemeLet))
        seen = {} if themed else {part: colour for part, colour in SEEN.items() if getattr(today, part) is None}
        wished = look or {}
        base = self._with_its_base(today, wished)
        aged = base.model_copy(update={"hat_kind": today.hat_kind})  # a kind of hat is new beside the one of today
        return {
            part: value
            for part, value in wished.items()
            if seen.get(part, "") != value and not never_seen(base, part) and not worn_already(aged, part, value)
        }

    @staticmethod
    def _with_its_base(today: "HeinzelAppearance", wished: "Mapping[str, JsonValue]") -> "HeinzelAppearance":
        """`today`'s look with the wished age and kind of hat, on which it depends how other parts look."""
        return today.model_copy(update={part: wished[part] for part in ("age", "hat_kind") if part in wished})

    def left_out(self, today: "HeinzelAppearance", look: "Mapping[str, JsonValue] | None") -> str:
        """What of a wished `look` nobody could see on this one, and why, for the model; empty if there is nothing."""
        wished = look or {}
        base = self._with_its_base(today, wished)
        why = dict.fromkeys(filter(None, (never_seen(base, part) for part in wished)))
        return f"{' '.join(why)} Say so" if why else ""

    def dressed(self, today: "HeinzelAppearance", look: "Mapping[str, JsonValue] | None") -> "HeinzelAppearance":
        """`today`'s look with what is new in the wished one."""
        return type(today).model_validate(today.model_dump() | self.new_in(today, look))

    @cached_property
    def _tags(self) -> dict[str, list[str]]:
        return tags_of(self._kernel)

    def tagged(self, session: str, tags: list[str]) -> None:
        """Tell what a Heinzel goes by now."""
        self._tags[session] = tags

    # Who is there -----------------------------------------------------------------------------------------------------

    def everybody(self, about: str = "", elsewhere: Sequence[dict[str, Any]] = ()) -> str:
        """Each of them in a few lines, the one that is spoken to first; `about`: only those it fits, by any word.

        `elsewhere`: those of the other workspaces it fits, as `Between.told` says them.
        """
        itself = self.others.one(self._session)
        living = [*([itself] if itself is not None else []), *self.others.living()]
        found = [one for one in living if self._fits(one, about)] if about.strip() else living
        if about.strip() and not found and not elsewhere:
            there = ", ".join(self.others.heard_name(one) for one in living)
            return f"Nobody's name, work or jobs hold a word of “{about.strip()}”. There are: {there}."
        living = found
        told, names, room = list[dict[str, Any]](), list[str](), _ROOM
        for one in living:
            if room >= 0:
                entry = self._in_short(one)
                room -= len(json.dumps(entry, ensure_ascii=False).encode())
                if room >= 0:
                    told.append(entry)
                    continue
            names.append(self.others.heard_name(one))  # once it is full it stays so: nothing more is looked up
        for entry in elsewhere:
            room -= len(json.dumps(entry, ensure_ascii=False).encode())
            if room >= 0:
                told.append(entry)
            else:
                names.append(f"{entry['name']} on {entry['workspace']}")
        more = {"and_these": names} if names else {}
        said = {"now": moment_said(datetime.now(UTC)), "from": _NOT_ASKED, "heinzels": told, **more}
        return json.dumps(said, ensure_ascii=False)

    def _fits(self, one: Living, about: str) -> bool:
        """Whether one of the words stands in its name, in what it is there for or in its jobs."""
        text = " ".join(
            [self.others.heard_name(one), self._there_for(one), *self._tags.get(one.session, [])]
            + [f"{job.job.title} {job.job.task}" for job in self._told(one)]
        ).casefold()
        return any(word in text for word in re.findall(r"\w{3,}", about.casefold()) or [about.strip().casefold()])

    def _head(self, one: Living) -> dict[str, Any]:
        you = one.session == self._session
        said: dict[str, Any] = {"name": self.others.heard_name(one), **({"you": True} if you else {})}
        said["workspace"] = HERE
        beside = {"mood": mood_of(self._crud, one.session), "tags": self._tags.get(one.session)}
        return said | {name: value for name, value in beside.items() if value}

    def _hidden(self, one: Living) -> frozenset[tuple[str, str]]:
        """What of it this chat may not hear: of another one always what was written after a read."""
        if one.session == self._session and self._hears_all:
            return frozenset()
        return self.others.hidden(one)

    def _there_for(self, one: Living) -> str:
        role = self._journal.role(one.session, one.events)
        return LEFT_OUT if role and ("", "role") in self._hidden(one) else role

    def _in_short(self, one: Living) -> dict[str, Any]:
        jobs = [
            {
                "title": job.job.title,
                "runs": when_in_words(job.job.when),
                **({"next": due} if (due := _due(job)) else {}),
                **({"state": paused_for_the_model(job.until)} if job.paused else {}),
            }
            for job in self._told(one)
        ]
        wakes = self._wakes(one)
        said = self._head(one) | {
            "there_for": _first_line(self._there_for(one)) or "nothing yet",
            "looks": look_words(one.profile.appearance),
            "state": _state(one.jobs) if one.jobs or not wakes else "on",
            "jobs": jobs or (_ITS_OWN if wakes else []),
            **({"wakes_itself": wakes} if wakes else {}),
        }
        if (asks := open_asks(one.events)) > 0:
            said["cards_that_wait_for_your_person"] = asks
        if (run := next((r for r in self._runs(one, 3) if r.outcome != "running"), None)) is not None:
            text, sample = _report(run)
            words = _first_line(text) if self._its_own_words(one, run) else "it read something: heinzel_read has it"
            last = self._ran(one, run) | ({"said": words} if text else {})
            said["last"] = last | ({"sample": True} if sample else {})
        return said

    def _wakes(self, one: Living) -> list[str]:
        """When it wakes itself, a line for each entry it has set; what hz set for every Heinzel tells none apart."""
        entries = list["OwnTime"]()
        with contextlib.suppress(HeinzelError, OSError, ValidationError):
            entries = own_times(self._crud, one.session, standing=False, kernel=self._kernel).entries
        all_of_it = one.session == self._session and self._hears_all
        told = [_woken(entry) for entry in entries if all_of_it or not entry.after_reading]
        hidden = len(entries) - len(told)
        return [
            *told,
            *([_HIDDEN.format(count=hidden, entries="entry" if hidden == 1 else "entries")] if hidden else []),
        ]

    def _told(self, one: Living) -> list[StandingJob]:
        if one.session == self._session and self._hears_all:
            return one.jobs
        return self.others.told(one)

    # One of them ------------------------------------------------------------------------------------------------------

    def whole(self, one: Living) -> Heard:
        """Everything about one, word for word; only a chat that may hear no private data goes without some of it."""
        role = self._journal.role(one.session, one.events)
        marked = self.others.hidden(one)
        told = one.jobs if self._hears_all else self._told(one)
        on = runs_on_in(self._kernel, self._crud, one.session)
        jobs = [
            {
                **job.job.model_dump(mode="json", include={"title", "task", "tell", "today"}),
                **({"thinking": level} if (level := getattr(job.job, "thinking", None)) else {}),
                **({"with_sound": True} if rings(job.job) else {}),
                **({"skill": skill} if (skill := getattr(job.job, "skill", None)) else {}),
                **_runs_on(on, job.job),
                **({"fixed_for_each_run": fixed} if (fixed := setup_lines(setup_of(job.job))) else {}),
                "runs": when_in_words(job.job.when),
                "state": paused_for_the_model(job.until) if job.paused else "on",
                **({"next": due} if (due := _due(job)) else {}),
            }
            for job in told
        ]
        wakes = self._wakes(one)
        may = self._journal.access(one.session).model_dump(mode="json")["may"]
        heard = Heard(
            self._head(one)
            | {
                "there_for": (role if self._hears_all else self._there_for(one)) or "nothing yet",
                "looks": look_words(one.profile.appearance),
                "state": _state(one.jobs) if one.jobs or not wakes else "on",
                "jobs": jobs or (_ITS_OWN if wakes else "none"),
                **({"wakes_itself": wakes} if wakes else {}),
                "may_use": may or "nothing of your person's data",
            },
            foreign=self._hears_all and bool(marked) and one.session != self._session,
        )
        if (asks := open_asks(one.events)) > 0:
            heard.said["cards_that_wait_for_your_person"] = asks
        heard.said["lately"] = [self._lately(one, run, heard) for run in self._runs(one, _LATELY)] or "nothing"
        return self._connected(one, heard)

    def _lately(self, one: Living, run: "JobRun", heard: Heard) -> dict[str, Any]:
        text, sample = _report(run)
        entry = self._ran(one, run) | ({"sample": True} if sample else {})
        if run.reason:
            entry["why"] = run.reason
        if not text:
            return entry
        if self._its_own_words(one, run):
            return entry | {"said": text[:_REPORT]}
        if not self._hears_all:
            return entry | {"said": LEFT_OUT}
        heard.kinds |= set(run.read)
        heard.foreign = True
        return entry | {"said_after_reading": text[:_REPORT]}

    def did(self, one: Living, since: datetime, until: datetime) -> Heard:
        """What one did in a time, from hz's records and in the order of time.

        Its runs, what changed about it, what it did with others, and what it wrote to them and into the notes.
        `since` is in it and `until` is not.
        """
        heard = Heard(self._head(one) | {"say": _ITS_NAME, "since": moment_said(since), "until": moment_said(until)})
        rows = [
            (run.started_at, self._lately(one, run, heard)) for run in self._runs(one, _DONE, since=since, until=until)
        ]
        answers = {interactive_turn_id(str(event.data["message_id"])) for event in one.events if by_person(event)}
        rows += [
            (change.at, self._change_in_words(change, heard, asked=change.turn_id in answers))
            for change in Changes(self._crud, one.session).seen(limit=_DONE).changes
            if since <= change.at < until
        ]
        rows += [
            (event.ts, {"at": moment_said(event.ts), "with_another": f"{event.data.get('did')} {self._other(event)}"})
            for event in one.events
            if event.kind == CREW and since <= event.ts < until
        ]
        beside = written(self._kernel, ("", one.session), self._session, since, until, hears_all=self._hears_all)
        rows += [(each.at, {"at": moment_said(each.at)} | each.row) for each in beside]
        heard.private = any(each.private for each in beside)
        heard.foreign = heard.foreign or any(each.strangers for each in beside)
        rows.sort(key=lambda each: each[0])
        if len(rows) > _DONE:
            heard.said["older_left_out"] = len(rows) - _DONE
        heard.said["did"] = [row for _, row in rows[-_DONE:]] or "nothing that hz has written down"
        return self._connected(one, heard)

    @staticmethod
    def _connected(one: Living, heard: Heard) -> Heard:
        """The same, with whether what it wrote after a read may be what a connector of the account answered."""
        heard.connector = (heard.foreign or heard.private) and of_a_connector(one.events)
        return heard

    def did_elsewhere(self, name: str, workspace: str, since: datetime, until: datetime) -> Heard:
        """What one of another workspace wrote to those here; the rest is written down only where it lives."""
        said = {"name": name, "workspace": workspace, "since": moment_said(since), "until": moment_said(until)}
        who = lives_at(self._kernel, name, workspace) if self._kernel is not None else ""
        rows = (
            written(self._kernel, (workspace, who), self._session, since, until, hears_all=self._hears_all)
            if who
            else []
        )
        rows.sort(key=lambda each: each.at)
        return Heard(
            said
            | {
                "did": [{"at": moment_said(each.at)} | each.row for each in rows] or "wrote nothing that is known here",
                "not_known_here": "its runs, its notes and what changed about it: they are written down where it "
                "lives, so say that this is not all, or ask it with message_send",
            },
            foreign=any(each.strangers for each in rows),
            private=any(each.private for each in rows),
            connector=any(each.connector for each in rows),
        )

    def _change_in_words(self, change: "HeinzelChange", heard: Heard, *, asked: bool = False) -> dict[str, Any]:
        """A change of one, and who made it; words written after a read mark the turn, or are left out.

        `asked`: it was made in an answer to what the person wrote there, so it was hardly the Heinzel's own idea.
        """
        its_own = "in an answer to your person" if asked else "itself"
        by = its_own if change.by == "heinzel" else "your person"
        by = f"your person, said to {change.through}" if change.through else by
        if change.after_reading:
            heard.foreign = heard.foreign or self._hears_all
        line = change_line(change) if self._hears_all or not change.after_reading else LEFT_OUT
        return {"at": moment_said(change.at), "changed": line, "by": by} | ({"undone": True} if change.undone else {})

    def _other(self, event: "SessionEvent") -> str:
        other = self.others.one(str(event.data.get("other")))
        return self.others.heard_name(other) if other is not None else "one that is retired now"

    def _runs(
        self, one: Living, limit: int, *, since: datetime | None = None, until: datetime | None = None
    ) -> "list[JobRun]":
        events = one.events
        if since is not None and until is not None:
            events = [each for each in events if each.kind != STARTED or since <= each.ts < until]
        if not events:
            return []
        try:
            return self._journal.runs(one.session, None, limit, events=events)
        except (HeinzelError, OSError, ValidationError):
            return []

    def _ran(self, one: Living, run: "JobRun") -> dict[str, Any]:
        titles = {job.job.job_id: job.job.title for job in self._told(one)}
        gone = "it woke itself" if run.job_id.startswith("own-") else "one it has no more"
        return {
            "at": moment_said(run.meant_for or run.started_at),
            "job": titles.get(run.job_id, gone),
            "outcome": run.outcome,
            **({"ran_on": runs_words(on)} if (on := getattr(run, "ran_on", None)) is not None else {}),
        }

    @staticmethod
    def _its_own_words(one: Living, run: "JobRun") -> bool:
        """Whether a report can hold no words of a stranger: the run could read nothing, and nobody who had, wrote it.

        What a run may use is written down as it begins, and what it heard beside that, such as a page or a folder, in
        the records of its turn: `read` holds neither.
        """
        began = next((each for each in one.events if each.kind == STARTED and each.key == run.run_id), None)
        after = any(each.data.get("after_reading") is True for each in one.events if each.kind in _CHANGED)
        clean = began is not None and began.data.get("access") is None and not run.read and not after
        return clean and not heard_outside(one.events, interactive_turn_id(run.run_id))

    # What counts at once ----------------------------------------------------------------------------------------------

    def stand(self, session: str) -> Stand:
        """How one stands now, for what is different about it after a change."""
        events = self._crud.repository.control_read(session).events
        return Stand(
            profile_of(self._crud, session, events),
            self._journal.role(session, events),
            {job.job.job_id: job for job in self._journal.jobs(session, events)},
            is_retired(events),
        )

    def refuse_taken(self, name: str, *, but: str = "") -> None:
        """Let no two living ones have one name: a wish, and a message, names whom it is for.

        Raises:
            HeinzelError: If somebody has it; the text is for the model.
        """
        living = [*self.others.living(), *([itself] if (itself := self.others.one(self._session)) else [])]
        if any(one.session != but and _alike(one.name, name) for one in living):
            msg = (
                f"“{name}” is somebody's name here already. If your person means that one, change it with "
                "heinzel_change; else choose another ordinary first name and call this again"
            )
            raise HeinzelError(msg)

    def restyle(self, session: str, name: str | None, look: "HeinzelAppearance | None", author: Author) -> None:
        """Give one another name or look; the rest of its profile stays.

        Raises:
            HeinzelError: If it is retired.
        """
        restyle(self._journal, session, name, look, author)

    def note(self, turn: str | None, session: str, did: Did) -> None:
        """Write down in this chat what its answer did with another one: Undo stands below that answer."""
        if turn is None:
            return
        with self._crud.repository.control_writer(self._session) as writer:
            writer.append(CREW, key=f"{turn}-{did}-{session}", turn=turn, data={"other": session, "did": did})


def _alike(one: str, other: str) -> bool:
    return " ".join(one.split()).casefold() == " ".join(other.split()).casefold()


def done_elsewhere(crud: "SessionCrud", session: str) -> list[ChangedElsewhere]:
    """What the latest answers in this chat did with other Heinzels, the newest first, each as it stands today."""
    events = [each for each in crud.repository.control_read(session).events if each.kind == CREW and each.turn]
    found = dict[tuple[str, str], ChangedElsewhere]()
    for event in reversed(events[-_LOOKED_AT:]):
        turn, other, did = event.turn or "", str(event.data.get("other")), str(event.data.get("did"))
        known = found.get((turn, other))
        # Made and dressed in one answer is made; changed and then retired is retired.
        if known is not None and not (did == "made" and known.did == "changed"):
            continue
        with contextlib.suppress(HeinzelError, OSError, ValidationError):
            theirs = crud.repository.control_read(other).events
            profile = profile_of(crud, other, theirs)
            found[turn, other] = ChangedElsewhere.model_validate(
                {
                    "turn_id": turn,
                    "session_id": other,
                    "name": profile.name,
                    "look": profile.appearance,
                    "did": did,
                    "retired": is_retired(theirs),
                    "changes": Changes(crud, other).said_in(turn) if did == "changed" else [],
                }
            )
    return list(found.values())


def taken_back_elsewhere(
    crud: "SessionCrud", session: str, events: Iterable[SessionEvent], *, hears_all: bool = True
) -> list[str]:
    """What this chat did with others and its person took back since, one line each, the newest first.

    Its history still holds the wishes behind that: without these lines the Heinzel did one again, unasked.
    """
    did = dict[str, list[str]]()
    for event in reversed([each for each in events if each.kind == CREW][-_LOOKED_AT:]):
        did.setdefault(str(event.data.get("other")), []).append(str(event.data.get("did")))
    lines = list[str]()
    for other, all_of_it in did.items():
        with contextlib.suppress(HeinzelError, OSError, ValidationError):
            theirs = crud.repository.control_read(other).events
            hidden = frozenset[tuple[str, str]]() if hears_all else withheld(crud, other, theirs)
            name = "Another Heinzel" if ("", "name") in hidden else profile_of(crud, other, theirs).name
            gone, last = is_retired(theirs), next((each for each in all_of_it if each != "changed"), "")
            if gone and last == "made":
                lines.append(f"{name}, who was new here, was retired again")
            elif not gone and last == "retired":
                lines.append(f"{name}, who was retired here, was brought back")
            elif not gone:
                changes = Changes(crud, other).taken_back(hidden=hidden, said_to=session)
                lines += [f"{name}: {line}" for line in changes]
    return lines


def _woken(entry: "OwnTime") -> str:
    return f"{entry.line} (it wakes on {entry.runs_on.words})" if entry.runs_on is not None else entry.line


def _runs_on(on: "RunsOn | None", job: "HeinzelJob") -> dict[str, str]:
    """The model, its version and the effort of a job, and why it is on something else than was chosen."""
    if on is None:
        chosen = getattr(job, "runs_on", None)
        return {"runs_on": in_words(chosen)} if chosen is not None else {}
    said = on.of(job)
    return {"runs_on": said.words, **({"why_not_what_was_chosen": said.instead} if said.instead else {})}
