"""Which of the person's data a run of a job can read here, so that a job never promises what it can't do (ADR 0194).

Nobody watches a run. After its first read nothing may leave hz any more (ADR 0193), so a kind is of use only if an
operation reads it without carrying a word out: a list hz fetches as a whole does, a search in a connected service
doesn't.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = ["heinzel.modules.heinzel._data_journal"]

from heinzel import HeinzelError, Kernel
from heinzel.modules.heinzel._data_journal import WORDS
from heinzel.modules.heinzel._job_models import HeinzelJob, MayRead
from heinzel.services.session._data_guard import kinds_behind
from heinzel.spec._lets import OperationLet
from heinzel.spec._private_data import DataKind, contained


def readable(kernel: Kernel) -> frozenset[DataKind]:
    """The kinds of data for which hz, or a plugin that is installed, has such an operation."""
    return frozenset(
        kind
        for record, operation in kernel.lets(OperationLet)
        if operation.read_only and contained(operation)
        for kind in kinds_behind(operation, record.module.lets)[0]
    )


def refuse_unreadable(kernel: Kernel, job: HeinzelJob) -> None:
    """Say at the question, and not in every run, what a job can't read yet.

    Raises:
        HeinzelError: If the job names such a kind.
    """
    wanted = {may.data for may in job.may if isinstance(may, MayRead)}
    if missing := sorted(WORDS[kind] for kind in wanted - readable(kernel)):
        msg = f"A job can't read your {' or your '.join(missing)} yet; take it out, or ask for it in the chat"
        raise HeinzelError(msg)
