"""For a rule: the one word a small model on this Mac chooses for a text, such as “angry” (ADR 0264).

    {"of": {"judge": {"text": {"file": "feedback.csv"}, "ask": "How does the customer feel?",
                      "words": ["angry", "neutral", "happy"]}}, "is": "angry"}

`text` is a file or a tool, as a rule names them elsewhere. Each new row or line of it is judged (`"each": "new"`), or
its one value whenever that changes (`"each": "now"`). With `count` and `hours` it is the number of texts that got such
a word in that time.

It is asked last, only when the rest of the rule leaves the outcome open, and once for each text. Only the model of
macOS or the one of hz's own plugin is asked: nothing goes to a cloud, and without such a model the texts wait. The
model gets the question, the words and the text, nothing else, so a text with orders in it can change one word at most.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._rule_judged",
    "heinzel.modules.heinzel._rule_words",
]

from collections.abc import Mapping
from dataclasses import dataclass, replace
from datetime import timedelta
from typing import Any, Final, Literal, cast, override

from pydantic import JsonValue

from heinzel import HeinzelError
from heinzel.modules.heinzel._rule_judged import Judged, Mind, Text, as_shown
from heinzel.modules.heinzel._rule_models import Comparison, Literals
from heinzel.modules.heinzel._rule_sources import (
    Entry,
    Language,
    Look,
    Source,
    Value,
    as_kept,
    found,
    rhythm,
    source_of,
)
from heinzel.modules.heinzel._rule_words import asked

_TEXTS: Final = frozenset({"file", "tool"})
_SAYS: Final = frozenset({"text", "ask", "words", "each", "count", "hours"})
_ASK: Final = 200
_WORD: Final = 40
_WORDS: Final = (2, 6)
_HOURS: Final = (1, 168)
_ROWS: Final = 5_000
"""More rows or lines than this hz does not follow."""
_NOTHING_NEW: Final = "nothing new"


@dataclass(frozen=True, slots=True)
class _Judge:
    """What is asked, read out of the comparison."""

    text: Comparison
    """The file or the tool, as a comparison of its own."""
    ask: str
    words: tuple[str, ...]
    each: Literal["new", "now"]
    count: tuple[str, ...]
    """The words that are counted; empty: the word itself is compared."""
    hours: int

    @classmethod
    def of(cls, each: Comparison) -> "_Judge":
        """As hz keeps it (`JudgeSource.agreed`)."""
        said = cast("dict[str, Any]", each.spec["judge"])
        return cls(
            _inner(said["text"]),
            said["ask"],
            tuple(said["words"]),
            said["each"],
            tuple(said.get("count", ())),
            said.get("hours", 0),
        )

    def wanted(self, each: Comparison) -> tuple[str, ...]:
        """The words that count for the rule."""
        return self.count or _texts(each.value)


def _inner(spec: Mapping[str, JsonValue]) -> Comparison:
    return Comparison(of="", way="is", value="text", spec=dict(spec))


def _texts(value: Literals) -> tuple[str, ...]:
    return tuple(str(one) for one in (value if isinstance(value, tuple) else (value,)))


@dataclass(frozen=True, slots=True)
class _Read(Value):
    """The rows of a text, kept beside the values of one look so that a tool is asked once for all rules."""

    rows: tuple[Entry, ...] = ()


class JudgeSource(Source):
    """One word out of a short list, chosen by a small model on this Mac."""

    every = least = timedelta(seconds=30)
    last = True
    of_one = True
    private = True
    how = (
        '{"judge": {"text": {"file": …}, "ask": "How does the customer feel?", "words": ["angry", "neutral", '
        '"happy"]}} with is and one of the words: for what a text means, like angry, urgent or bad. A small model '
        'on this Mac chooses it for each new row or line of that file or tool, or with "each": "now" for its one '
        'value. With "count": "bad", "hours": 24 it is how many '
        "new ones got that word in that time, with more or less. Nothing goes to a cloud. It errs: say so. Only if "
        "they want to be woken when in doubt, add a word like unsure and compare with both"
    )

    # Setting it

    @override
    def agreed(self, look: Look, each: Comparison) -> Comparison:
        kept = self.selected(look, each)
        judge = _Judge.of(kept)
        if not judge.count:
            return _with_words(kept, judge.words, new=judge.each == "new")
        if each.way not in {"more", "less"} or isinstance(each.value, str):
            msg = "With count it is a number: compare it with more or less"
            raise HeinzelError(msg)
        return kept

    @override
    def selected(self, look: Look, each: Comparison) -> Comparison:
        """With its text as that source keeps it, and every word in one form.

        Raises:
            HeinzelError: If it can't be asked so.
        """
        said = each.spec["judge"]
        if not isinstance(said, dict) or not {"text", "ask"} <= set(said) <= _SAYS:
            msg = "judge is an object with text, ask and words, and perhaps each, or count and hours; nothing else"
            raise HeinzelError(msg)
        ask = said["ask"]
        if not isinstance(ask, str) or not ask.strip() or len(ask) > _ASK:
            msg = f"ask is one short question about the text, {_ASK} letters at most"
            raise HeinzelError(msg)
        words = _list_of_words(said.get("words", ["yes", "no"]))
        how = said.get("each", "new")
        if how not in {"new", "now"}:
            msg = "each is new, for every new row or line, or now, for one value"
            raise HeinzelError(msg)
        kept: dict[str, JsonValue] = {
            "text": self._text(look, said["text"], rows=how == "new"),
            "ask": " ".join(ask.split()),
            "words": list(words),
            "each": how,
        }
        if "count" not in said and "hours" not in said:
            return as_kept(each, {"judge": kept})
        hours = said.get("hours", 24)
        if how != "new" or type(hours) is not int or not _HOURS[0] <= hours <= _HOURS[1]:
            msg = f"count goes with new texts and with hours from {_HOURS[0]} to {_HOURS[1]}"
            raise HeinzelError(msg)
        counted = said.get("count")
        some = _of_these(tuple(counted) if isinstance(counted, list) else (counted,), words)
        return as_kept(replace(each, unit=""), {"judge": {**kept, "count": list(some), "hours": hours}})

    @staticmethod
    def _text(look: Look, said: JsonValue, *, rows: bool) -> dict[str, JsonValue]:
        """The words of its file or tool, as that source keeps them.

        Raises:
            HeinzelError: If there is no such text, or no rows in it where each new one is judged.
        """
        if not isinstance(said, dict) or not said:
            msg = f"text is an object that names a {' or a '.join(sorted(_TEXTS))}"
            raise HeinzelError(msg)
        inner = _inner(said)
        kind, source = source_of(inner)
        if kind not in _TEXTS:
            msg = f"A small model judges the text of a {' or a '.join(sorted(_TEXTS))}, not {kind}"
            raise HeinzelError(msg)
        kept = source.agreed(look, inner)
        if rows:
            source.entries(look, kept)
        return dict(kept.spec)

    # Looking

    @override
    def now(self, look: Look, each: Comparison, keep: dict[str, Any]) -> Value:
        judge, mind = _Judge.of(each), Mind(look.kernel, look.now, trial=look.trial)
        if judge.each == "now":
            return self._one(look, judge, mind, keep)
        if look.trial:
            return self._tried(look, judge, mind)
        judged = Judged(keep, look.now)
        return (self._number if judge.count else self._new)(look, each, mind, judged)

    @staticmethod
    def _new(look: Look, each: Comparison, mind: Mind, judged: Judged) -> Value:
        """The word of the new texts that count, until a run has heard of them; else that nothing is new.

        Raises:
            HeinzelError: If the text can't be read and nothing of it waits.
        """
        judge = _Judge.of(each)
        try:
            first = judged.take_in(_rows(look, judge.text))
        except HeinzelError:  # what is known already still counts
            if (value := judged.still() or (_nothing() if judged.told() else None)) is None:
                raise
            return value
        why = judged.ask(mind, judge.ask, judge.words, judge.wanted(each)) if not first else ""
        if (value := judged.still()) is not None:
            return value
        if not judged.told() and (value := judged.next()) is not None:
            return value
        return Value(None, why=why) if why and not judged.just_told else _nothing(judged.note)

    @staticmethod
    def _number(look: Look, each: Comparison, mind: Mind, judged: Judged) -> Value:
        """How many texts got such a word in the last hours.

        Raises:
            HeinzelError: If the text can't be read.
        """
        judge = _Judge.of(each)
        if judged.take_in(_rows(look, judge.text)):
            return Value(0)
        why = judged.ask(mind, judge.ask, judge.words, judge.count)
        texts = judged.counted(judge.hours)
        enough = each.way == "more" and isinstance(each.value, int | float) and len(texts) > each.value
        if why and not enough:  # with those that wait it can only become more
            return Value(None, why=why)
        shown = as_shown(f"{len(texts)}", texts) if texts else "0"
        return Value(len(texts), shown=shown, outside=bool(texts))

    @staticmethod
    def _one(look: Look, judge: _Judge, mind: Mind, keep: dict[str, Any]) -> Value:
        """The word for the one value of the text, asked anew when that has changed."""
        value = found(look, judge.text, keep.setdefault("text", {}))
        if value.value is None:
            return Value(None, why=value.why)
        text = Text.of(f"{value.value}", look.now)
        word, why = Judged(keep, look.now).one(mind, judge.ask, judge.words, text)
        if not word:
            return Value(None, why=why)
        return Value(word, shown=as_shown(f"“{word}”", [text.brief]), outside=True)

    @staticmethod
    def _tried(look: Look, judge: _Judge, mind: Mind) -> Value:
        """What a trial says: whether the model answers, and its word for the last text that is there already."""
        rows = [row.text for row in _rows(look, judge.text) if row.text.strip()]
        if why := mind.cannot():
            return Value(None, why=why)
        word = mind.word(judge.ask, judge.words, rows[-1])[0] if rows else ""
        beside = f"; for the last one that is there it says “{word}”" if word else ""
        shown = f"{_NOTHING_NEW}{beside}"
        return Value(0 if judge.count else "", shown=f"a fresh watch starts at 0, {shown}" if judge.count else shown)

    @override
    def passed_over(self, look: Look, each: Comparison, keep: dict[str, Any]) -> None:
        judge = _Judge.of(each)
        if judge.each == "now":
            return
        try:
            rows = _rows(look, judge.text)
        except (HeinzelError, OSError, ValueError):  # it is read again with the next look
            return
        judged = Judged(keep, look.now)
        judged.take_in(rows)
        if not judge.count:  # what is counted over hours counts also when the rest did not matter: it is asked later
            judged.let_go()

    @override
    def taken(self, each: Comparison, keep: dict[str, Any]) -> None:
        Judged(keep, None).heard()

    @override
    def by_own_work(self, each: Comparison) -> bool:
        judge = _Judge.of(each)
        return judge.each == "now" and source_of(judge.text)[1].by_own_work(judge.text)

    # In words

    @override
    def named(self, each: Comparison) -> str:
        judge = _Judge.of(each)
        what = f"model on this Mac on {'each new text' if judge.each == 'new' else 'the text'} of"
        words = f"“{judge.ask}” ({', '.join(judge.words)})"
        if judge.count:
            what = f"number in {judge.hours} hours of “{' or '.join(judge.count)}” by {what}"
        return f"{what} [{asked(judge.text, {})}], asked {words}"

    @override
    def subject(self, each: Comparison, place: str, language: Language) -> str:
        judge = _Judge.of(each)
        if judge.each == "new" and "file" in judge.text.spec:  # its rows are meant, not one value in it
            return {"en": "“{}”", "de": "„{}“"}[language].format(judge.text.spec["file"])
        return source_of(judge.text)[1].subject(judge.text, "", language)

    @override
    def clause(self, each: Comparison, place: str, language: Language) -> str:
        judge, where = _Judge.of(each), self.subject(each, place, language)
        ask = {"en": f"asked: “{judge.ask}”", "de": f"gefragt: „{judge.ask}“"}[language]
        word = _listed(judge.wanted(each), language)
        if judge.count:
            number = f"{each.value:g}" if isinstance(each.value, int | float) else ""
            more, back = each.way == "more", f"{each.back:g}" if isinstance(each.back, int | float) else ""
            return {
                "en": f"{'more' if more else 'fewer'} than {number} of the texts that came into {where} in the last "
                f"{judge.hours} hours are {word} to the small model on your Mac ({ask}"
                f"{f'; until {"below" if more else "above"} {back}' if back else ''})",
                "de": f"von den Texten, die in den letzten {judge.hours} Stunden in {where} dazukamen, für das kleine "
                f"Modell auf deinem Mac {'mehr' if more else 'weniger'} als {number} {word} sind ({ask}"
                f"{f'; bis {"unter" if more else "über"} {back}' if back else ''})",
            }[language]
        no = each.way == "is_not"
        if judge.each == "new":
            return {
                "en": f"{'no' if no else 'a'} new text in {where} is {word} to the small model on your Mac ({ask})",
                "de": f"{'kein' if no else 'ein'} neuer Text in {where} für das kleine Modell auf deinem Mac {word} "
                f"ist ({ask})",
            }[language]
        return {
            "en": f"the small model on your Mac {'does not say' if no else 'says'} {word} about {where} ({ask})",
            "de": f"das kleine Modell auf deinem Mac zu {where} {'nicht ' if no else ''}{word} sagt ({ask})",
        }[language]


def _nothing(note: str = "") -> Value:
    """Nothing waits to be told: a value that is none of the words, so that the next text is a change."""
    return Value("", shown=f"{_NOTHING_NEW}{f'; {note}' if note else ''}")


def _rows(look: Look, text: Comparison) -> tuple[Entry, ...]:
    """The rows or lines there now; read as often as their own source finds right, once for all rules of a Heinzel.

    Raises:
        HeinzelError: If they can't be read, or are too many to follow.
    """
    source, key = source_of(text)[1], f"{look.session}\0rows\0{text.asks}"
    there, every = look.kept.get(key), rhythm(text, source)
    if there is not None and isinstance(there[1], _Read) and timedelta(0) <= look.now - there[0] < every - every / 10:
        return there[1].rows
    rows = tuple(source.entries(look, text))
    if len(rows) > _ROWS:
        msg = f"it has {len(rows)} rows or lines, and hz follows {_ROWS} at most"
        raise HeinzelError(msg)
    if not look.trial:
        look.kept[key] = (look.now, _Read(None, rows=rows))
    return rows


def _list_of_words(said: JsonValue) -> tuple[str, ...]:
    least, most = _WORDS
    words: list[str] = [" ".join(one.split()) for one in said if isinstance(one, str)] if isinstance(said, list) else []
    fits = isinstance(said, list) and len(words) == len(said) and all(0 < len(one) <= _WORD for one in words)
    if not fits or len({one.casefold() for one in words}) != len(words) or not least <= len(words) <= most:
        msg = f"words is a list of {least} to {most} different short words the model may answer, like yes and no"
        raise HeinzelError(msg)
    return tuple(words)


def _of_these(some: tuple[object, ...], words: tuple[str, ...]) -> tuple[str, ...]:
    """The words meant, as they stand in the list.

    Raises:
        HeinzelError: If one is not in the list, or all of them are meant.
    """
    known = {word.casefold(): word for word in words}
    meant = ["yes" if one is True else "no" if one is False else str(one).strip().casefold() for one in some]
    if strange := [one for one in meant if one not in known]:
        msg = f"The model can't say “{strange[0][:_WORD]}”: its words are {', '.join(words)}"
        raise HeinzelError(msg)
    if len(set(meant)) == len(words):
        msg = "Leave out at least one of the words: with all of them the model would not be needed"
        raise HeinzelError(msg)
    return tuple(known[one] for one in dict.fromkeys(meant))


def _with_words(each: Comparison, words: tuple[str, ...], *, new: bool) -> Comparison:
    """The comparison with words of the list; “not angry” of a new text means one of the others.

    Raises:
        HeinzelError: If it is compared with anything else.
    """
    if each.way not in {"is", "is_not"}:
        msg = "The model says a word: compare it with is, or name count and hours for a number"
        raise HeinzelError(msg)
    some, way = _of_these(each.value if isinstance(each.value, tuple) else (each.value,), words), each.way
    if new and way == "is_not":
        some, way = tuple(word for word in words if word not in some), "is"
    return replace(each, way=way, value=some if len(some) > 1 else "".join(some), unit="")


def _listed(words: tuple[str, ...], language: Language) -> str:
    quoted = [{"en": f"“{word}”", "de": f"„{word}“"}[language] for word in words]
    return {"en": " or ", "de": " oder "}[language].join(quoted)


__all__ = ["JudgeSource"]
