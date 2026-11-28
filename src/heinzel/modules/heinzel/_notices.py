"""What a scheduled or woken render tells the person through Notifications (ADR 0043): a draft to read, or a failure."""

__lazy_modules__ = [
    "heinzel.modules.heinzel._contracts",
    "heinzel.modules.heinzel._results",
]

import hashlib
import json
import logging
import shlex
from collections.abc import Sequence
from urllib.parse import quote

from heinzel import HeinzelError, Kernel, NoticeKind, Notifications
from heinzel.kernel._logging import log_event
from heinzel.modules.heinzel._contracts import Contract
from heinzel.modules.heinzel._results import Rendered

logger = logging.getLogger(__name__)
NAMED_ROWS = 3
"""How many moved tracker rows an input wake's notice names."""


def fingerprint(value: object) -> str:
    """SHA-256 of a JSON value's canonical form: sorted keys, no whitespace, UTF-8."""
    text = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return "sha256:" + hashlib.sha256(text.encode()).hexdigest()


def tell(
    kernel: Kernel,
    contract: Contract,
    *,
    rendered: Rendered | None = None,
    failed: Exception | None = None,
    woken: Sequence[str] = (),
) -> None:
    """Tell the person a scheduled render left a draft to read, or failed (ADR 0043); never fails the job.

    `woken` names the tracker rows whose change woke the run (an input wake), said first in the notice.
    """
    named = ", ".join(woken[:NAMED_ROWS]) + (" and more" if len(woken) > NAMED_ROWS else "")
    cause = f"{named} changed. " if woken else ""
    if not kernel.provides(Notifications):
        return
    title = contract.frontmatter.hz.title if contract.frontmatter is not None else contract.name
    route = f"/contracts/{quote(contract.qualified, safe='')}"
    try:
        notifications = kernel.resolve(Notifications)
        if rendered is not None:
            notifications.emit(
                NoticeKind.DRAFT,
                f"Draft ready: {title}",
                f"{cause}Read it, edit what is wrong, then send it.",
                route=route,
                command=shlex.join(["hz", "heinzel", "drafts", "--name", contract.qualified, "--latest"]),
                key=f"draft:{contract.qualified}:{rendered.sha256}",
            )
        elif failed is not None:
            text = str(failed) if isinstance(failed, HeinzelError) else ""
            error = (text.strip() or type(failed).__name__).splitlines()[0]
            notifications.emit(
                NoticeKind.FAILED,
                f"Run failed: {title}",
                cause + error,
                route=route,
                command=shlex.join(["hz", "heinzel", "show", contract.qualified]),
                key=f"failed:{contract.qualified}:{fingerprint(error)}",
            )
    except Exception:  # noqa: BLE001 - telling is best effort: it never fails the job
        log_event(
            logger,
            "heinzel.notify.failed",
            level=logging.ERROR,
            exc_info=True,
            outcome="error",
            contract=contract.qualified,
        )
