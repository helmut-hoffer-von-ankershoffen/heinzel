"""The words of a skill: its SKILL.md in the open form, its name, and what it asks for (ADR 0237).

The form is that of agentskills.io: a head in YAML with `name` and `description`, then plain steps in Markdown. hz reads
heads that other programs wrote, with keys it doesn't know, and keeps them; nothing in a head changes what a Heinzel may
do. From 0.9.99rc88 on, an hz whose files are replaced beneath it may hold an older one of this file in memory (ADR
0180).
"""

import re
import unicodedata
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import PurePosixPath
from typing import Any, Final, cast, get_args

import yaml

from heinzel import HeinzelError
from heinzel.modules.heinzel._skill_models import SkillNeed
from heinzel.services.ai._skill_runtime import hint
from heinzel.spec._skill_declarations import (
    MAX_DESCRIPTION,
    MAX_FRONTMATTER,
    MAX_NAME,
    MAX_SKILL_FILE,
    RESERVED_PREFIXES,
    SKILL_FILE,
    SKILL_NAME,
)
from heinzel.spec._unseen import without_unseen

_FENCE: Final = "---"
_NEEDS: Final = "heinzel-needs"
"""The key under `metadata`, where the open form has room for what one program adds."""
_ASKS: Final[tuple[tuple[str, SkillNeed], ...]] = (
    (r"\bBash\b", "commands"),
    (r"\bWeb(?:Fetch|Search)\b", "web"),
    (r"\bmcp__", "places"),
    (r"\b(?:Read|Write|Edit|Glob|Grep|NotebookEdit)\b", "files"),
)
"""Tools as Claude's skills name them in `allowed-tools`, and what they are called here."""
_PROGRAMS: Final = frozenset({".py", ".sh", ".js", ".mjs", ".ts", ".rb", ".pl"})
_LETTERS: Final = str.maketrans({"ä": "ae", "ö": "oe", "ü": "ue", "ß": "ss", "æ": "ae", "ø": "o", "å": "a"})
_KEY: Final = re.compile(r"([A-Za-z][A-Za-z0-9_-]*):(?:[ \t]+(.*)|)$")


class _NoAlias(yaml.SafeLoader):
    """Plain values only: an alias can grow without end."""

    def compose_node(self, parent: yaml.nodes.Node | None, index: int) -> yaml.nodes.Node | None:
        if self.check_event(yaml.events.AliasEvent):
            msg = "an alias"
            raise yaml.YAMLError(msg)
        return super().compose_node(parent, index)


@dataclass(frozen=True, slots=True)
class SkillText:
    """A SKILL.md, taken apart."""

    description: str
    body: str
    head: dict[str, Any] = field(default_factory=dict[str, Any])
    """Everything else in its head, as it stands."""
    name: str = ""
    """What it calls itself there."""

    def shown(self) -> dict[str, str]:
        """The rest of the head as text."""
        said = dict(self.head)
        if isinstance(more := said.pop("metadata", None), dict):  # what hz wrote there is said in words of its own
            more = {key: value for key, value in cast("dict[str, Any]", more).items() if key != _NEEDS}
        rest = said | ({"metadata": more} if more else {})
        return {key: hint(value) or str(value) for key, value in rest.items()}

    def needs(self, files: Sequence[str]) -> list[SkillNeed]:
        """What it asks for: by its head, and commands for a program beside it."""
        return needs_in(self.head, files)


def needs_in(head: Mapping[str, Any], files: Sequence[str]) -> list[SkillNeed]:
    """What a head and the files beside it ask for, each once."""
    known = cast("tuple[SkillNeed, ...]", get_args(SkillNeed))
    more = head.get("metadata")
    said = str(cast("dict[str, Any]", more).get(_NEEDS, "")).split() if isinstance(more, dict) else []
    tools = hint(head.get("allowed-tools")) or ""
    found = {need for pattern, need in _ASKS if re.search(pattern, tools)} | set(said)
    if any(PurePosixPath(path).suffix.lower() in _PROGRAMS for path in files):
        found.add("commands")
    return [need for need in known if need in found]


def with_needs(head: Mapping[str, Any], needs: Sequence[str]) -> dict[str, Any]:
    """The head, saying what the skill asks for."""
    more = head.get("metadata")
    there = cast("dict[str, Any]", more) if isinstance(more, dict) else dict[str, Any]()
    kept = {key: value for key, value in there.items() if key != _NEEDS}
    kept |= {_NEEDS: " ".join(needs)} if needs else {}
    rest = {key: value for key, value in head.items() if key != "metadata"}
    return rest | ({"metadata": kept} if kept else {})


def taken_apart(text: str) -> SkillText:
    """A SKILL.md as somebody wrote it.

    Raises:
        HeinzelError: If it says not what it is for, or is too long.
    """
    text = text.removeprefix("\ufeff").replace("\r\n", "\n")
    if len(text.encode(errors="replace")) > MAX_SKILL_FILE:
        msg = f"Its {SKILL_FILE} is longer than {MAX_SKILL_FILE // 1024} KB"
        raise HeinzelError(msg)
    if not text.startswith(f"{_FENCE}\n") or (end := f"{text}\n".find(f"\n{_FENCE}\n", len(_FENCE))) < 0:
        msg = f"Its {SKILL_FILE} has no head with `name` and `description` between two lines of ---"
        raise HeinzelError(msg)
    head = _fields(text[len(_FENCE) + 1 : end])
    about = head.pop("description", None)
    name = head.pop("name", None)
    description = " ".join(str(about).split()) if isinstance(about, str) else ""
    if not description:
        msg = f"The head of its {SKILL_FILE} has no `description`, so nobody could tell when to use it"
        raise HeinzelError(msg)
    if len(description) > MAX_DESCRIPTION:
        msg = f"Its description is longer than {MAX_DESCRIPTION} letters"
        raise HeinzelError(msg)
    return SkillText(description, text[end + len(_FENCE) + 2 :].strip("\n"), head, str(name or ""))


def _fields(head: str) -> dict[str, Any]:
    """The values of a head.

    Raises:
        HeinzelError: If it is too long or no list of names and values.
    """
    if len(head.encode(errors="replace")) > MAX_FRONTMATTER:
        msg = f"The head of its {SKILL_FILE} is longer than {MAX_FRONTMATTER // 1024} KB"
        raise HeinzelError(msg)
    try:
        read: object = yaml.load(head, Loader=_NoAlias)  # noqa: S506 - a SafeLoader that allows less
    except (yaml.YAMLError, ValueError, RecursionError):
        read = _by_lines(head)  # many heads hold a bare colon in the description, which YAML takes for a key
    if not isinstance(read, dict):
        msg = f"The head of its {SKILL_FILE} can't be read"
        raise HeinzelError(msg)
    return {str(key): value for key, value in cast("dict[object, object]", read).items()}


def _by_lines(head: str) -> dict[str, str]:
    """A head read as names and texts, one on each line; what is set in goes on with the line before."""
    found, last = dict[str, str](), ""
    for line in head.split("\n"):
        if key := _KEY.match(line):
            last = key[1]
            found[last] = (key[2] or "").strip().strip("\"'")
        elif last and line.strip():
            found[last] = f"{found[last].removeprefix('>').removeprefix('|')} {line.strip()}".strip()
    return found


def as_file(name: str, text: SkillText) -> str:
    """The whole SKILL.md."""
    fields = {"name": name, "description": text.description, **text.head}
    head = yaml.safe_dump(fields, sort_keys=False, allow_unicode=True, width=100_000).strip("\n")
    return f"{_FENCE}\n{head}\n{_FENCE}\n\n{text.body.strip(chr(10))}\n"


def cleaned(text: str) -> str:
    """A text as a person can see all of it."""
    return cast("str", without_unseen(text.replace("\r\n", "\n")))


def name_for(said: str) -> str:
    """The name of a skill out of what somebody called it: `Prüfe die Läufe` is `pruefe-die-laeufe`.

    Raises:
        HeinzelError: If there is no letter in it.
    """
    plain = unicodedata.normalize("NFKD", said.strip().casefold().translate(_LETTERS))
    plain = "".join(each for each in plain if not unicodedata.combining(each))
    name = re.sub(r"[^a-z0-9]+", "-", plain).strip("-")
    if name.startswith(RESERVED_PREFIXES):
        name = f"own-{name}"  # these beginnings are of hz's own skills
    if name[:1].isdigit():
        name = f"the-{name}"
    name = name[:MAX_NAME].rstrip("-")
    if not re.fullmatch(SKILL_NAME, name):
        msg = "Give the skill a name with letters in it, such as water-the-plants"
        raise HeinzelError(msg)
    return name


def title_of(name: str) -> str:
    """The name as people write it: `water-the-plants` is “Water the plants”."""
    words = name.replace("-", " ")
    return words[:1].upper() + words[1:]


__all__ = [
    "SkillText",
    "as_file",
    "cleaned",
    "name_for",
    "needs_in",
    "taken_apart",
    "title_of",
    "with_needs",
]
