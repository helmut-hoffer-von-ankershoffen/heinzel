"""Keeps the pages of Heinzels up to date at their times, and tells their person what a rule is for (ADR 0238).

The background service does it, without any AI: it makes the agreed call again, keeps what came and compares one number.
A time is taken once, under the lock of the Heinzel's journal, so two processes never call twice; after a sleep there is
one look and not one for each hour. A failed look leaves the old value with its time. After the second one in a row the
person hears once that hz can't look; that is never a zero.

What a notice or an alert says is put together here, of the name of the value, the number and the hour.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._alert_models",
    "heinzel.modules.heinzel._alerts",
    "heinzel.modules.heinzel._artifact_journal",
    "heinzel.modules.heinzel._artifact_memory",
    "heinzel.modules.heinzel._artifact_reading",
    "heinzel.modules.heinzel._artifact_rules",
    "heinzel.modules.heinzel._artifact_sentence",
    "heinzel.modules.heinzel._artifact_sources",
    "heinzel.modules.heinzel._artifact_word",
    "heinzel.modules.heinzel._change_models",
    "heinzel.modules.heinzel._native_memory",
    "heinzel.modules.heinzel._native_repeat",
    "heinzel.modules.heinzel._notice_identity",
    "heinzel.modules.heinzel._session_crud",
    "heinzel.modules.heinzel._two_places",
    "heinzel.modules.heinzel._typed_words",
    "heinzel.modules.heinzel._with_sound",
]

import contextlib
import logging
from collections import defaultdict
from collections.abc import Mapping
from datetime import UTC, datetime, timedelta
from functools import partial
from typing import TYPE_CHECKING, Final, cast

from pydantic import ValidationError

from heinzel import CatchUp, CurrentUser, HeinzelError, JobInactive, JobLet, NoticeKind, Notifications
from heinzel.modules.heinzel._alert_models import MAX_TITLE, AlertRight
from heinzel.modules.heinzel._alerts import ALERT_ALLOWED, ALERT_ENDED, Alerts, right_id
from heinzel.modules.heinzel._artifact_journal import ARTIFACT_SAVED, ArtifactJournal, Kept, standing_records
from heinzel.modules.heinzel._artifact_memory import Memory, Remembered, failed, forget, recall, remember
from heinzel.modules.heinzel._artifact_models import Artifact, Page, PageValue, Read, Rule
from heinzel.modules.heinzel._artifact_reading import NotReadError, Reading, digest
from heinzel.modules.heinzel._artifact_rules import Last, fits, last_full, shows_another, span_of, strongest
from heinzel.modules.heinzel._artifact_sentence import GERMAN, blind, happened, private, stopped, wanted, when
from heinzel.modules.heinzel._artifact_sources import held_of
from heinzel.modules.heinzel._artifact_word import counted_by
from heinzel.modules.heinzel._change_models import THE_PERSON, Author
from heinzel.modules.heinzel._native_memory import forget_cards
from heinzel.modules.heinzel._native_repeat import as_it_goes_on
from heinzel.modules.heinzel._notice_identity import notice_helper
from heinzel.modules.heinzel._session_crud import SessionCrud
from heinzel.modules.heinzel._two_places import outside_a_question
from heinzel.modules.heinzel._typed_words import typed_here
from heinzel.modules.heinzel._with_sound import WITH, WITHOUT
from heinzel.services.core import _jobs_changed
from heinzel.services.core._logging import log_event

if TYPE_CHECKING:
    from collections.abc import Iterable
    from pathlib import Path

    from pydantic import JsonValue

    from heinzel.kernel import Kernel
    from heinzel.modules.heinzel._artifact_reading import Got

logger = logging.getLogger(__name__)

_EARLY: Final = timedelta(seconds=1)
_LONGEST: Final = timedelta(minutes=3)
_HOUR: Final = 3600
_DAY: Final = 86_400
_AFTER: Final = "2,12,22,32,42"
"""The minutes at which hz looks: once the hour before is over, and again while its number is still missing."""
_LAST: Final = 42
_A_LITTLE: Final = timedelta(minutes=1)
_STALE: Final = timedelta(days=7)
MAX_REPEATED: Final = 12
"""How many values of one Heinzel hz keeps up to date at most."""
_TWICE: Final = 2
_ONE: Final[Mapping[str, str]] = {"hour": "an hour", "day": "a day", "week": "a week", "month": "a month"}
_PER: Final[Mapping[str | None, str]] = {None: "", **{per: f" in {one}" for per, one in _ONE.items()}}


def rule_key(artifact: Artifact, rule: Rule) -> str:
    """The thing an alert is for, made by hz of the page, the value and the limit."""
    return f"artifact:{artifact.artifact_id}:{rule.value}:{rule.way}:{rule.limit:g}"


def _name(artifact: Artifact, rule: Rule) -> str:
    return f"{rule.do}:{rule_key(artifact, rule)}"


def in_words(rule: Rule) -> str:
    """A rule in a few words: “PRs per hour below 2”."""
    what = rule.many or rule.one or named(rule.value)
    per = "" if rule.per is None or rule.per in what.split() else _PER[rule.per]
    return f"{what} {'at' if rule.way == 'equals' else rule.way} {rule.limit:g}{per}"


def named(value: str) -> str:
    """The name of a value for a person."""
    return " ".join(value.replace("_", " ").split())


def interval_of(page: Page) -> int | None:
    """How often the page is looked at: as its most frequent value that may be repeated; None for never."""
    every = [each.read.every for each in page.data if each.read is not None and each.read.every and not each.read.asks]
    own = {each.name for each in page.data if each.own is not None}
    if any(rule.value in own and not rule.asks for rule in page.rules):
        every.append(_HOUR)
    return min(every, default=None)


class Refresher:
    """Looks for one owner's Heinzels."""

    def __init__(self, kernel: "Kernel", crud: SessionCrud) -> None:
        """Keep the workspace and the store."""
        self._kernel, self._crud, self._journal = kernel, crud, ArtifactJournal(crud)

    @property
    def _state(self) -> "Path":
        return self._kernel.settings.state_dir

    def _only_the_service(self, slot: datetime) -> None:
        current = self._kernel.resolve(CurrentUser)
        context = current.context()
        if context.authentication != "daemon" or context.principal != current.owner():
            msg = "Only the background service keeps pages up to date"
            raise HeinzelError(msg)
        if slot.tzinfo is None or slot > datetime.now(UTC) + _EARLY:
            msg = "This time has not come"
            raise HeinzelError(msg)

    def _page(self, session: str, artifact_id: str) -> tuple[Kept, Page] | None:
        for each in self._journal.kept(session):
            if each.artifact.artifact_id == artifact_id and isinstance(each.artifact.shows, Page):
                goes = as_it_goes_on(self._state, session, each.artifact)
                return each, cast("Page", goes.shows)
        return None

    def due(self, session: str, artifact_id: str, slot: datetime) -> "JsonValue | JobInactive":
        """Look at everything one page keeps up to date, and say what its rules are for.

        Raises:
            HeinzelError: If somebody else than the background service asks.
        """
        self._only_the_service(slot)
        # After a sleep the time that was missed and the one that is now come together: one look is for both.
        slot = max(slot, datetime.now(UTC))
        with self._crud.repository.control_writer(session):
            if (found := self._page(session, artifact_id)) is None or interval_of(found[1]) is None:
                return JobInactive(reason="nothing of this page is kept up to date any more")
            memory = recall(self._state, artifact_id)
            if memory.slot is not None and memory.slot >= slot:
                return JobInactive(reason="this time was taken already")
            kept, page = found
            if not (wanted := [each for each in page.data if _is_due(each, page, memory, slot)]):
                return JobInactive(reason="everything of this hour is there")
            remember(self._state, artifact_id, memory.model_copy(update={"slot": slot}))
        looks = {
            each.name: self._look(session, kept, each, memory.values.get(each.name), again=True) for each in wanted
        }
        if slot.astimezone().minute >= _LAST:  # this hour is not told any more
            for name in _missing(page, looks):
                why = "The number of the last hour never came"
                looks[name] = failed(memory.values.get(name), looks[name].digest, why, datetime.now(UTC))
        with self._crud.repository.control_writer(session):
            # It took a while: what the person changed meanwhile counts, and nothing is kept of a page that went.
            if (found := self._page(session, artifact_id)) is None:
                return JobInactive(reason="the page was taken away meanwhile")
            kept, page = found
            same = {each.name: digest(each.read) if each.read is not None else each.name for each in page.data}
            looks = {name: each for name, each in looks.items() if each.digest in {"", same.get(name)}}
            said = self._write(artifact_id, page, looks).spoken
        if wrong := self._of_another_time(session, kept, page, looks):
            page = self._end_those(session, kept, wrong, looks)
        told = self._tell(session, kept, page, looks, said)
        failures = sum(each.state == "failed" for each in looks.values())
        log_event(logger, "heinzel.page.looked", values=len(looks), failed=failures, told=told)
        return {"values": len(looks), "failed": failures, "told": told}

    def keep(self, session: str, artifact_id: str, page: Page, got: "Mapping[str, Got]") -> None:
        """Keep what was read while the page was made."""
        reads = {each.name: each.read for each in page.data}
        looks = {
            name: Remembered(
                rows=each.rows,
                as_of=each.as_of,
                digest=digest(read),
                whole=each.whole,
                looked=datetime.now(UTC),
                private=each.private,
                foreign=each.foreign,
            )
            for name, each in got.items()
            if (read := reads.get(name)) is not None
        }
        with self._crud.repository.control_writer(session):
            self._write(artifact_id, page, looks)

    def sure(self, session: str, artifact: Artifact, told: "Iterable[Rule]") -> None:
        """Note the rules their person has just asked for and whose rows show no time yet: this hz made them."""
        rules, told = artifact.shows.rules if isinstance(artifact.shows, Page) else [], list(told)
        new = [_name(artifact, rule) for rule in rules if rule.per is None and any(map(rule.is_like, told))]
        if new:
            with self._crud.repository.control_writer(session):
                memory = recall(self._state, artifact.artifact_id)
                timed = [*dict.fromkeys([*memory.timed, *new])]
                remember(self._state, artifact.artifact_id, memory.model_copy(update={"timed": timed}))

    def _look(
        self, session: str, kept: Kept, value: PageValue, before: Remembered | None, *, again: bool = False
    ) -> Remembered:
        now = datetime.now(UTC)
        if (read := value.read) is None:
            held = held_of(self._kernel, self._crud, session, kept, value)
            ok = held.state == "ok"
            return (
                Remembered(**held.model_dump(), looked=now) if ok else failed(before, value.name, held.failed_why, now)
            )
        try:
            got = Reading(self._kernel, self._crud, session).now(read, again=again)
        except NotReadError as exc:
            return failed(before, digest(read), str(exc), now)
        return Remembered(
            rows=got.rows,
            as_of=got.as_of,
            digest=digest(read),
            whole=got.whole,
            private=got.private,
            foreign=got.foreign,
            looked=now,
            # Not there yet is no success: only a number ends a row of failures.
            failures=0 if got.whole or before is None else before.failures,
            failed_since=None if got.whole or before is None else before.failed_since,
        )

    def _write(self, artifact_id: str, page: Page, looks: dict[str, Remembered]) -> Memory:
        """Keep the new values beside those of the page that were not looked at; the lock is held."""
        memory, names = recall(self._state, artifact_id), {each.name for each in page.data}
        values = {name: each for name, each in (memory.values | looks).items() if name in names}
        memory = memory.model_copy(update={"values": values})
        remember(self._state, artifact_id, memory)
        return memory

    def _keep(self, session: str, artifact_id: str, page: Page, looks: dict[str, Remembered]) -> dict[str, str]:
        with self._crud.repository.control_writer(session):
            return self._write(artifact_id, page, looks).spoken

    # What a rule says -------------------------------------------------------------------------------------------------

    def _tell(self, session: str, kept: Kept, page: Page, looks: dict[str, Remembered], said: dict[str, str]) -> int:
        """Say what holds, once for each hour and number; how often something was said."""
        artifact, now, spoken = kept.artifact, datetime.now(UTC), dict(said)
        reads = {each.name: each.read for each in page.data}
        numbers = defaultdict[tuple[str, str], list[Rule]](list)
        for rule in page.rules:
            read = reads.get(rule.value)
            if not rule.asks and rule.value in looks:  # one number under two names is still one number
                numbers[digest(read) if read is not None else rule.value, rule.column].append(rule)
        told = 0
        for (_, column), rules in numbers.items():
            name, look = rules[0].value, looks[rules[0].value]
            of = f"{name}:{column}"
            if look.state == "failed":
                if look.failures == _TWICE:
                    told += self._blind(session, artifact, name, look)
                continue
            if not look.whole or (rules[0].per is not None and not fits(rules[0].per, look.rows)):
                continue
            last = last_full(look.rows, column, look.as_of or now, rules[0].per)
            if last is None or _is_old(reads.get(name), look, now):
                continue
            hour = (last.start or now.replace(minute=0, second=0, microsecond=0)).astimezone(UTC).isoformat()
            if (told_by := strongest(rules, last.number)) is None or spoken.get(of) == hour:
                continue
            spoken[of] = hour
            with self._crud.repository.control_writer(session):  # said before it is sent: never twice
                memory, still = recall(self._state, artifact.artifact_id), self._page(session, artifact.artifact_id)
                if memory.spoken.get(of) == hour or still is None or told_by not in still[1].rules:
                    continue
                remember(self._state, artifact.artifact_id, memory.model_copy(update={"spoken": spoken}))
            told += self._say(session, artifact, told_by, last, hour, look)
        return told

    def _say(  # noqa: PLR0913, PLR0917 - of which page, what holds, and of which number
        self, session: str, artifact: Artifact, rule: Rule, last: Last, hour: str, look: Remembered
    ) -> bool:
        """Tell it in words of hz alone. A private number stays in hz: a notice also stands on a locked phone."""
        key = rule_key(artifact, rule)
        said = private(rule, last) if look.private else happened(rule, last)
        also = "" if look.private else wanted(rule, last)
        if rule.do == "notice":
            if look.private or len(said) > MAX_TITLE:
                return self._notice(session, artifact, " ".join(filter(None, [said, also])), f"{key}:{hour}")
            body = " ".join(filter(None, [also, f"“{artifact.title}”"]))
            return self._notice(session, artifact, body, f"{key}:{hour}", title=said)
        if len(said) > MAX_TITLE:  # the time goes below it
            time = when(last, german=rule.language == GERMAN)
            said, also = (
                happened(rule, last, timed=False),
                " ".join(filter(None, [f"{time[:1].upper()}{time[1:]}.", also])),
            )
        came = Alerts(self._kernel, self._crud).alert(
            session,
            title=said,
            line=also or artifact.title,
            opens=f"artifact:{artifact.artifact_id}",
            key=key,
            at=last.end,
            outside=not look.private,
        )
        log_event(logger, "heinzel.page.alert", outcome=came)
        return came in {"up", "waits", "notice"}

    def _of_another_time(self, session: str, kept: Kept, page: Page, looks: "Mapping[str, Remembered]") -> list[Rule]:
        """The rules on rows of another time than their own; of one that an older hz made: than its person typed."""
        found, right = list[Rule](), list[str]()
        timed = recall(self._state, kept.artifact.artifact_id).timed
        for rule in page.rules:
            look, name = looks.get(rule.value), _name(kept.artifact, rule)
            if rule.asks or look is None or look.state != "ok" or (rule.per is None and name in timed):
                continue
            if rule.per is None and span_of(look.rows) is None:
                continue
            said = rule.per or counted_by(self._words_for(session, kept.artifact, rule), rule.limit)
            if said is not None and (
                said == "unclear" or (shows_another(said, look.rows) if rule.per else not fits(said, look.rows))
            ):
                found.append(rule)
            elif rule.per is None:
                right.append(name)
        if right:
            with self._crud.repository.control_writer(session):
                memory = recall(self._state, kept.artifact.artifact_id)
                remember(self._state, kept.artifact.artifact_id, memory.model_copy(update={"timed": [*timed, *right]}))
        return found

    def _words_for(self, session: str, artifact: Artifact, rule: Rule) -> str:
        """What the person had typed last when this rule was made; empty when hz no longer has it."""
        for event in self._crud.repository.control_read(session).events:
            if event.kind != ARTIFACT_SAVED or event.data.get("artifact_id") != artifact.artifact_id:
                continue
            with contextlib.suppress(HeinzelError, OSError, ValidationError):
                then = Artifact.model_validate(self._crud.read_body(session, event)).shows
                if isinstance(then, Page) and any(
                    (rule_key(artifact, each), each.do) == (rule_key(artifact, rule), rule.do) for each in then.rules
                ):
                    return next(iter(typed_here(self._crud, session, before=event.seq, anywhere=True)), "")
        return ""

    def _end_those(self, session: str, kept: Kept, wrong: list[Rule], looks: dict[str, Remembered]) -> Page:
        """End these rules, which look at another time than their person said, and say so; a press brings one back."""
        spans = {rule.value: span_of(looks[rule.value].rows) for rule in wrong}

        def waits(now: Artifact) -> Artifact:
            if not isinstance(page := now.shows, Page):
                return now
            rules = [
                each.model_copy(update={"asks": True, "per": spans[each.value]}) if each in wrong else each
                for each in page.rules
            ]
            return now.model_copy(update={"shows": page.model_copy(update={"rules": rules})})

        after = self._journal.change(session, kept.artifact.artifact_id, waits, Author("heinzel"))
        keep_page(self._kernel, self._crud, session, after, author=Author("heinzel"))
        for rule in wrong:
            body = stopped(rule, spans[rule.value], private=looks[rule.value].private)
            self._notice(session, after, body, f"{rule_key(after, rule)}:another-time:{kept.event.seq}")
        return after.shows if isinstance(after.shows, Page) else Page()

    def _blind(self, session: str, artifact: Artifact, name: str, look: Remembered) -> bool:
        failed = look.failed_since or datetime.now(UTC)
        rules = artifact.shows.rules if isinstance(artifact.shows, Page) else []
        rule = next((rule for rule in rules if rule.value == name and not rule.asks), None)
        body = blind(rule, outside_a_question(self._kernel, failed), private=look.private)
        # Never the time as it is told: the person's clock may change, and the same failure is said once.
        key = f"{artifact.artifact_id}:{name}:blind:{failed.astimezone().isoformat()}"
        return self._notice(session, artifact, body, key)

    def _notice(self, session: str, artifact: Artifact, body: str, key: str, title: str = "") -> bool:
        if not self._kernel.provides(Notifications):
            return False
        try:
            return self._kernel.resolve(Notifications).emit_once(
                NoticeKind.HEINZEL,
                title or artifact.title,
                body[:300],
                route=f"/heinzel?chat={session}",
                command="hz heinzel artifacts",
                key=f"heinzel-page:{key}",
                helper=notice_helper(self._crud, session, "a page it keeps up to date"),
            )
        except (HeinzelError, OSError) as exc:
            log_event(logger, "heinzel.page.notice", level=logging.ERROR, error=type(exc).__name__)
            return False


def keep_page(  # noqa: PLR0913, PLR0917 - whose page, what was read for it, and where the person said it
    kernel: "Kernel",
    crud: SessionCrud,
    session: str,
    artifact: Artifact,
    looks: "Mapping[str, Got] | None" = None,
    told: "Iterable[Rule]" = (),
    author: Author | None = None,
    *,
    with_sound: bool | None = None,
    elsewhere: bool = False,
) -> list[str]:
    """After a page was made, changed or taken away: keep its first values, wake the service, and set who may alert.

    A right to alert is made only for a rule in `told`, those the person asked for or said yes to just now, and ends
    with the rule. `with_sound`: whether they want a sound with it; None: as it is. A no counts for each alert of it,
    and so does a yes when no alert is told of with it, unless it may be meant `elsewhere`, for another alert or a time.

    Returns:
        What its Heinzel has to say of the sound of its alerts; empty when nothing was said of an alert or a sound.

    Raises:
        HeinzelError: If this Heinzel may alert of too many things already.
    """
    page, by = artifact.shows, author or THE_PERSON
    if not isinstance(page, Page):
        return []
    refresher, there = Refresher(kernel, crud), ArtifactJournal(crud).kept(session)
    stands = any(each.artifact.artifact_id == artifact.artifact_id for each in there)
    if stands and looks:
        refresher.keep(session, artifact.artifact_id, page, looks)
    if stands and (told := list(told)):
        refresher.sure(session, artifact, told)
    alerts, start = Alerts(kernel, crud), f"artifact:{artifact.artifact_id}:"
    wanted = {rule_key(artifact, rule): rule for rule in page.rules if rule.do == "alert" and not rule.asks}
    for each in alerts.allowed(session):
        if each.key.startswith(start) and (not stands or each.key not in wanted):
            alerts.end(session, each.key, by)
    _jobs_changed.tell(kernel.settings.state_dir)
    begun = {rule_key(artifact, rule) for rule in told} & wanted.keys() if stands else set[str]()
    for key in begun:
        # Their own word was looked for in what they typed (`Word.may_tell`), so nobody else's can be it.
        what = in_words(wanted[key])
        mine = {"watched": True, "stranger": False, "asks_now": not by.asked}
        alerts.allow(session, key, what, **mine, with_sound=with_sound, author=by)
    if with_sound and elsewhere and not begun:
        with_sound = None
    if not stands or not (begun or with_sound is not None):
        return []
    theirs = [each for each in alerts.rights(session).rights if each.key in wanted]
    for each in theirs if with_sound is False or (with_sound and not begun) else ():
        alerts.sound(session, each.right_id, on=with_sound is True, author=by)
    loud = {each.with_sound if with_sound is None else with_sound for each in theirs if not begun or each.key in begun}
    return [f"The alert comes {WITH if each else WITHOUT}: say so." for each in sorted(loud)]


def brought_back(kernel: "Kernel", crud: SessionCrud, session: str, *, pressed: bool) -> None:
    """After an Undo: a rule that stands again brings its right to alert back, if that ended with the rule.

    One the person took back in the list of alerts, while the rule stood, stays taken back. Without their press the
    rule waits for one.
    """
    alerts, journal = Alerts(kernel, crud), ArtifactJournal(crud)
    allowed = {each.key for each in alerts.allowed(session)}
    for kept in journal.kept(session):
        page, lost = kept.artifact.shows, list[Rule]()
        for rule in page.rules if isinstance(page, Page) else ():
            key = rule_key(kept.artifact, rule)
            if (
                rule.do == "alert"
                and not rule.asks
                and key not in allowed
                and not _was_taken_back(crud, session, kept, key)
            ):
                lost.append(rule)
        if pressed:
            for rule in lost:
                loud = _had_a_sound(crud, session, rule_key(kept.artifact, rule))
                keep_page(kernel, crud, session, kept.artifact, told=[rule], author=Author(asked=True), with_sound=loud)
        elif lost:
            journal.change(session, kept.artifact.artifact_id, partial(_asking, lost))


def _asking(lost: list[Rule], now: Artifact) -> Artifact:
    if not isinstance(page := now.shows, Page):
        return now
    rules = [rule.model_copy(update={"asks": True}) if rule in lost else rule for rule in page.rules]
    return now.model_copy(update={"shows": page.model_copy(update={"rules": rules})})


def _had_a_sound(crud: SessionCrud, session: str, key: str) -> bool | None:
    """Whether the right for `key` had a sound when it ended; None, which leaves it as it is, when it had none."""
    ours = right_id(key)
    for event in reversed(crud.repository.control_read(session).events):
        if event.kind == ALERT_ALLOWED and event.data.get("right_id") == ours:
            with contextlib.suppress(HeinzelError, OSError, ValidationError):
                return AlertRight.model_validate(crud.read_body(session, event)).with_sound or None
            return None
    return None


def _was_taken_back(crud: SessionCrud, session: str, kept: Kept, key: str) -> bool:
    """Whether the right ended while its rule stood: then it was the person, in the list of alerts."""
    events, ours = crud.repository.control_read(session).events, right_id(key)
    ended = max((e.seq for e in events if e.kind == ALERT_ENDED and e.data.get("right_id") == ours), default=0)
    if not ended:
        return False
    before = standing_records(each for each in events if each.seq < ended).get(kept.artifact.artifact_id)
    if before is None:
        return False
    with contextlib.suppress(HeinzelError, OSError, ValidationError):
        page = Artifact.model_validate(crud.read_body(session, before[0])).shows
        return isinstance(page, Page) and any(rule_key(kept.artifact, each) == key for each in page.rules)
    return True


def _is_old(read: Read | None, look: Remembered, now: datetime) -> bool:
    """Whether the numbers are from too long ago to say anything about the last hour."""
    every = timedelta(seconds=(read.every if read is not None else None) or _HOUR)
    return look.as_of is not None and now - look.as_of > 2 * every


def _by_the_hour(every: int | None) -> bool:
    return every is not None and every % _HOUR == 0 and 24 % (every // _HOUR) == 0


def _missing(page: Page, looks: "Mapping[str, Remembered]") -> set[str]:
    """The values with a rule whose last answer was not whole yet, as when a service counts a little later."""
    ruled = {rule.value for rule in page.rules if not rule.asks}
    return {name for name, each in looks.items() if name in ruled and each.state == "ok" and not each.whole}


def _is_due(value: PageValue, page: Page, memory: Memory, slot: datetime) -> bool:
    """Whether hz looks at this value now: each has its own interval, whatever the others of the page have."""
    if value.read is not None:
        every = value.read.every if not value.read.asks else None
    else:
        ruled = value.own is not None and any(rule.value == value.name and not rule.asks for rule in page.rules)
        every = _HOUR if ruled else None
    if every is None:
        return False
    if (
        (before := memory.values.get(value.name)) is None
        or before.looked is None
        or value.name in _missing(page, memory.values)
    ):
        return True
    if not _by_the_hour(every):
        return slot - before.looked >= timedelta(seconds=every) - _A_LITTLE
    here = slot.astimezone()
    return before.looked < here.replace(
        hour=here.hour - here.hour % (every // _HOUR), minute=0, second=0, microsecond=0
    )


def _trigger(every: int) -> tuple[str, timedelta | None]:
    """Whole hours come a little after the hour, so that the hour before is over; anything else is an interval."""
    hours = every // _HOUR
    if not _by_the_hour(every):
        return "", timedelta(seconds=every)
    return f"{_AFTER} {'0' if every == _DAY else '*' if hours == 1 else f'*/{hours}'} * * *", None


def page_lets(kernel: "Kernel", crud: SessionCrud) -> list[JobLet]:
    """One for each page that is kept up to date; the service learns of a new one at once (`_jobs_changed`)."""
    if not kernel.provides(CurrentUser):
        return []
    try:
        kernel.resolve(CurrentUser).context()
        heads = crud.repository.heads()
    except HeinzelError:
        return []
    refresher, found, there, all_read = Refresher(kernel, crud), list[JobLet](), set[str](), True
    for head in heads:
        all_read = all_read and not head.problem
        if head.problem:
            continue
        with contextlib.suppress(HeinzelError, OSError):
            for kept in ArtifactJournal(crud).kept(head.session):
                there.add(kept.artifact.artifact_id)
                page = as_it_goes_on(kernel.settings.state_dir, head.session, kept.artifact).shows
                if isinstance(page, Page) and (every := interval_of(page)) is not None:
                    found.append(_let(refresher, head.session, kept.artifact.artifact_id, every))
            continue
        all_read = False
    if all_read:
        forget(kernel.settings.state_dir, there, datetime.now(UTC) - _STALE)
        forget_cards(kernel.settings.state_dir, there, datetime.now(UTC) - _STALE)
    return found


def pages_there(crud: SessionCrud) -> set[str]:
    """The pages of all Heinzels as far as their records can be read; without its values a page is read anew.

    Raises:
        HeinzelError: If the list of Heinzels can't be read now.
    """
    found = set[str]()
    for head in crud.repository.heads():
        if not head.problem:
            with contextlib.suppress(HeinzelError, OSError):
                found |= {kept.artifact.artifact_id for kept in ArtifactJournal(crud).kept(head.session)}
    return found


def _let(refresher: Refresher, session: str, artifact_id: str, every: int) -> JobLet:
    def run(slot: datetime) -> "JsonValue | JobInactive":
        return refresher.due(session, artifact_id, slot)

    def unavailable() -> "JsonValue":
        msg = "This runs only at the times of the page"
        raise HeinzelError(msg)

    schedule, interval = _trigger(every)
    return JobLet(
        name=f"page-{artifact_id}",
        func=unavailable,
        run_for_slot=run,
        scheduled_only=True,
        summary="Keep a page of a Heinzel up to date",  # agents read this list, and the page is private
        schedule=schedule,
        every=interval,
        timeout=_LONGEST,
        retries=0,
        catch_up=CatchUp.LATEST,
    )


__all__ = [
    "MAX_REPEATED",
    "Refresher",
    "brought_back",
    "in_words",
    "interval_of",
    "keep_page",
    "named",
    "page_lets",
    "pages_there",
    "rule_key",
]
