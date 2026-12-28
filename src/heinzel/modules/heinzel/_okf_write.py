"""Writing in a bundle of the Open Knowledge Format without touching what one did not mean to change (ADR 0218).

A key that is changed gets its new value where it stands; every other line of the head stays letter for letter, whether
hz knows what it says or not. A list gets one more entry below the heading it belongs to, a log one more line below the
day. hz writes each value as JSON, which YAML reads alike: no title turns into a number or a date.

Pure functions; what they give back is written by `Places`, with a version and an Undo. A file of its own, which no
published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._okf_head",
    "heinzel.modules.heinzel._okf_links",
]

import json
import re
from collections.abc import Mapping, Sequence
from datetime import UTC, date, datetime
from typing import Final

import yaml
from pydantic import JsonValue

from heinzel import HeinzelError, __version__
from heinzel.modules.heinzel._okf_head import FENCE, VERSION, listed, moment_of, parts_of, taken_apart
from heinzel.modules.heinzel._okf_links import heading, leads, links_in, way_to, without_code

BY_HZ: Final = f"heinzel/{__version__}"
"""What hz's own text is `by`: a program, never a person, whoever asked for it."""
_SIMPLE: Final = re.compile(r"[A-Za-z][A-Za-z0-9_-]*")
_NOT_IN_YAML: Final = re.compile(r"[\x7f-\x9f\u2028\u2029\ufeff\ufffe\uffff]")
_ENTRY: Final = re.compile(r"\s*[*+-]\s")
_SIGNS: Final = re.compile(r"([\\\[\]<>*_`])")
_LONGEST: Final = 200
_DAY: Final = 2
"""The days of a log are headings of the second level."""


def moment(at: datetime | None = None) -> str:
    """A moment as the format writes it."""
    return (at or datetime.now(UTC)).astimezone(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


def line_of(key: str, value: JsonValue) -> str:
    """A key with its value in one line."""
    name = key if _SIMPLE.fullmatch(key) else json.dumps(key, ensure_ascii=False)
    said = _NOT_IN_YAML.sub(lambda sign: f"\\u{ord(sign[0]):04x}", json.dumps(value, ensure_ascii=False))
    return f"{name}: {said}"


def new_file(fields: Mapping[str, JsonValue], text: str) -> str:
    """A whole file; a key without a value is left out."""
    lines = [line_of(key, value) for key, value in fields.items() if value not in (None, "", [], {})]
    return "\n".join([FENCE, *lines, FENCE, "", text.strip("\n"), ""])


def with_head(raw: str, changes: Mapping[str, JsonValue]) -> str:
    """The file with these keys of its head changed, None taking one out, and every other letter as it was.

    Raises:
        HeinzelError: If its head can't be read, or not changed line by line without another key saying something else.
    """
    ending = "\r\n" if raw.partition("\n")[0].endswith("\r") else "\n"
    if (parts := parts_of(raw)) is None:
        lines = [line_of(key, value) for key, value in changes.items() if value is not None]
        return ending.join([FENCE, *lines, FENCE, "", raw])
    first, last, _ = parts
    before = taken_apart(raw).fields
    if before is None:
        msg = "The head of this file can't be read, so hz changes nothing in it"
        raise HeinzelError(msg)
    lines = raw[first:last].splitlines(keepends=True)
    places = _places("".join(lines), len(lines))
    left = dict(changes)
    for key, (begin, end) in sorted(places.items(), key=lambda each: -each[1][0]):
        if key in left:
            value = left.pop(key)
            lines[begin:end] = [] if value is None else [line_of(key, value) + ending]
    if lines and not lines[-1].endswith("\n"):
        lines[-1] += ending
    lines += [line_of(key, value) + ending for key, value in left.items() if value is not None]
    changed = f"{raw[:first]}{''.join(lines)}{raw[last:]}"
    after = taken_apart(changed).fields
    if after is None or any(after.get(key) != value for key, value in before.items() if key not in changes):
        msg = "Another key in the head of this file repeats what was to be changed, so hz leaves it as it is"
        raise HeinzelError(msg)
    return changed


def _places(head: str, count: int) -> dict[str, tuple[int, int]]:
    """In which lines each key of a head stands with its value, from the first one to the one behind the last.

    Raises:
        HeinzelError: If several stand in one line, so that one can't be changed alone.
    """
    if not head.strip():
        return {}
    root = yaml.compose(head, yaml.SafeLoader)
    if root is None:  # nothing but remarks
        return {}
    if not isinstance(root, yaml.MappingNode) or root.flow_style:
        msg = "The head of this file stands in one line, so hz can't change one key alone and leaves it as it is"
        raise HeinzelError(msg)
    begins = [(str(key.value), key.start_mark.line) for key, _ in root.value]
    lines, found = head.splitlines(), dict[str, tuple[int, int]]()
    for number, (key, begin) in enumerate(begins):
        end = begins[number + 1][1] if number + 1 < len(begins) else count
        while end > begin + 1 and (not lines[end - 1].strip() or lines[end - 1].startswith("#")):
            end -= 1  # a remark in front of the next key belongs to that one
        found[key] = begin, end
    return found


def older_checks(fields: Mapping[str, JsonValue], at: str) -> dict[str, JsonValue]:
    """What to change in `verified` once the text is another one, made `at`; empty if nothing.

    An earlier check stays as what was. One that says it is from then or later was of another text and would count for
    this one, so it goes.
    """
    checks, begin = listed(fields.get("verified")), moment_of(at)

    def counts(event: JsonValue) -> bool:
        when = moment_of(str(event.get("at") or "")) if isinstance(event, dict) else None
        return when is not None and (begin is None or when >= begin)

    kept = [each for each in checks if not counts(each)]
    return {} if len(kept) == len(checks) else {"verified": kept or None}


def with_text(raw: str, text: str) -> str:
    """The file with another text below its head."""
    parts = parts_of(raw)
    ending = "\r\n" if raw.partition("\n")[0].endswith("\r") else "\n"
    said = ending.join(text.replace("\r\n", "\n").strip("\n").split("\n"))
    return f"{raw[: parts[2]] if parts else ''}{ending if parts else ''}{said}{ending}"


# Lists and logs -------------------------------------------------------------------------------------------------------


def in_a_line(said: str) -> str:
    """Words for the line of a list: in one line, not too long, and no sign in them does anything."""
    said = " ".join(said.split())
    if len(said) > _LONGEST:
        said = f"{said[:_LONGEST].rpartition(' ')[0] or said[:_LONGEST]} …"
    return _SIGNS.sub(r"\\\1", said)


def entry(title: str, path: str, says: str, folder: str = "") -> str:
    """One line of a list in `folder`."""
    about = f" - {in_a_line(says)}" if says.strip() else ""
    return f"* [{in_a_line(title)}]({way_to(path, folder)}){about}"


def new_index(title: str, says: str) -> str:
    """The first list of a new bundle, with what it says about itself and no entry yet."""
    return new_file({"okf_version": VERSION, "title": title, "description": says}, "")


def with_entry(  # noqa: PLR0913 - an entry, and where it stands
    raw: str, folder: str, path: str, line: str, *, before: str = "", section: str = ""
) -> str:
    """The list of `folder` with an entry for `path`, below the heading `section` or one like it.

    An entry somebody wrote stays; only one that is `before`, as hz wrote it, becomes the new `line`.
    """
    lines = raw.split("\n")
    body = parts_of(raw)
    first = raw.count("\n", 0, body[2]) if body else 0
    for link in links_in("\n".join(lines[first:])):
        there = leads(link.target, folder)
        if there.kind == "inside" and there.path == path:
            at = first + link.line
            if before and lines[at].rstrip() == before:
                lines[at] = line
            return "\n".join(lines)
    bare = [""] * first + without_code("\n".join(lines[first:])).split("\n")
    alike = {section.casefold(), f"{section.casefold()}s"}
    begin = next((n for n, each in enumerate(bare) if (is_ := heading(each)) and is_[1].casefold() in alike), None)
    if begin is None:
        return f"{raw.rstrip()}\n\n# {in_a_line(section)}\n\n{line}\n"
    end = next((n for n in range(begin + 1, len(lines)) if heading(bare[n])), len(lines))
    last = next((n for n in range(end - 1, begin, -1) if lines[n].strip()), begin)
    lines[last + 1 : last + 1] = [line] if last > begin and _ENTRY.match(lines[last]) else ["", line]
    if last + 1 + 1 < len(lines) and heading(lines[last + 2]):
        lines.insert(last + 2, "")
    return "\n".join(lines).rstrip("\n") + "\n"


def with_log(raw: str, day: date, said: Sequence[str]) -> str:
    """The log with these lines at the end of what is said of `day`; the newest day stands first."""
    if not raw.strip():
        raw = "# Log\n"
    lines, news = raw.rstrip("\n").split("\n"), [f"* {each}" for each in said]
    bare = without_code(raw).split("\n")
    days = [(n, is_[1]) for n, each in enumerate(bare) if (is_ := heading(each)) and is_[0] == _DAY]
    if days and days[0][1] == str(day):
        end = days[1][0] if len(days) > 1 else len(lines)
        last = next(n for n in range(end - 1, days[0][0] - 1, -1) if lines[n].strip())
        lines[last + 1 : last + 1] = news if last > days[0][0] else ["", *news]
    elif days:
        lines[days[0][0] : days[0][0]] = [f"## {day}", "", *news, ""]
    else:
        lines += ["", f"## {day}", "", *news]
    return "\n".join(lines) + "\n"


__all__ = [
    "BY_HZ",
    "entry",
    "in_a_line",
    "line_of",
    "moment",
    "new_file",
    "new_index",
    "older_checks",
    "with_entry",
    "with_head",
    "with_log",
    "with_text",
]
