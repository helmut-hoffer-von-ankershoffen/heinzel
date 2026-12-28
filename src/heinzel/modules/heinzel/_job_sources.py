"""Where the data a Heinzel may read comes from, and what is missing for it, before the person says yes (ADR 0194).

A yes to "reads your mail" is worth little when no mailbox is connected, and the first run is the wrong place to learn
that. So the card names the connector, and says in one line what to do when there is none or nobody is signed in there.
It is what hz knows by itself: no service is asked.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = ["heinzel.modules.heinzel._job_unread"]

import time
from collections.abc import Collection
from typing import TYPE_CHECKING, Final, NamedTuple, cast

from heinzel import Kernel, SignInStatus
from heinzel.kernel import CapabilityView, GrantState, Requirement, SignInLet
from heinzel.modules.heinzel._job_models import Access, MayRead
from heinzel.modules.heinzel._job_source import JobSource
from heinzel.modules.heinzel._job_unread import called
from heinzel.spec._private_data import KIND_OF_CAPABILITY, DataKind
from heinzel.spec._text import display_name

if TYPE_CHECKING:  # an hz that updates itself loads this file while its own `heinzel.kernel` has no such name
    from heinzel.kernel import SeveralAccounts

_FRESH: Final = 30.0
"""How many seconds what a connector says of its sign-in counts: the page asks again every few seconds."""
_LET: Final[frozenset[GrantState]] = frozenset({"granted", "unknown"})
_NONE: Final[dict[DataKind, str]] = {
    "mail": "No mailbox is connected yet. Connect one in Settings.",
    "calendar": "No calendar is connected yet. Connect one in Settings.",
}
_SAID: Final[dict[tuple[str, str, str], tuple[float, SignInStatus | None]]] = {}


class _Read(NamedTuple):
    """One account that is read, or a connector that has only one."""

    connector: str
    name: str
    """What the person calls it."""
    said: SignInStatus | None


def sources(kernel: Kernel, kinds: Collection[DataKind]) -> list[JobSource]:
    """Where each of `kinds` comes from, in a fixed order."""
    return [_source(kernel, capability, kind) for capability, kind in KIND_OF_CAPABILITY.items() if kind in kinds]


def kinds_in(access: Access) -> frozenset[DataKind]:
    """The kinds of data `access` allows to read."""
    return frozenset(may.data for may in access.may if isinstance(may, MayRead))


def what_is_missing(kernel: Kernel, access: Access) -> list[str]:
    """What the person should know before a yes to `access`: a line for each kind that can't be read now, or not all."""
    return [said for each in sources(kernel, kinds_in(access)) if (said := each.problem or each.partly)]


def _source(kernel: Kernel, capability: str, kind: DataKind) -> JobSource:
    view = kernel.resolve(CapabilityView)
    wanted = Requirement.parse(f"{capability}:read")
    used = view.bindings(capability)[0]
    if len(used) > 1:  # all of them are read, so a yes is a yes to each, and each is named
        pinned = ((name, view.serves(Requirement(capability, wanted.modes, name))) for name in used)
        read = [name for name, (adapter, problem) in pinned if adapter is not None and problem is None]
    else:
        adapter, problem = view.serves(wanted)
        read = [adapter] if adapter is not None and problem is None else []
    others = [
        name
        for name in view.installed(capability)
        if name not in used and name not in read and not _signed_out(_status(kernel, name))
    ]
    if not read:
        none = _NONE.get(kind, f"Nothing is connected yet for your {called(kind)}. Connect it in Settings.")
        return JobSource(data=kind, provider=None, others=others, problem=none)
    gone = [name for name in used if name not in read]
    accounts = _told_apart([each for name in read for each in _accounts(kernel, name, capability)])
    troubles = [_sign_in(each, capability, kind) for each in accounts]
    said = [f"{_listed(gone, 'and')} can't be reached for your {called(kind)}. Look in Settings."] if gone else []
    line = " ".join([*said, *filter(None, troubles)])
    # One that fails hides nothing of the others (ADR 0200): it is a problem only when not one of them can be read.
    where = {"partly": line} if not all(troubles) else {"problem": line}
    named = [each.name for each in accounts] if len(accounts) > len(read) else []
    return JobSource(data=kind, provider=read[0], beside=read[1:], accounts=named, others=others, **where)


def _accounts(kernel: Kernel, adapter: str, capability: str) -> list[_Read]:
    """The accounts `adapter` reads `capability` from: a yes is a yes to each, so each is named (ADR 0200).

    An added account that can't be let read it, or never was, is not among them: its grants say so. A connector with one
    account goes by its own name.
    """
    let = next((let for record, let in kernel.lets(SignInLet) if record.qualname == adapter), None)
    try:
        provider = kernel.call(let.factory) if let is not None else None
        several = callable(getattr(provider, "accounts", None))
        listed = cast("SeveralAccounts", provider).accounts() if several else []
    except Exception:  # noqa: BLE001 - a connector that can't list them is named itself, and read all the same
        listed = []
    if len(listed) > 1:
        each = [(one.first, _Read(adapter, one.name, _status(kernel, adapter, one.name))) for one in listed]
        read = [one for first, one in each if first or one.said is None or _may(one.said, capability, _LET)]
        if len(read) > 1:
            return read
    return [_Read(adapter, display_name(adapter), _status(kernel, adapter))]


def _told_apart(accounts: list[_Read]) -> list[_Read]:
    """Two connectors may each have an account called Family: then each says of which connector it is."""
    holders: dict[str, set[str]] = {}
    for each in accounts:
        holders.setdefault(each.name.casefold(), set()).add(each.connector)
    return [
        each._replace(name=f"{each.name} ({display_name(each.connector)})")
        if len(holders[each.name.casefold()]) > 1
        else each
        for each in accounts
    ]


def _may(said: SignInStatus, capability: str, states: Collection[GrantState]) -> bool:
    """Whether a grant to read `capability` there is in one of `states`."""
    return any(
        each.state in states and each.grant.capability == capability and "read" in each.grant.modes
        for each in said.grants
    )


def _sign_in(read: _Read, capability: str, kind: DataKind) -> str:
    """What is wrong with the sign-in there, by what this computer holds; empty when nothing says so."""
    said, name = read.said, read.name
    if said is None:
        return ""
    if _signed_out(said) or said.problem:
        return f"You are not signed in to {name}. Sign in there in Settings."
    # The grant to write may read too, and is missing where the person let it only read.
    refused = _may(said, capability, {"missing"}) and not _may(said, capability, _LET)
    return f"{name} does not let hz read your {called(kind)} yet. Allow it in Settings." if refused else ""


def not_asked(kernel: Kernel, kinds: Collection[DataKind]) -> list[str]:
    """The connectors that hold such data too and were not read, for hz's lines before a report."""
    return [
        f"Your {called(each.data)}: only {_listed([each.provider, *each.beside], 'and')} "
        f"{'were' if each.beside else 'was'} read, not {_listed(each.others)}."
        for each in sources(kernel, kinds)
        if each.provider is not None and each.others
    ]


def _listed(names: list[str], word: str = "or") -> str:
    return f" {word} ".join(display_name(name) for name in names)


def _signed_out(said: SignInStatus | None) -> bool:
    return said is not None and said.signed_in is False


def _status(kernel: Kernel, adapter: str, account: str = "") -> SignInStatus | None:
    """What the connector says of its sign-in, or of that of one of its accounts."""
    key, now = (str(kernel.settings.state_dir), adapter, account), time.monotonic()
    if (kept := _SAID.get(key)) is not None and now - kept[0] < _FRESH:
        return kept[1]
    let = next((let for record, let in kernel.lets(SignInLet) if record.qualname == adapter), None)
    try:
        provider = kernel.call(let.factory) if let is not None else None
        if provider is not None and account:
            provider = cast("SeveralAccounts", provider).for_account(account)
        said = provider.status(live=False) if provider is not None else None
    except Exception:  # noqa: BLE001 - a connector that can't say is not signed out
        said = None
    _SAID[key] = now, said
    return said
