"""Where the data a Heinzel may read comes from, and what is missing for it, before the person says yes (ADR 0194).

A yes to "reads your mail" is worth little when no mailbox is connected, and the first run is the wrong place to learn
that. So the card names the connector, and says in one line what to do when there is none or nobody is signed in there.
It is what hz knows by itself: no service is asked.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = ["heinzel.modules.heinzel._job_unread"]

import time
from collections.abc import Collection
from typing import Final

from heinzel import Kernel, SignInStatus
from heinzel.kernel import CapabilityView, Requirement, SignInLet
from heinzel.modules.heinzel._job_models import Access, MayRead
from heinzel.modules.heinzel._job_source import JobSource
from heinzel.modules.heinzel._job_unread import called
from heinzel.spec._private_data import KIND_OF_CAPABILITY, DataKind
from heinzel.spec._text import display_name

_FRESH: Final = 30.0
"""How many seconds what a connector says of its sign-in counts: the page asks again every few seconds."""
_NONE: Final[dict[DataKind, str]] = {
    "mail": "No mailbox is connected yet. Connect one in Settings.",
    "calendar": "No calendar is connected yet. Connect one in Settings.",
}
_SAID: Final[dict[tuple[str, str], tuple[float, SignInStatus | None]]] = {}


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
    troubles = [_sign_in(kernel, name, capability, kind) for name in read]
    said = [f"{_listed(gone, 'and')} can't be reached for your {called(kind)}. Look in Settings."] if gone else []
    line = " ".join([*said, *filter(None, troubles)])
    # One that fails hides nothing of the others (ADR 0200): it is a problem only when not one of them can be read.
    where = {"partly": line} if not all(troubles) else {"problem": line}
    return JobSource(data=kind, provider=read[0], beside=read[1:], others=others, **where)


def _sign_in(kernel: Kernel, adapter: str, capability: str, kind: DataKind) -> str:
    """What is wrong with the sign-in there, by what this computer holds; empty when nothing says so."""
    said, name = _status(kernel, adapter), display_name(adapter)
    if said is None:
        return ""
    if _signed_out(said) or said.problem:
        return f"You are not signed in to {name}. Sign in there in Settings."
    refused = [
        each
        for each in said.grants
        if each.state == "missing" and each.grant.capability == capability and "read" in each.grant.modes
    ]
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


def _status(kernel: Kernel, adapter: str) -> SignInStatus | None:
    key, now = (str(kernel.settings.state_dir), adapter), time.monotonic()
    if (kept := _SAID.get(key)) is not None and now - kept[0] < _FRESH:
        return kept[1]
    let = next((let for record, let in kernel.lets(SignInLet) if record.qualname == adapter), None)
    try:
        said = kernel.call(let.factory).status(live=False) if let is not None else None
    except Exception:  # noqa: BLE001 - a connector that can't say is not signed out
        said = None
    _SAID[key] = now, said
    return said
