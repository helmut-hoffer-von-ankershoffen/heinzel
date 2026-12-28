"""Keys, tokens and sign-ins are never shown in what a person looks back on (ADR 0242).

What went into a call and what came back is a copy of the turn, and a command prints what it likes. So whatever looks
like a key is taken out before it is cut, searched or sent: by its name (`password: …`, `--token …`), by its place
(`Authorization: …`, `https://name:password@…`) or by its look, as the well-known kinds and any long run that mixes
letters and numbers. Rather one word too many than one key.

A file of its own, which no published hz has loaded (ADR 0180).
"""

import re
from itertools import pairwise
from typing import Final

from pydantic import JsonValue

HIDDEN: Final = "[hidden]"
_BROKEN: Final = r"(?<=\\[nrt])"
"""Behind a line break or a tab as JSON writes it: a sign and a letter, with which no word begins."""
_WORD: Final = rf"(?:\b|{_BROKEN})"
"""Where a word begins, in plain text and in JSON."""
_FREE: Final = rf"(?:(?<!\S)|{_BROKEN})"
"""Where an option of a command may begin."""
_LONG: Final = (
    r"pass(?:word|wd|code|phrase)|passwort|kennwort|secret|token|credentials?|authorization"
    r"|(?:api|access|private|session|secret|encryption|auth)[ _-]?key"
)
"""These count wherever they end a name, as in `accessToken`; `tokens` and `keyboard` are none."""
_SHORT: Final = rf"(?:(?<![a-z])|{_BROKEN})(?:pass|pwd|pin|puk|otp|cookie|sig|signature|auth[ _-]?header)"
_NAME: Final = rf"(?:(?:{_LONG})|{_SHORT})(?![a-z])"
_NAMED: Final = re.compile(rf"(?i:{_NAME})|^[A-Z0-9_]*_KEY$")
"""A field whose value is one."""
_VALUE: Final = r"""(?:\\+["'][^"'\\\n]*|"(?:[^"\\\n]|\\.)*"|'(?:[^'\\\n]|\\.)*'|[^\s&"',;<>)}\]]+)"""
_TEXT: Final[tuple[tuple[re.Pattern[str], str], ...]] = (
    (re.compile(r"(?<=://)[^/@\s:]{0,200}:[^/@\s]{1,500}@"), f"{HIDDEN}@"),
    (
        re.compile(
            rf"(?i){_WORD}((?:proxy-)?authorization|(?:set-)?cookie|x-[a-z-]{{0,40}}(?:key|token))"
            r"(\s*[:=]\s*)[^\n\"']+"
        ),
        rf"\1\2{HIDDEN}",
    ),
    (re.compile(rf"(?i){_WORD}(bearer|basic)(\s+)[A-Za-z0-9._~+/=-]{{8,}}"), rf"\1\2{HIDDEN}"),
    (
        re.compile(
            rf"{_WORD}(?:gh[pousr]_|github_pat_|glpat-|xox[abeprs]-|[spr]k[-_]|AKIA|ASIA|AIza|ya29\.|npm_|pypi-|hf_"
            r"|dckr_pat_)[-_.A-Za-z0-9]{12,}"
        ),
        HIDDEN,
    ),
    (re.compile(r"(?i)(?<=hooks\.slack\.com/)(?:services|workflows|triggers)/[^\s\"'<>)]+"), HIDDEN),
    (re.compile(r"(?i)([?&](?:code|access|auth)=)[^\s&#\"'<>)]{6,}"), rf"\1{HIDDEN}"),
    (
        re.compile(rf"({_WORD}(?:mysql|mysqldump|mariadb|sshpass)\b[^\n|;]{{0,60}}?\s-p)(?!\[hidden\])[^\s;|]+"),
        rf"\1{HIDDEN}",
    ),
    (re.compile(rf"(?i)({_WORD}login\s+\S{{1,200}}\s+(?:password|passwd)\s+)\S+"), rf"\1{HIDDEN}"),
    (
        re.compile(
            rf"(?i)((?:(?<![a-z])|{_BROKEN})(?:{_LONG}|(?:wlan-)?schl[üu]ssel)"
            r"\s{1,4}(?:f[üu]r|for|of|von|zu|to)\b"
            rf"(?:\s{{1,4}}[\w.-]{{1,40}}+){{1,4}}+:\s{{0,8}})(?!\[hidden\]){_VALUE}"
        ),
        rf"\1{HIDDEN}",
    ),
    (
        re.compile(
            rf"(?i)({_WORD}(?:wlan|wi-?fi|wifi|netzwerk|network)[ -]?(?:schl[üu]ssel|key)"
            rf"\s{{0,8}}[:=]\s{{0,8}}){_VALUE}"
        ),
        rf"\1{HIDDEN}",
    ),
    (re.compile(rf"(?i)({_WORD}(?:m?tan|sms-code)\b\s{{0,8}}[:=]?\s{{0,8}})\d[\d -]{{2,10}}\d"), rf"\1{HIDDEN}"),
    (
        re.compile(
            rf"(?i){_WORD}\d[\d -]{{2,10}}\d"
            r"(?=\s{1,4}(?:is your|ist (?:dein|ihr|der))\b[^\n]{0,30}\b[a-z-]*(?:code|tan|pin)\b)"
        ),
        HIDDEN,
    ),
    (re.compile(rf"{_WORD}eyJ[A-Za-z0-9_-]{{8,}}\.[A-Za-z0-9_.-]{{8,}}"), HIDDEN),
    (
        re.compile(
            rf"((?:(?i:{_NAME}(?:[_-][a-z0-9]{{1,20}}){{0,3}})|[A-Z0-9]_KEY|[?&]key)\\{{0,3}}[\"']?"
            rf"(?:\s{{0,8}}[:=]{{1,2}}\s{{0,8}}|\s{{1,8}}(?i:is|ist|lautet|was|war)[ :]{{1,4}}))(?!\[hidden\]){_VALUE}"
        ),
        rf"\1{HIDDEN}",
    ),
    (re.compile(rf"(?i)({_FREE}--?[a-z0-9-]{{0,40}}{_NAME}[ =]{{1,4}})(?!-|\[hidden\]){_VALUE}"), rf"\1{HIDDEN}"),
    (re.compile(rf"({_FREE}(?:-u|--user)[ =]+[^\s:]+:)\S+"), rf"\1{HIDDEN}"),
    (
        re.compile(
            r"(?i)((?:verification|sign-?in|log-?in|security|one-time|confirmation|2fa"
            r"|best[äa]tigungs|anmelde|sicherheits|einmal)[ -]?(?:code|kennwort)\D{0,24})\d[\d -]{2,10}\d"
        ),
        rf"\1{HIDDEN}",
    ),
)
_BEGIN: Final = re.compile(r"-----BEGIN[^-\n]{0,60}-----")
_END: Final = re.compile(r"-----END[^-\n]{0,60}(?:-----)?")
_LONGEST_KEY: Final = 20_000
_KEY_LINES: Final = re.compile(
    r"(?:(?:\s|\\[nr])*(?:[A-Za-z0-9+/=]++(?=\s|\\[nr]|\W*\Z)(?![ \t]+\S)"
    r"|(?:Proc-Type|DEK-Info|Version|Comment):[^\n\\]*))*"
)
"""What may follow the first line of a key that has no last one: a log that was cut, or no key at all."""
_BASE64: Final = re.compile(r"(?<![A-Za-z0-9+/=])[A-Za-z0-9+/]{32,}={0,2}(?![A-Za-z0-9+/=])")
"""What may be a key with slashes in it, or a line of one; most often it is a path."""
_CHANGING: Final = 0.4
"""In a key every second sign is of another kind than the one before; in a path or a name few are."""
_RUN: Final = re.compile(r"(?<![A-Za-z0-9+_=-])[A-Za-z0-9+_=-]{32,}")
"""A long run that mixes capitals, small letters and numbers is a key and no word; a checksum is none."""


def _mixed(found: re.Match[str]) -> str:
    run = found[0]
    mixed = any(c.isupper() for c in run) and any(c.islower() for c in run) and any(c.isdigit() for c in run)
    return HIDDEN if mixed else run


def _changing(found: re.Match[str]) -> str:
    kinds = ["0" if c.isdigit() else "A" if c.isupper() else "a" if c.islower() else c for c in found[0].rstrip("=")]
    changes = sum(one != other for one, other in pairwise(kinds))
    return HIDDEN if len(set(kinds) & {"0", "A", "a"}) == 3 and changes >= _CHANGING * len(kinds) else found[0]  # noqa: PLR2004 - all three kinds


def _without_blocks(text: str) -> str:
    """Take out private keys and the like, which stand between two lines of their own."""
    parts, at = list[str](), 0
    while (begins := _BEGIN.search(text, at)) is not None:
        after = text.find("-----BEGIN", begins.end())
        stop = min(begins.end() + _LONGEST_KEY, after if after >= 0 else len(text))
        ends = _END.search(text, begins.end(), stop) or _KEY_LINES.match(text, begins.end(), stop)
        parts += [text[at : begins.start()], HIDDEN]
        at = ends.end() if ends is not None else begins.end()
    return "".join([*parts, text[at:]])


def in_a_key(line: str) -> bool:
    """Whether a line may stand inside a key: nothing but its signs, or a long run of them behind a time or a name."""
    whole = _KEY_LINES.match(line)
    return (whole is not None and whole.end() == len(line)) or _BASE64.search(line) is not None


def hidden(text: str) -> str:
    """`text` without what looks like a key or a sign-in."""
    text = _without_blocks(text)
    for pattern, instead in _TEXT:
        text = pattern.sub(instead, text)
    return _RUN.sub(_mixed, _BASE64.sub(_changing, text))


def hidden_in(value: JsonValue) -> JsonValue:
    """The same for whatever went into a call: also by the name of a field, at any depth."""
    if isinstance(value, dict):
        return {
            key: HIDDEN if _NAMED.search(key) and each not in (None, "", True, False) else hidden_in(each)
            for key, each in value.items()
        }
    if isinstance(value, list):
        return [hidden_in(each) for each in value]
    return hidden(value) if isinstance(value, str) else value


__all__ = ["HIDDEN", "hidden", "hidden_in", "in_a_key"]
