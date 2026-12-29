"""Which texts a small model on this Mac has judged for one comparison, and which still wait (ADR 0264).

All of it is in the small table a source keeps for its comparison, so it survives a restart. Of a text it holds a
fingerprint; the first words stay only of one that a run has to hear of, or that is counted.

A new text goes through these: `waits` until the model has said its word, `next` if the word counts, `tells` while the
rule stands on it. When a run has heard of it, the value is “nothing new” for one look, so that what came meanwhile is a
change of its own and wakes again.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._rule_properties",
    "heinzel.modules.heinzel._senses_so",
]

import hashlib
import time
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Any, Final

from heinzel import HeinzelError
from heinzel.modules.heinzel._rule_properties import runs_low
from heinzel.modules.heinzel._rule_sources import Entry, Value
from heinzel.modules.heinzel._senses_so import is_so
from heinzel.services.ai._local_mind import LocalMind

if TYPE_CHECKING:
    from heinzel import Kernel

A_LOOK: Final = 30
"""How many texts one comparison has judged in one look."""
AN_HOUR: Final = 200
SECONDS: Final = 10.0
"""After so long no further text is begun in this look, for all rules together: others wait for the same process."""
BUSY_WAITS: Final = timedelta(minutes=10)
"""How long a text waits for this Mac to be less busy; then it is asked all the same, `_WHILE_BUSY` a look."""
_WHILE_BUSY: Final = 3
_HELD: Final = timedelta(hours=1)
"""How long a word waits for the rest of the rule to be known, or for a run that fails; then the next texts have their
turn."""
_GONE: Final = timedelta(days=1)
"""How long a text that is gone is still known, as when a file is written anew or a list turns its pages."""
_GONE_MOST: Final = 1_000
_TRIES: Final = 3
_AGAIN: Final = timedelta(minutes=10)
_IN_A_ROW: Final = 2
"""How many runs in a row may be brought by what came during the run before: else a Heinzel that writes into the text it
is woken by could wake itself all day."""
_SHOWN: Final = 80
_ROWS: Final = 5
_ABOUT_THE_TEXT: Final = frozenset({"refused", "too-long", "no-language", "shape", "empty"})
_SETTINGS: Final = "Your person can download it in Settings, AI, On this Mac; offer it"
_WHY: Final = {
    "off": "the small model on this Mac is switched off in Settings, AI, On this Mac",
    "absent": f"the small model is not on this Mac yet. {_SETTINGS}",
    "no-way": "there is no small model on this Mac. The plugin heinzel-on-this-mac brings one",
    "fetching": "the small model is still being downloaded",
    "waiting": "the download of the small model waits to go on",
    "checking": "the small model is still being checked",
    "unfit": "this computer can't run the small model",
    "switched-off": "Apple Intelligence is switched off, and there is no other small model on this Mac",
}
_NO_WORD: Final = "the small model gave no word for it"
_ELSE: Final = "the small model on this Mac doesn't answer now"


@dataclass(frozen=True, slots=True)
class Text:
    """One text: its fingerprint, and what it says."""

    print: str
    text: str
    at: datetime

    @classmethod
    def of(cls, text: str, at: datetime, number: int = 0) -> "Text":
        """`number`: how many of the same words stand before it, so that two people may write the same."""
        words = f"{number}\0{text}" if number else text
        return cls(hashlib.sha256(words.encode()).hexdigest()[:16], text, at)

    @property
    def brief(self) -> str:
        """Its first words."""
        words = " ".join(self.text.split())
        return f"{words[: _SHOWN - 1]}…" if len(words) > _SHOWN else words


def as_shown(front: str, texts: Sequence[str]) -> str:
    """A word or a number, and the first words of the texts behind it."""
    more = f" and {len(texts) - _ROWS} more" if len(texts) > _ROWS else ""
    return f"{front}: {'; '.join(f'“{text}”' for text in texts[:_ROWS])}{more}"


class Mind:
    """The small model on this Mac in one look: asked while there is time, and never while this Mac should be spared."""

    _spent: tuple[datetime | None, float] = (None, 0.0)
    """How long the model has worked in the look of this moment, for all rules."""

    def __init__(self, kernel: "Kernel", now: datetime, *, trial: bool = False) -> None:
        """`trial`: the person waits for the answer, so it is asked also on a busy Mac."""
        self._kernel, self._now, self._trial = kernel, now, trial

    def cannot(self) -> str:
        """Why no model answers here now, in words for the person; empty when one does."""
        try:
            way, state = self._kernel.resolve(LocalMind).own()
        except (HeinzelError, LookupError):
            return _WHY["no-way"]
        return "" if way is not None else _WHY.get(state.reason, _ELSE)

    def spares(self, since: datetime) -> tuple[int, str]:
        """How many texts may be asked now, and why not more. `since`: when the oldest of them came."""
        if self._trial:
            return A_LOOK, ""
        if runs_low():
            return 0, "the battery of this Mac is low"
        if is_so(self._kernel, "mac busy"):
            return (0 if self._now - since < BUSY_WAITS else _WHILE_BUSY), "this Mac is busy"
        return A_LOOK, ""

    def has_time(self) -> bool:
        """Whether one more text may begin in this look."""
        at, seconds = Mind._spent
        return at != self._now or seconds < SECONDS

    def word(self, ask: str, words: Sequence[str], text: str) -> tuple[str, str]:
        """The word for a text, or the problem in one word."""
        began = time.monotonic()
        said = self._kernel.resolve(LocalMind).one_of(ask, words, text)
        at, seconds = Mind._spent
        Mind._spent = self._now, (seconds if at == self._now else 0.0) + time.monotonic() - began
        return said.word, said.problem


class Judged:
    """The texts of one comparison, in the table `keep` that hz stores for it."""

    def __init__(self, keep: dict[str, Any], now: datetime | None) -> None:
        """`now`: the moment of the look; None where no time matters."""
        self._keep, self._at = keep, now
        self._texts = dict[str, Text]()
        self.just_told = False
        """Whether a run has heard of the last ones just now: then nothing is new for this one look."""

    @property
    def _now(self) -> datetime:
        assert self._at is not None  # noqa: S101 - only `heard` is called without one
        return self._at

    def _list(self, name: str) -> list[dict[str, Any]]:
        kept: list[dict[str, Any]] = self._keep.setdefault(name, [])
        return kept

    @property
    def note(self) -> str:
        """What became of texts that nobody is woken for, for whoever looks at the rule."""
        return str(self._keep.get("note", ""))

    # What is there

    def take_in(self, rows: Sequence[Entry]) -> bool:
        """Note which texts are new. Whether this was the first look: then all of them are known already."""
        first, same = "seen" not in self._keep, Counter[str]()
        for row in rows:
            if not row.text.strip():
                continue
            one = Text.of(row.text, self._now, same[row.text])
            same[row.text] += 1
            self._texts[one.print] = one
        gone: dict[str, str] = self._keep.get("gone", {})
        known = {*self._keep.get("seen", ()), *gone}
        moment = self._now.isoformat()
        gone = {each: at for each, at in gone.items() if self._now - datetime.fromisoformat(at) < _GONE}
        gone |= dict.fromkeys(self._keep.get("seen", ()), moment)
        gone = {each: at for each, at in gone.items() if each not in self._texts}
        self._keep["gone"] = dict(list(gone.items())[-_GONE_MOST:])
        self._keep["seen"] = list(self._texts)
        if not first:
            self._list("waits").extend({"print": each, "at": moment} for each in self._texts if each not in known)
        self._keep["waits"] = [each for each in self._list("waits") if each["print"] in self._texts]
        return first

    # The model

    def ask(self, mind: Mind, ask: str, words: Sequence[str], wanted: Sequence[str]) -> str:
        """Have the texts judged that wait, the oldest first; why some of them wait on, empty when none does."""
        waits = self._list("waits")
        if not waits:
            return ""
        if why := mind.cannot():
            return self._still(why)
        most, why = mind.spares(datetime.fromisoformat(waits[0]["at"]))
        due = [each for each in waits if datetime.fromisoformat(each.get("again", each["at"])) <= self._now]
        for each in due[:most]:
            if not mind.has_time() or not self._has_room():
                why = why or "it goes on with a later look"
                break
            text = self._texts[each["print"]]
            word, problem = mind.word(ask, words, text.text)
            if not word and problem not in _ABOUT_THE_TEXT:
                waits.remove(each)  # another one is first next time, should it be this text after all
                waits.append(each)
                return self._still(_WHY.get(problem, _ELSE))
            if word or self._gives_up(each):
                waits.remove(each)
            if word in wanted:
                self._list("next").append({"word": word, "text": text.brief, "at": each["at"]})
        return self._still(why or _NO_WORD) if waits else ""

    def one(self, mind: Mind, ask: str, words: Sequence[str], text: Text) -> tuple[str, str]:
        """The word for the one text there is now, asked once; or why there is none."""
        kept: dict[str, Any] = self._keep.get("one", {})
        if kept.get("print") != text.print:
            kept = self._keep["one"] = {"print": text.print, "at": text.at.isoformat()}
        if word := str(kept.get("word", "")):
            return word, ""
        rests = datetime.fromisoformat(kept.get("again", kept["at"])) > self._now or kept.get("tries", 0) >= _TRIES
        most, busy = mind.spares(datetime.fromisoformat(kept["at"]))
        why = _NO_WORD if rests else mind.cannot() or ("" if most else busy)
        if not why and not (mind.has_time() and self._has_room()):
            why = "the small model had enough to do; it is asked with a later look"
        if why:
            return "", why
        word, problem = mind.word(ask, words, text.text)
        if word:
            kept["word"] = word
        elif problem in _ABOUT_THE_TEXT:
            self._gives_up(kept)
        return word, "" if word else _NO_WORD if problem in _ABOUT_THE_TEXT else _WHY.get(problem, _ELSE)

    def _still(self, why: str) -> str:
        many = len(self._list("waits"))
        return f"{'one new text waits' if many == 1 else f'{many} new texts wait'} to be judged: {why}"

    def _has_room(self) -> bool:
        """Whether the hour has room for one more; it is counted then."""
        hour = f"{self._now:%Y-%m-%d %H}"
        begun = self._keep.get("hour", ["", 0])
        many = begun[1] if begun[0] == hour else 0
        if many >= AN_HOUR:
            return False
        self._keep["hour"] = [hour, many + 1]
        return True

    def _gives_up(self, each: dict[str, Any]) -> bool:
        each["tries"] = each.get("tries", 0) + 1
        each["again"] = (self._now + _AGAIN * each["tries"]).isoformat()
        if each["tries"] < _TRIES:
            return False
        self._keep["note"] = "the small model gave no word for one text, so it was let go by"
        return True

    # What the rule stands on

    def still(self) -> Value | None:
        """The word that waits to be told, or for the rest of the rule."""
        if not (tells := self._list("tells")):
            return None
        if self._now - datetime.fromisoformat(self._keep["told"]) >= _HELD:
            self._keep["tells"], self._keep["gap"] = [], "old"
            return None
        texts = [each["text"] for each in tells]
        return Value(tells[0]["word"], shown=as_shown(f"“{tells[0]['word']}”", texts), outside=True)

    def told(self) -> bool:
        """Whether a run has just heard of it: then nothing is new for one look."""
        gap = self._keep.pop("gap", "")
        self.just_told = bool(gap)
        if gap != "run":
            return bool(gap)
        came = bool(self._list("next"))
        self._keep["row"] = self._keep.get("row", 0) + 1 if came else 0
        if self._keep["row"] > _IN_A_ROW:
            self._keep["row"], self._keep["next"] = 0, []
            self._keep["note"] = "what came during the last run was let go by, for this Heinzel seemed to wake itself"
        return True

    def next(self) -> Value | None:
        """Let the rule stand on what was judged since; None when no word counted."""
        if not self._list("next"):
            return None
        self._keep["tells"], self._keep["next"] = self._list("next"), []
        self._keep["told"] = self._now.isoformat()
        self._keep.pop("note", None)
        return self.still()

    def heard(self) -> None:
        """A run has heard of it."""
        if self._keep.get("tells"):
            self._keep["tells"], self._keep["gap"] = [], "run"

    def let_go(self) -> None:
        """The rest of the rule has decided: what is new now is not asked."""
        self._keep.update(waits=[], next=[], tells=[])
        self._keep.pop("gap", None)

    def counted(self, hours: int) -> list[str]:
        """The first words of the texts that got such a word and came in the last hours, the newest first."""
        since = self._now - timedelta(hours=hours)
        self._keep["next"] = [each for each in self._list("next") if datetime.fromisoformat(each["at"]) > since]
        return [each["text"] for each in reversed(self._list("next"))]


__all__ = ["AN_HOUR", "A_LOOK", "BUSY_WAITS", "Judged", "Mind", "Text", "as_shown"]
