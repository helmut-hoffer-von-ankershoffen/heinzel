"""Bounded self-channel text validation (ADR 0160)."""

import re
from collections.abc import Callable, Sequence

from heinzel.spec._errors import HeinzelError

_AT = "@\ufe6b"
"""The at sign and its small look-alike, which a chat that NFKC-normalises reads as `@`."""
_BROADCAST = re.compile(
    rf"(?<![\w{_AT}])[{_AT}]+(here|channel|everyone|all|room)\b|(?<=\w)[{_AT}]{{2,}}(here|channel|everyone|all|room)\b",
    re.IGNORECASE,
)
"""A broadcast written out, such as `@here`, `@@here` or `a@@here`: chats that turn typed names into pings would
page everyone. One `@` after a word character (`ann@here.com`) is an e-mail address and stays. Each alternative starts
only at the first at sign of a run, so the pass stays linear."""
_JOINED_AT = re.compile(rf"([{_AT}])[\u200c\u200d\u00ad]+")
"""An at sign followed by joiners or soft hyphens, which a chat may drop to read `@here`; joiners in emoji stay."""
_ESCAPED = re.compile(r"<[@!#]([^<>\s|]*)(?:\|([^<>]*))?>")
"""An innermost mention in angle brackets, such as `<!here>` or `<@U123>`, with an optional `|label`, of any length."""
_TAGGED = re.compile(r"<at\b[^<>]*>([^<>]*)</at>", re.IGNORECASE)
"""An innermost mention tag around a name, of any length."""
_OPENER = re.compile(r"<[@!#]|</?at\b[^<>]*>?", re.IGNORECASE)
"""What is left of mention syntax once the whole mentions are gone: an opening token that a chat could still read."""
_MENTION_DEPTH = 4
"""How many levels of nested mentions become readable names; deeper ones only lose their opening tokens."""


def self_text(text: str, *, limit: int, clean_text: Callable[[str], str], inert_mentions: Callable[[str], str]) -> str:
    """`text` as hz sends it: cleaned of control and invisible characters, at most `limit` characters.

    Raises:
        HeinzelError: If nothing is left to send.
    """
    cleaned = clean_text(text).strip()
    if len(cleaned) > limit:  # cut before mentions are made inert, which never lengthens, so it stays linear
        cleaned = cleaned[: limit - 1].rstrip() + "…"
    cleaned = inert_mentions(cleaned).strip()
    if not cleaned:
        msg = "A self message needs text."
        raise HeinzelError(msg)
    return cleaned


def self_context(
    context: str | None, *, limit: int, clean_text: Callable[[str], str], inert_mentions: Callable[[str], str]
) -> str | None:
    """A context label on one line, at most `SELF_CONTEXT_LENGTH` characters; None when empty."""
    if context is None:
        return None
    line = " ".join(clean_text(context).split())[:limit]
    return inert_mentions(line).strip() or None


def self_options(
    options: Sequence[str],
    *,
    count: int,
    length: int,
    clean_text: Callable[[str], str],
    inert_mentions: Callable[[str], str],
) -> tuple[str, ...]:
    """The options as offered: each on one line, distinct, non-empty, short, at most `SELF_OPTIONS`.

    Raises:
        HeinzelError: If there are too many, or one is empty, too long or repeated.
    """
    if isinstance(options, str):
        msg = "Options are a list of labels, not one string."
        raise HeinzelError(msg)
    if len(options) > count:
        msg = f"A question offers at most {count} options."
        raise HeinzelError(msg)
    labels = tuple(" ".join(clean_text(option).split()) for option in options)
    # Bounded before mentions are made inert, which never lengthens a label.
    too_long = any(len(label) > length for label in labels)
    offered = tuple(inert_mentions(label).strip() for label in labels)
    if too_long or not all(offered) or len(set(offered)) != len(offered):
        msg = f"Each option is a distinct label of 1 to {length} characters."
        raise HeinzelError(msg)
    return offered


def inert_mentions(text: str, *, inert_at: str) -> str:
    """`text` with mention syntax made inert, so even an adapter that doesn't neutralise it pings nobody.

    A broadcast such as `@here`, a mention in angle brackets such as `<!channel>` or `<@U123>`, and a mention tag
    around a name all become the name after a full-width at sign (`inert_at`): the reader still sees who was meant.
    Nested mentions are undone from the inside out, and an opening token left over after that (one that never
    closes) is made inert too, so no length or nesting gets one through.
    """

    def escaped(match: re.Match[str]) -> str:
        label = (match.group(2) or "").strip().lstrip("@" + inert_at)
        return inert_at + (label or match.group(1).split("^")[-1].lstrip("&"))

    def tagged(match: re.Match[str]) -> str:
        return inert_at + match.group(1).strip().lstrip("@" + inert_at)

    for _ in range(_MENTION_DEPTH):  # readable names for a few levels; the opener pass below catches any deeper
        undone = _ESCAPED.sub(escaped, _TAGGED.sub(tagged, text))
        if undone == text:
            break
        text = undone
    text = _OPENER.sub(inert_at, _JOINED_AT.sub(r"\1", text))
    return _BROADCAST.sub(lambda match: inert_at + (match.group(1) or match.group(2)), text)
