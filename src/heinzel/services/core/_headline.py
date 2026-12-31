"""What doctor found, in plain words for the card on Today and the notice (bead shsrv).

"4 checks need attention" told nobody which, how serious or whose job it is. So this picks the most important finding,
says what is wrong and who does something about it, then how many more there are. A check says it best itself (`cause`,
`remedy`, `by_itself`); of one that doesn't, only a sentence that needs no knowledge of programs is repeated.
"""

import re
from collections.abc import Mapping, Sequence
from collections.abc import Set as AbstractSet

from pydantic import Field

from heinzel.spec._health import Check, Status
from heinzel.spec._model import BaseModel

WRONG, THEN = 80, 56
"""Characters of a sentence taken from a check's `detail` and `fix`: with more, a card on a phone cuts words off."""
UNANSWERED = "A health check did not answer in time"
"""The cause of the finding that stands in for a check that did not answer (`_health_runs`)."""
STOPPED = ("system.daemon", "daemon")
"""The finding, by module and check, that the background service doesn't run: with it stop all jobs and reminders."""
_TECHNICAL = re.compile(r"[`_@\\{}\[\]<>=|$~/]|--|::|\bhz\b|\w(?:Error|Exception)\b")
"""A command, path, address, setting, account or name from a program."""
_OWNER = re.compile(r"^[a-z_]+(?:\.[a-z_]+)+: ")
"""The module some checks carry in front of their name."""


class Headline(BaseModel):
    """The most important finding, for a person who is no programmer."""

    title: str = Field(description="What is wrong, in plain words.")
    detail: str = Field(description="Who does something about it and what, then how many more findings there are.")
    next_step: str | None = Field(default=None, description="Who acts and what they do, as a sentence on its own.")
    calm: bool = Field(
        default=False, description="Whether Heinzel mends all of it by itself and nothing is down: no cause for alarm."
    )
    fresh: bool = Field(
        default=False,
        description="Whether hz saw all of it for the first time less than a minute ago: it may pass by itself, so "
        "Today waits.",
    )
    sign_in: str | None = Field(
        default=None,
        description="The connector whose sign-in mends this finding, when hz can run it: a head shows its button.",
    )


def headline(
    checks: Mapping[str, Sequence[Check]], *, leaves: bool = False, sign_ins: AbstractSet[str] = frozenset()
) -> Headline | None:
    """The headline of these checks by module; None when all of them are up.

    What is down comes before what is degraded, then what the person must act on before what Heinzel mends by itself,
    then a stopped background service, then the modules by name and each one's checks in their order. A check that did
    not answer in time comes after all of them: nobody knows whether anything is wrong there.

    `leaves`: the words leave this computer, for a phone or a chat. A `detail` or `fix` may name a person or an account
    in words that look plain, so only what a check says for this place (`cause`, `remedy`, `by_itself`) goes along.
    `sign_ins`: the connectors whose sign-in hz runs itself; a finding that one of them mends names it.
    """
    found = [(module, check) for module in sorted(checks) for check in checks[module] if check.status is not Status.UP]
    if not found:
        return None
    owner, first = min(found, key=_rank)
    ended = signed_out(first)
    next_step = _then(first, leaves=leaves)
    if ended and owner in sign_ins and not getattr(first, "remedy", None):
        next_step = "Sign in again, right here."
    then = next_step
    if more := len(found) - 1:
        then += f" {more} more there." if "Doctor" in then else f" {more} more in Doctor."
    calm = all(check.status is not Status.DOWN and _by_itself(check) is not None for _, check in found)
    title = _wrong(first, leaves=leaves, about=owner.rpartition(".")[2] if ended else None)
    return Headline(
        title=title, detail=then, next_step=next_step, calm=calm, sign_in=owner if ended and owner in sign_ins else None
    )


def signed_out(check: Check) -> bool:
    """Whether what `check` found is a sign-in that is missing or ended."""
    action, login = getattr(check, "action", None), getattr(check, "login", None)
    if action is not None:
        return bool(action.kind == "sign-in")
    return check.status is not Status.UP and login is not None and login.signed_in is False


def _rank(found: tuple[str, Check]) -> tuple[bool, bool, bool, bool]:
    module, check = found
    return (
        check.cause == UNANSWERED,
        check.status is not Status.DOWN,
        _by_itself(check) is not None,
        (module, check.name) != STOPPED,
    )


def _by_itself(check: Check) -> str | None:
    # A check of the hz that ran before an update replaced its files has no such field.
    return getattr(check, "by_itself", None)


def _wrong(check: Check, *, leaves: bool, about: str | None = None) -> str:
    """What is wrong: the check's own words, else its detail if anybody can read it, else what it is about.

    `about`: the connector whose sign-in ended. Its check is named after a program, which tells nobody anything.
    """
    if check.cause:
        return check.cause
    if about and (leaves or not _plain(check.detail, WRONG)):
        return f"Heinzel is not signed in to {about.replace('-', ' ').capitalize()}"
    name = _OWNER.sub("", check.name)
    if leaves or not (said := _plain(check.detail, WRONG)):
        return f"Heinzel found a problem with {name}"
    return said if said[0].isupper() and " " in said else f"{name}: {said}"


def _then(check: Check, *, leaves: bool) -> str:
    """Who acts: Heinzel by itself, or the person, whom Doctor shows what the words here can't."""
    if said := _by_itself(check) or getattr(check, "remedy", None):
        return f"{said}."
    fix = "" if leaves else _plain(check.fix, THEN)
    if fix and fix[0].isupper() and " " in fix:  # a command begins with a small letter
        return f"{fix}."
    return "Doctor shows how to fix it." if check.fix else "Doctor shows what it found."


def _plain(text: str, longest: int) -> str:
    """The first sentence of `text`, without its full stop; empty if it is long or needs knowledge of programs."""
    first = re.split(r"(?<=[.!?;])\s", " ".join(text.split()), maxsplit=1)[0].rstrip(".;: ")
    return "" if len(first) > longest or _TECHNICAL.search(first) else first


__all__ = ["STOPPED", "UNANSWERED", "Headline", "headline", "signed_out"]
