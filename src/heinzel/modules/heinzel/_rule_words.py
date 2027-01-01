"""A rule in words: one plain sentence in German and English, and the expression with one comparison a line (ADR 0264).

hz writes the sentence from the tree, never the AI, so it says what the rule does and not what was meant. Brackets
stand wherever and and or could be misread. Each comparison names its place.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._rule_sources",
]

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from typing import Final

from heinzel import HeinzelError
from heinzel.modules.heinzel._rule_models import HERE, WORKSPACE, Comparison, Part, Rule, RuleWords
from heinzel.modules.heinzel._rule_sources import Language, source_of
from heinzel.spec._untrusted import framed

_HOME: Final = frozenset({"home", "at home", "zuhause", "zu hause", "daheim", "my home", "mein zuhause"})
_WORK: Final = frozenset({"work", "at work", "arbeit", "bei der arbeit", "auf arbeit", "die arbeit", "büro", "office"})
"""How a sentence reads for these two names; the rule and hz's records know no such place."""
_CALLED: Final[dict[str, dict[Language, str]]] = {
    HERE: {"en": "where you are", "de": "bei dir"},
    WORKSPACE: {"en": "where your Mac is", "de": "am Ort deines Mac"},
}
_PAIR: Final = 2


def place_words(at: str | None, names: Mapping[str, str], language: Language) -> str:
    """“at home”, “at “Gym””, “where you are”; empty without a place. `names`: what each id is called."""
    if at is None:
        return ""
    if at in _CALLED:
        return _CALLED[at][language]
    name = names.get(at, "")
    if not name:
        return {"en": "at a place that is not named any more", "de": "an einem Ort, den es nicht mehr gibt,"}[language]
    if name.casefold() in _HOME:
        return {"en": "at home", "de": "zuhause"}[language]
    if name.casefold() in _WORK:
        return {"en": "at work", "de": "bei der Arbeit"}[language]
    return {"en": f"at “{name}”", "de": f"bei „{name}“"}[language]


def in_words(rule: Rule, names: Mapping[str, str]) -> RuleWords:
    """The sentence in both languages, which begins with when, for it stands behind “runs”; and the expression."""
    lines = [f"{'  ' * line.depth}{line.text}" for line in notation(rule, names)]
    return RuleWords(en=_sentence(rule, names, "en"), de=_sentence(rule, names, "de"), expression="\n".join(lines))


def _sentence(rule: Rule, names: Mapping[str, str], language: Language) -> str:
    said = _said(rule.tree, names, language, top=True)
    if language == "de":
        return {
            "true": f"wenn {said}",
            "false": f"wenn nicht mehr gilt, dass {said}",
            "both": f"jedes Mal, wenn es beginnt oder endet, dass {said}",
        }[rule.wake]
    return {
        "true": f"when {said}",
        "false": f"when this stops being so: {said}",
        "both": f"each time this begins or ends: {said}",
    }[rule.wake]


def _said(part: Part, names: Mapping[str, str], language: Language, *, top: bool = False) -> str:
    if isinstance(part, Comparison):
        return clause(part, names, language)
    if part.how == "not":
        inner = part.parts[0]
        if isinstance(inner, Comparison) and inner.way in {"is", "is_not"} and inner.within is None:
            return clause(_turned(inner), names, language)
        said = _said(inner, names, language, top=True)
        return {"en": f"it is not so that ({said})", "de": f"nicht gilt, dass ({said})"}[language]
    parts = [_said(each, names, language) for each in part.parts]
    if part.how == "all":
        joint = {"en": ", and also ", "de": " und "}[language]
        said = joint.join(parts)
        return said if top else f"({said})"
    first, more = {"en": ("either ", " or "), "de": ("", " oder ")}[language]
    said = first + (more if len(parts) == _PAIR else f",{more}").join(parts)
    return said if top else f"({said})"


def _turned(each: Comparison) -> Comparison:
    """The opposite of an is."""
    return replace(each, way="is_not" if each.way == "is" else "is")


def clause(each: Comparison, names: Mapping[str, str], language: Language) -> str:
    """One comparison as a part of a sentence: “it is below 0 °C at home (until above 2 °C)”."""
    place = place_words(each.at, names, language)
    try:
        source = source_of(each)[1]
    except HeinzelError:
        return {"en": "something this hz doesn't know", "de": "etwas ist, was dieses hz nicht kennt"}[language]
    said = source.clause(each, place, language) or _plain(each, source.subject(each, place, language), language)
    if each.within is None or str(each.within) in said:
        return " ".join(said.split())
    beside = {
        "en": f" (only in the {each.within} minutes after that begins)",
        "de": f" (nur in den {each.within} Minuten, nachdem das beginnt)",
    }[language]
    return " ".join(f"{said}{beside}".split())


def _plain(each: Comparison, subject: str, language: Language) -> str:
    subject, unit = " ".join(subject.split()), f" {each.unit}" if each.unit else ""
    if each.way in {"more", "less"}:
        more, back = each.way == "more", f"{each.back:g}" if isinstance(each.back, int | float) else ""
        number = f"{each.value:g}" if isinstance(each.value, int | float) else str(each.value)
        if language == "de":
            until = f" (bis {'unter' if more else 'über'} {back})" if back else ""
            return f"{subject} {'mehr' if more else 'weniger'} als {number}{unit} ist{until}"
        until = f" (until {'below' if more else 'above'} {back})" if back else ""
        return f"{subject} is {'more' if more else 'less'} than {number}{unit}{until}"
    if isinstance(each.value, bool):
        yes = each.value is (each.way == "is")
        return {
            "en": f"{subject} is {'so' if yes else 'not so'}",
            "de": f"{subject} {'zutrifft' if yes else 'nicht zutrifft'}",
        }[language]
    several = each.value if isinstance(each.value, tuple) else (each.value,)
    quoted = {"en": "“{}”", "de": "„{}“"}[language]
    words = [quoted.format(one) if isinstance(one, str) else f"{one:g}" for one in several]
    listed = ", ".join(words[:-1]) + ({"en": " or ", "de": " oder "}[language] if len(words) > 1 else "") + words[-1]
    no = each.way == "is_not"
    if language == "de":
        return f"{subject} {'nicht ' if no else ''}{listed} ist"
    return f"{subject} is {'not ' if no else ''}{listed}"


# One comparison a line ------------------------------------------------------------------------------------------------


def asked(each: Comparison, names: Mapping[str, str]) -> str:
    """What one comparison looks at, with its place: “degrees at home”."""
    if each.spec and (named := _named(each)):
        of = named
    elif each.spec:
        of = ", ".join(f"{name} {_literal(value)}" for name, value in each.spec.items())
    else:
        of = each.of.replace("_", " ")
    at = (
        ""
        if each.at is None
        else each.at
        if each.at in {HERE, WORKSPACE}
        else names.get(each.at, "a place that is gone")
    )
    return f"{of} at {at}" if at else of


def _named(each: Comparison) -> str:
    try:
        return source_of(each)[1].named(each)
    except HeinzelError:
        return ""


def _literal(value: object) -> str:
    return (
        "yes" if value is True else "no" if value is False else f"{value:g}" if isinstance(value, float) else str(value)
    )


def compared(each: Comparison, names: Mapping[str, str]) -> str:
    """One comparison as the expression shows it, “degrees at home less 0, back 2”; without its place no value."""
    if each.at is not None and each.at not in {HERE, WORKSPACE, *names}:
        return asked(each, names)
    if each.way == "changes":
        return f"{asked(each, names)} changes"
    value = " or ".join(each.value) if isinstance(each.value, tuple) else _literal(each.value)
    beside = [
        f" {each.unit}" if each.unit else "",
        f", back {_literal(each.back)}" if each.back is not None else "",
        f", within {each.within} min" if each.within is not None else "",
        f", looked at every {each.every} min" if each.every is not None else "",
    ]
    return f"{asked(each, names)} {each.way.replace('_', ' ')} {value}{''.join(beside)}"


@dataclass(frozen=True, slots=True)
class Line:
    """One line of the expression."""

    depth: int
    text: str
    part: int | None = None
    """Which comparison stands in it, by its number; None for a bracket."""


def notation(rule: Rule, names: Mapping[str, str]) -> list[Line]:
    """The expression with one comparison a line, brackets on lines of their own: the same wherever hz shows it."""
    lines, number = list[Line](), iter(range(len(rule.comparisons)))

    def add(part: Part, depth: int, front: str) -> None:
        if isinstance(part, Comparison):
            lines.append(Line(depth, f"{front}{compared(part, names)}", next(number)))
        elif part.how == "not" and isinstance(part.parts[0], Comparison):
            add(part.parts[0], depth, f"{front}NOT ")
        else:
            lines.append(Line(depth, f"{front}{'NOT ' if part.how == 'not' else ''}("))
            within(part.parts[0] if part.how == "not" else part, depth + 1)
            lines.append(Line(depth, ")"))

    def within(part: Part, depth: int) -> None:
        if isinstance(part, Comparison) or part.how == "not":
            add(part, depth, "")
            return
        for at, each in enumerate(part.parts):
            add(each, depth, {"all": "AND ", "any": "OR "}[part.how] if at else "")

    within(rule.tree, 0)
    return lines


WAKES: Final = {
    "true": "Runs when this becomes true:",
    "false": "Runs when this stops being true:",
    "both": "Runs when this becomes true and when it stops being true:",
}


def of_others(lines: Sequence[str]) -> str:
    """Values and names that somebody else may have written, in the frame of foreign data."""
    return framed("\n".join(lines), "values")


__all__ = ["WAKES", "Line", "asked", "clause", "compared", "in_words", "notation", "of_others", "place_words"]
