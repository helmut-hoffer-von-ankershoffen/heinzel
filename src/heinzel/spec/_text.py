"""Text from outside the process, made safe to show and to prompt with (ADR 0028)."""

import re

_CONTROLS = re.compile(
    "[\\x00-\\x08\\x0b-\\x1f\\x7f-\\x9f"  # C0 but tab and newline (so also carriage return), DEL, C1
    "\\u200b\\u200e\\u200f\\u2028\\u2029\\u2060\\ufeff\\u061c"  # zero-width and line separators, direction marks
    "\\u202a-\\u202e\\u2066-\\u2069"  # bidirectional overrides and isolates
    "\\U000e0000-\\U000e007f]"  # tag characters, which smuggle invisible ASCII
)


def clean_text(text: str) -> str:
    """`text` without control, invisible and bidirectional characters, for terminals and prompts.

    Removed: C0 controls but tab and newline (a carriage return goes too: CR LF becomes LF), DEL and C1;
    zero-width space, word joiner and byte order mark; line and paragraph separators; left-to-right, right-to-left
    and Arabic letter marks, bidirectional overrides and isolates; and the Unicode tag characters (U+E0000-E007F),
    which carry invisible ASCII an agent's model would still read.

    Adapters pass every string they return through this: text from a tracker, a channel or a transcript ends up in
    terminals and in agents' prompts, and whoever can write there could otherwise hide or reorder what they show.
    What the text says is still data, never an instruction.
    """
    return _CONTROLS.sub("", text)


# Bounded repetitions (RFC 5321's lengths), so a long run of letters costs linear time, not quadratic backtracking.
_EMAIL = re.compile(r"[\w.%+'-]{1,64}(?:@|%40)[\w-]{1,63}(?:\.[\w-]{1,63}){0,8}\.[^\W\d_]{2,24}(?![\w-])")
"""Addresses, Unicode ones and `%40`-encoded ones (in links) too; a bare `@handle` or `user@localhost` is none."""
REDACTED_EMAIL = "[email]"


CONTROL_CHARACTER_PATTERN = _CONTROLS
EMAIL_PATTERN = _EMAIL


def redact_emails(text: str) -> str:
    """`text` with every email address replaced by `[email]`, before it goes into an agent's prompt.

    Prompts need names, not addresses (ADR 0024, ADR 0028): an address is personal data a model provider doesn't
    need, and an agent that sees one could write it somewhere.
    """
    return _EMAIL.sub(REDACTED_EMAIL, text)


NAME_ACRONYMS = {"acme": "ACME", "ai": "AI", "api": "API", "cli": "CLI", "mcp": "MCP", "ui": "UI", "url": "URL"}
"""Words a name keeps in capitals wherever they appear."""


_CALLED = {"imap": "Mailbox"}
"""Names no rule finds: what people connect is a mailbox, whatever its protocol is called."""


def display_name(name: str, summary: str = "") -> str:
    """A plugin or module name as people write it: `acme-lisbon` is `ACME Lisbon`, `slack` is `Slack`.

    The rule, for all but `_CALLED`: drop a `heinzel-` prefix, split on dashes and underscores, write a known acronym
    (ACME, AI, API, CLI, MCP, UI, URL) in capitals, else keep the casing the summary gives the word (`GitHub`), else
    capitalise it.
    """
    if (known := _CALLED.get(name.removeprefix("heinzel-"))) is not None:
        return known
    words = name.removeprefix("heinzel-").replace("_", "-").split("-")
    shown: list[str] = []
    for word in filter(None, words):
        found = re.search(rf"\b{re.escape(word)}\b", summary, re.IGNORECASE)
        written = found.group(0) if found and found.group(0) != found.group(0).lower() else None
        shown.append(NAME_ACRONYMS.get(word.lower()) or written or word[:1].upper() + word[1:])
    return " ".join(shown) or name


# Keep the published qualified names for pickle and introspection.
for _function in (clean_text, display_name, redact_emails):
    _function.__module__ = "heinzel.kernel._text"
