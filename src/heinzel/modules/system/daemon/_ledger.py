"""The local ledger: one JSON file per receipt, hash-chained per job, never edited (ADR 0020).

The shared ledger in a GitHub state repository follows with the `state` module; until then receipts live in
`<data_dir>/receipts/`. Old ones may be packed into one file per job and month (`_receipt_packs`): the chain of a job
then begins in its packs and goes on in the single files.

A receipt's id is the SHA-256 of its stored JSON without the id, so a field added in a later version is covered by
the receipts that have it and doesn't invalidate older ones. The hash is unkeyed: it detects accidents (a truncated
or hand-edited file, a lost receipt), not tampering by the user's own processes, which could recompute it.

Damage is contained per job: a job whose receipts don't verify or don't form one chain is reported as broken and
its jobs don't run, while every other job carries on.
"""

__lazy_modules__ = [
    "heinzel.modules.system.daemon._models",
    "heinzel.modules.system.daemon._runtime",
]

import contextlib
import json
import os
from collections import defaultdict
from collections.abc import Iterator, Sequence
from datetime import datetime
from functools import lru_cache
from pathlib import Path
from typing import Any, cast

from pydantic import JsonValue, ValidationError

from heinzel import HeinzelError
from heinzel.modules.system.daemon._models import Disposition, Receipt, Wake
from heinzel.modules.system.daemon._receipt_packs import Pack, all_packs, folder_of, receipt_id, signature
from heinzel.modules.system.daemon._runtime import write_private

LOOKS = 4
"""How often a look at all receipts is made at most until two in a row name the same jobs as damaged, or none."""


class Ledger:
    """Reads and appends receipts in one directory; loads them once and keeps its view current as it appends."""

    def __init__(self, directory: Path) -> None:
        """Use `directory`; it is created on the first append."""
        self.directory = directory
        self._chains: dict[str, list[Receipt]] | None = None
        """The receipts of each job that follow its packs; all of them if it has none."""
        self._packs: dict[str, list[Pack]] = {}
        self._broken: dict[str, str] = {}
        self.files: dict[str, str] = {}
        """The file name of each receipt that was read from a file of its own, by its id."""
        self.count, self.newest = 0, ""
        """How many receipt files there were, readable or not, and the last of their names; packs don't count."""
        self.unreadable: list[str] = []
        """Files that aren't receipts at all, so they can't be attributed to a job."""

    def broken(self) -> dict[str, str]:
        """Jobs whose receipts are damaged, with what is wrong."""
        self._load()
        return dict(self._broken)

    def jobs(self) -> list[str]:
        """The jobs whose receipts form one chain."""
        return list(self._load())

    def chain(self, job: str) -> list[Receipt]:
        """The job's receipts, oldest first.

        Raises:
            HeinzelError: If the job's receipts are damaged.
        """
        return [*self.newest_first(job)][::-1]

    def newest_first(self, job: str) -> Iterator[Receipt]:
        """The job's receipts, newest first; a pack is read only once the ones after it are used up.

        Yields:
            Each receipt.

        Raises:
            HeinzelError: If the job's receipts are damaged.
        """
        yield from reversed(self._single(job))
        for pack in reversed(self._packs.get(job, [])):
            for one in reversed(pack.receipts()):
                try:
                    receipt = Receipt.model_validate(one.receipt)
                except ValidationError as exc:
                    msg = f"Receipt {one.file} in {pack.path} is not a valid receipt ({exc.error_count()} errors)."
                    raise HeinzelError(msg) from exc
                yield receipt

    def _single(self, job: str) -> list[Receipt]:
        """The job's receipts that follow its packs.

        Raises:
            HeinzelError: If the job's receipts are damaged, packed or not.
        """
        chains = self._load()
        if job in self._broken:
            raise HeinzelError(self._broken[job])
        return chains.get(job, [])

    def last(self, job: str, wake: Wake | None = None) -> Receipt | None:
        """The job's newest receipt, or its newest with this wake cause.

        Raises:
            HeinzelError: If the job's receipts are damaged.
        """
        return next((r for r in self.newest_first(job) if wake is None or r.wake is wake), None)

    def rendered(self, job: str, key: str) -> bool:
        """Whether a run with this idempotency key was rendered.

        Raises:
            HeinzelError: If the job's receipts are damaged.
        """
        if any(r.idempotency_key == key and r.disposition is Disposition.RENDERED for r in self._single(job)):
            return True
        return any(pack.rendered(key) for pack in reversed(self._packs.get(job, [])))

    def rendered_keys(self, job: str) -> Iterator[str]:
        """The idempotency keys of all runs that were rendered, oldest first.

        Yields:
            Each key.

        Raises:
            HeinzelError: If the job's receipts are damaged.
        """
        single = self._single(job)
        for pack in self._packs.get(job, []):
            for one in pack.receipts():
                if one.receipt.get("disposition") == "rendered":
                    yield str(one.receipt.get("idempotency_key"))
        yield from (r.idempotency_key for r in single if r.disposition is Disposition.RENDERED)

    def append(  # noqa: PLR0913 - the fields of a receipt
        self,
        *,
        job: str,
        wake: Wake,
        disposition: Disposition,
        as_of: datetime,
        idempotency_key: str,
        error: str | None,
        written_at: datetime,
        result: JsonValue = None,
    ) -> Receipt:
        """Write a new receipt chained to the job's last one; the file name sorts by `written_at`.

        Raises:
            HeinzelError: If the job's receipts are damaged, since a new receipt can't be chained to them.
        """
        previous = self.last(job)
        receipt, _file = write_receipt(
            self.directory,
            previous.id if previous else None,
            job=job,
            wake=wake,
            disposition=disposition,
            as_of=as_of,
            idempotency_key=idempotency_key,
            error=error,
            written_at=written_at,
            result=result,
        )
        self._load().setdefault(job, []).append(receipt)
        return receipt

    def _load(self) -> dict[str, list[Receipt]]:
        """Look at all receipts, and once more before a job is called damaged.

        A listing can miss a receipt that is written while it is made, and hold the one that follows it. So a job is
        damaged only if two looks in a row say so.
        """
        if self._chains is None:
            chains, said = self._look(), set[str]()
            for _ in range(LOOKS - 1):
                if said >= self._broken.keys():
                    break
                said = set(self._broken)
                chains = self._look()
            self._chains = chains
        return self._chains

    def _look(self) -> dict[str, list[Receipt]]:
        """Read everything afresh; the jobs whose receipts form no chain now are in `_broken`."""
        self.count, self.newest, self.files, self.unreadable, self._broken = 0, "", {}, [], {}
        by_job: dict[str, list[Receipt]] = defaultdict(list)
        missing: list[str] = []
        for entry in _entries(self.directory):
            self.count, self.newest = self.count + 1, entry.name
            try:
                self._read(entry, by_job)
            except FileNotFoundError:  # packed since the folder was listed, lost, or a link that leads nowhere
                missing.append(entry.name)
        self._packs, damaged = all_packs(self.directory)  # after the single files: see `_receipt_packs`
        self.unreadable = sorted([*self.unreadable, *(set(missing) - self._packed(missing))])
        self._broken = damaged | self._broken
        chains: dict[str, list[Receipt]] = {}
        for job in dict.fromkeys([*by_job, *self._packs]):
            if job in self._broken:
                continue
            try:
                chains[job] = _ordered(self.directory, job, by_job.get(job, []), self._packs.get(job, []))
            except HeinzelError as exc:
                self._broken[job] = str(exc)
        return chains

    def _packed(self, files: Sequence[str]) -> set[str]:
        """The names of the files that were packed in the months of `files`; each pack of those is read once."""
        months, found = {f"{file[:4]}-{file[4:6]}" for file in files}, set[str]()
        for pack in (pack for packs in self._packs.values() for pack in packs if pack.head.month in months):
            with contextlib.suppress(HeinzelError):  # damaged just now: the next look says so
                found |= pack.files()
        return found

    def _read(self, entry: os.DirEntry[str], by_job: dict[str, list[Receipt]]) -> None:
        """Read one file.

        Raises:
            FileNotFoundError: If it isn't there any more.
        """
        try:
            job, receipt, problem = _parsed(entry.path, signature(entry.stat()))
        except FileNotFoundError:
            raise
        except (OSError, ValueError):
            self.unreadable.append(entry.name)
            return
        if job is None:
            self.unreadable.append(entry.name)
        elif receipt is None:
            self._broken[job] = problem
        else:
            by_job[job].append(receipt)
            self.files[receipt.id] = entry.name


def _entries(directory: Path) -> list[os.DirEntry[str]]:
    """The receipt files, oldest first. Plain names, not `Path`s: sorting tens of thousands of those took a second."""
    try:
        with os.scandir(directory) as found:
            return sorted((entry for entry in found if entry.name.endswith(".json")), key=lambda entry: entry.name)
    except OSError:
        return []


def write_receipt(  # noqa: PLR0913 - the fields of a receipt
    directory: Path,
    prev: str | None,
    *,
    job: str,
    wake: Wake,
    disposition: Disposition,
    as_of: datetime,
    idempotency_key: str,
    error: str | None,
    written_at: datetime,
    result: JsonValue = None,
) -> tuple[Receipt, str]:
    """Write the receipt that follows `prev`, the job's last one, and return it with its file's name."""
    draft = Receipt(
        id="",
        prev=prev,
        job=job,
        wake=wake,
        disposition=disposition,
        as_of=as_of,
        idempotency_key=idempotency_key,
        error=error,
        result=result,
    )
    stored = draft.model_dump(mode="json", exclude={"id"})
    stored = {"id": receipt_id(stored), **stored}
    receipt = draft.model_copy(update={"id": stored["id"]})
    name = f"{written_at:%Y%m%dT%H%M%S%f}-{receipt.id[:16]}.json"
    write_private(directory / name, json.dumps(stored, indent=2, ensure_ascii=False) + "\n")
    return receipt, name


def read_receipt(path: Path) -> tuple[str | None, Receipt | None, str]:
    """The job, the receipt and what is wrong with the file.

    Raises:
        OSError: If the file can't be read.
        ValueError: If it isn't JSON.
    """
    return _parsed(str(path), signature(path.stat()))


@lru_cache(maxsize=100_000)
def _parsed(file: str, _state: tuple[int, int, int, int]) -> tuple[str | None, Receipt | None, str]:
    """The job, the receipt and what is wrong with the file, kept until it changes.

    A long-running server asks for the status again and again; reading and hashing months of receipts each time
    took many seconds. `_state` (inode, size, modification and change time) is only part of the cache key.

    Raises:
        OSError: If the file can't be read.
        ValueError: If it isn't JSON.
    """
    path = Path(file)
    return judged(path, json.loads(path.read_text(encoding="utf-8")))


def judged(path: Path, stored: object) -> tuple[str | None, Receipt | None, str]:
    """The job, the receipt and what is wrong with it, from the content of its file."""
    data = cast("dict[str, Any]", stored) if isinstance(stored, dict) else {}
    if not isinstance(data.get("job"), str):
        return None, None, ""
    job = str(data["job"])
    if receipt_id(data) != data.get("id"):
        return (
            job,
            None,
            (
                f"Receipt {path} of {job} was changed after it was written; receipts are never edited. "
                f"Restore it, or move the job's receipts out of {path.parent} to start its chain again."
            ),
        )
    try:
        return job, Receipt.model_validate(data), ""
    except ValidationError as exc:
        return job, None, f"Receipt {path} of {job} is not a valid receipt ({exc.error_count()} errors)."


def _ordered(directory: Path, job: str, receipts: list[Receipt], packs: Sequence[Pack]) -> list[Receipt]:
    """Follow the chain from the packs on; a fork or a gap means receipts were lost or copied in.

    Raises:
        HeinzelError: If the receipts don't form one chain.
    """
    by_prev = {r.prev: r for r in receipts}
    ordered: list[Receipt] = []
    current = by_prev.get(packs[-1].head.last if packs else None)
    while current is not None:
        ordered.append(current)
        current = by_prev.get(current.id)
    loose = {r.id for r in receipts} - {r.id for r in ordered}
    if loose and packs:  # packed, but their own files are still there: the packing was interrupted, or goes on now
        loose -= {one.receipt.get("id") for pack in packs for one in pack.receipts()}
    if loose or len(by_prev) != len(receipts):
        packed = sum(pack.head.count for pack in packs)
        aside = f"the job's receipts, {folder_of(directory, job)} too," if packs else "the job's receipts"
        msg = (
            f"The receipt chain of {job} is broken: {packed + len(receipts)} receipts, {packed + len(ordered)} "
            f"chained. Restore the missing receipts, or move {aside} aside to start its chain again."
        )
        raise HeinzelError(msg)
    return ordered
