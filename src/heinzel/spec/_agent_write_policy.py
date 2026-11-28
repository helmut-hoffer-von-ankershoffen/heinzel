"""What an agent may do with an operation that changes things: the declared write policy (ADR 0162, amends 0045).

The declarations of `heinzel.kernel.ai._agent_writes`: markers, the caller's shape, budgets, the owner's write log
and the argument digest. The caller's context variable, the write budget's counter and the audit line are services
(`heinzel.services.ai._callers`). Classes keep their published module, so pickles and resident processes of older
releases keep reading them at `heinzel.kernel.ai._agent_writes`.

The file has its own name, not `_agent_writes`, so a process of 0.9.52 or 0.9.53 that holds these classes from
`heinzel.kernel._agent_writes` is not told to load them a second time under that name.
"""

import hashlib
import hmac
import json
import re
import secrets
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from typing import Any, Final, Literal, Protocol, get_args

from heinzel.spec._errors import HeinzelError

_PUBLISHED_MODULE = "heinzel.kernel.ai._agent_writes"

AgentWrites = Literal["direct", "propose", "approve", "never"]
AGENT_WRITES: Final = frozenset(get_args(AgentWrites))
STRICTNESS: Final[dict[str, int]] = {"direct": 0, "propose": 1, "approve": 2, "never": 3}
CEILING: Final = frozenset({"mail", "chat", "calendar"})
"""Capabilities whose writes reach other people: a plugin's operation writing one is at most `approve`."""

CallerKind = Literal["person", "heinzel", "local-agent", "token", "daemon"]
WriteOutcome = Literal["ran", "failed", "proposed", "refused", "over-budget"]


class _Requirement(Protocol):
    """What the policy reads of one requirement of an operation."""

    @property
    def capability(self) -> str: ...

    @property
    def modes(self) -> Iterable[str]: ...


class _Marked(Protocol):
    """What the policy reads of an operation (`heinzel.kernel.OperationLet`)."""

    @property
    def agents(self) -> "AgentWrites | ByArguments | None": ...

    @property
    def requires(self) -> Iterable[_Requirement]: ...


@dataclass(frozen=True, slots=True)
class ByArguments:
    """A marker that depends on the call: `stricter` when `when(arguments)` holds, else `base`."""

    __module__ = _PUBLISHED_MODULE

    base: AgentWrites
    stricter: AgentWrites
    when: Callable[[Mapping[str, Any]], bool]
    reason: str
    """Which calls are stricter, for the reference and the refusal: "when it changes the address"."""

    def __post_init__(self) -> None:
        """Refuse an order that would make the special case the weaker one.

        Raises:
            ValueError: If a value is unknown or `stricter` is not stricter than `base`.
        """
        if self.base not in AGENT_WRITES or self.stricter not in AGENT_WRITES:
            msg = f"An agents= marker is one of {', '.join(sorted(AGENT_WRITES))}"
            raise ValueError(msg)
        if STRICTNESS[self.stricter] <= STRICTNESS[self.base]:
            msg = f"ByArguments needs a stricter case than {self.base!r}; got {self.stricter!r}"
            raise ValueError(msg)


def stricter(first: AgentWrites, second: AgentWrites) -> AgentWrites:
    """The stricter of two markers."""
    return first if STRICTNESS[first] >= STRICTNESS[second] else second


def declared_agent_writes(operation: _Marked) -> frozenset[AgentWrites]:
    """Every value the operation's own marker can give; empty for none (which is treated as `propose`)."""
    marker = operation.agents
    if marker is None:
        return frozenset()
    if isinstance(marker, ByArguments):
        return frozenset({marker.base, marker.stricter})
    return frozenset({marker})


def reaches_people(operation: _Marked) -> bool:
    """Whether the operation writes a capability under the kernel's ceiling: mail, chat or a calendar."""
    return any(r.capability in CEILING and "write" in r.modes for r in operation.requires)


def agent_writes(
    operation: _Marked, arguments: Mapping[str, Any], *, builtin: bool, acknowledged: bool = False
) -> AgentWrites:
    """The policy for one call of a write operation by an agent.

    `builtin` is the module record's own origin, set by discovery, never by the module. `acknowledged`: the owner
    allowed this plugin operation to run directly; a plugin's `direct` without that is `propose`, so neither a new
    plugin nor an update that turns an operation `direct` starts writing before the owner said yes. A marker that
    fails to decide is the strictest it could have been.
    """
    marker = operation.agents
    if marker is None:
        policy: AgentWrites = "propose"
    elif isinstance(marker, ByArguments):
        try:
            policy = marker.stricter if marker.when(arguments) else marker.base
        except Exception:  # noqa: BLE001 - a marker must never fail open
            policy = marker.stricter
    else:
        policy = marker
    if not builtin and reaches_people(operation):
        policy = stricter(policy, "approve")
    if not builtin and policy == "direct" and not acknowledged:
        policy = "propose"
    return policy


@dataclass(frozen=True, slots=True)
class Caller:
    """Who calls an operation, as the head that authenticated the call established it."""

    __module__ = _PUBLISHED_MODULE

    kind: CallerKind
    id: str
    """The Heinzel's chat session, the token's key id, or the head's name for a person, a local agent, the daemon."""
    session: str | None = None
    """The chat session of a Heinzel's turn; operations taking a session id compare it with this."""
    attended: bool = False
    """Whether a person started the turn and is there to see it. Unknown counts as not: a scheduled turn, a token
    and an agent over stdio are unattended, and only the head that knows a person watches says otherwise."""

    @property
    def agent(self) -> bool:
        """Whether this is an agent, not the person or the daemon."""
        return self.kind in {"heinzel", "local-agent", "token"}

    def __str__(self) -> str:
        """`heinzel:<session>`, `token:<key id>`, `person:cli`."""
        return f"{self.kind}:{self.id}"


HUMAN_AUTHENTICATIONS: Final = frozenset({"cli", "api-bearer", "web-session", "web-device"})
"""The authentications a person holds. An agent's (`mcp-stdio`, a token, a Heinzel's turn) is never among them."""


def person_caller(authentication: str | None) -> Caller | None:
    """The person as caller for a call a human head authenticated; None for any other, which then has no caller."""
    return Caller("person", authentication, attended=True) if authentication in HUMAN_AUTHENTICATIONS else None


SESSION_ARGUMENTS: Final = ("session", "session_id")
"""Arguments that name a session as plain data: a Heinzel's turn may name only its own."""


def bound_to_caller(policy: AgentWrites, caller: Caller, arguments: Mapping[str, Any]) -> AgentWrites:
    """Hold a Heinzel's direct write to its own identity: what it names as plain data must be itself.

    A session other than the turn's own is refused. A `heinzel` it names (who did something, in the team's
    telemetry) cannot be checked against a chat, so that write waits for the person, who sees the name.

    Raises:
        HeinzelError: If a Heinzel's turn names another session.
    """
    if caller.kind != "heinzel":
        return policy
    for name in SESSION_ARGUMENTS:
        value = arguments.get(name)
        if value is not None and value != caller.session:
            msg = "This turn can act only for its own session; it named another one"
            raise HeinzelError(msg)
    named = arguments.get("heinzel")
    if policy == "direct" and named is not None and named != caller.id:
        return "approve"
    return policy


@dataclass(frozen=True, slots=True)
class Budget:
    """How many direct writes one caller may make: per minute and per day."""

    __module__ = _PUBLISHED_MODULE

    minute: int
    day: int


ATTENDED: Final = Budget(minute=30, day=500)
UNATTENDED: Final = Budget(minute=10, day=100)
"""A turn nobody watches writes less: its input was seen by no one."""


PROCESS_SALT: Final = secrets.token_bytes(16)
"""The salt where no installation salt is kept: digests then compare within one process only."""


class AgentWriteLog:
    """What the owner sees and allows of agents' writes; a module provides a subclass (`system.write`).

    A base class rather than a protocol, so the kernel injects it by type. Without a provider nothing is recorded
    and no plugin write is acknowledged, which is the strict side.
    """

    __module__ = _PUBLISHED_MODULE

    def record(  # noqa: PLR0913 - one flat entry
        self,
        caller: "Caller | None",
        module: str,
        operation: str,
        arguments: Mapping[str, Any],
        *,
        policy: AgentWrites,
        outcome: WriteOutcome,
    ) -> None:
        """Keep one entry of a write an agent asked for, for the owner's list; never arguments, only their digest."""

    def acknowledged(self, distribution: str, module: str, operation: str) -> bool:  # noqa: ARG002
        """Whether the owner allowed this plugin's operation to run directly for agents; no by default."""
        return False

    def salt(self) -> bytes:
        """The installation's key for argument digests; without a provider, one of this process."""
        return PROCESS_SALT


def arguments_digest(arguments: Mapping[str, Any], salt: bytes = PROCESS_SALT) -> str:
    """A short keyed digest of a call's arguments: enough to tell two calls apart, nothing to read.

    Keyed with a salt of this installation, so a guessed argument (a short title, an address) cannot be confirmed
    from a log line by someone who does not hold the salt.
    """
    text = json.dumps(arguments, sort_keys=True, default=str, ensure_ascii=False)
    return hmac.new(salt, text.encode(), hashlib.sha256).hexdigest()[:16]


ID_PATTERN: Final = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:/#-]{0,79}")
"""What counts as an id in the record: no spaces and no `@`, so neither free text nor an email address is kept."""


def target_of(arguments: Mapping[str, Any]) -> str | None:
    """The id of what the call changes, where its arguments name one; never free text or an address."""
    for name in ("entry", "id", "name", "issue", "session", "session_id"):
        value = arguments.get(name)
        if isinstance(value, str) and ID_PATTERN.fullmatch(value):
            return value
    return None


for _function in (
    stricter,
    declared_agent_writes,
    reaches_people,
    agent_writes,
    person_caller,
    bound_to_caller,
    arguments_digest,
    target_of,
):
    _function.__module__ = _PUBLISHED_MODULE
del _function
