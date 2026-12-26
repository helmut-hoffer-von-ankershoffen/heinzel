"""What one run needs of the receipts, without reading them all (ADR 0020).

Receipts are kept for good, so reading them at every run costs more each day. A run asks only whether its slot was
rendered before, and which receipt of its job is the newest, for the next one to name. An index answers both: how many
receipt files there are, the newest of them, and per job the newest receipt and the keys that were rendered. The
receipts stay the only truth. A file the index doesn't know yet, such as one an older hz wrote, is read first. If
anything doesn't fit (files are gone, a receipt that names another one before it, the job's newest one is damaged, no
index, a broken one), all receipts are read as before and the index is made anew.

Reading only the newest hides damage further back. So the first run after each start of the background service checks
all receipts of all jobs, packed ones too, while the others wait, and the doctor does at every look. A job found broken
by either doesn't run until its receipts are whole again. If all are whole and end where the index says, it stays as it
is: only an index made anew needs the keys of all packed receipts.

The index counts single files only. Whoever packs receipts (`_packing`) takes their files away through `remove`, which
corrects that number while no run looks.
"""

__lazy_modules__ = [
    "heinzel.modules.system.daemon._runtime",
]

import contextlib
import logging
import os
import sqlite3
from collections.abc import Callable, Generator, Mapping, MutableMapping, Sequence
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING

from heinzel import HeinzelError
from heinzel.kernel._logging import log_event
from heinzel.modules.system.daemon._ledger import Ledger, read_receipt, write_receipt
from heinzel.modules.system.daemon._runtime import private_dir
from heinzel.services.core._error_kind import broke

if TYPE_CHECKING:
    from pydantic import JsonValue

    from heinzel.modules.system.daemon._models import Disposition, Receipt, Wake

logger = logging.getLogger(__name__)

VARIABLE = "HEINZEL_RECEIPTS_CHECK"
"""The environment variable that names the start of the background service a run belongs to."""
FILE = "receipts-1.sqlite3"
"""The index in the daemon's state folder; other tables get another number, so versions don't share a file."""
WAIT = 60.0
"""Seconds a run waits for one that reads all receipts, before it reads them itself."""
A_MOMENT = 1.0
"""Seconds that whoever is no run waits for the index; then it leaves it to the runs."""
_TABLES = """
CREATE TABLE IF NOT EXISTS about (
    one INTEGER PRIMARY KEY CHECK (one = 1), files INTEGER NOT NULL, newest TEXT NOT NULL, checked TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS heads (job TEXT PRIMARY KEY, file TEXT NOT NULL, id TEXT NOT NULL) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS rendered (job TEXT NOT NULL, key TEXT NOT NULL, PRIMARY KEY (job, key)) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS broken (job TEXT PRIMARY KEY, problem TEXT NOT NULL) WITHOUT ROWID;
"""


def service_start(environment: MutableMapping[str, str] = os.environ) -> str:
    """The start of the background service this run belongs to, taken out of the environment; empty without one."""
    return environment.pop(VARIABLE, "")


class RunReceipts(Ledger):
    """The receipts as one run uses them: `rendered` and `append` for the cost of a few files; the rest reads all."""

    def __init__(self, directory: Path, index: Path, check: str = "") -> None:
        """Use the receipts in `directory` with the index file `index`; all are read once per `check`, if it's given."""
        super().__init__(directory)
        self.index = index
        self.check = check

    def rendered(self, job: str, key: str) -> bool:
        """Whether a run with this idempotency key was rendered, however long ago.

        Raises:
            HeinzelError: If the job's receipts are damaged.
        """

        def known(db: sqlite3.Connection) -> bool:
            self._catch_up(db, job)
            return db.execute("SELECT 1 FROM rendered WHERE job = ? AND key = ?", (job, key)).fetchone() is not None

        by_reading_all = super().rendered
        return self._ask(known, lambda: by_reading_all(job, key))

    def append(  # noqa: PLR0913 - the fields of a receipt
        self,
        *,
        job: str,
        wake: "Wake",
        disposition: "Disposition",
        as_of: datetime,
        idempotency_key: str,
        error: str | None,
        written_at: datetime,
        result: "JsonValue" = None,
    ) -> "Receipt":
        """Write a new receipt chained to the job's last one, while no other run with this index can.

        Raises:
            HeinzelError: If the job's receipts are damaged, since a new receipt can't be chained to them.
        """
        written: list[Receipt] = []
        by_reading_all = super().append

        def add(db: sqlite3.Connection) -> "Receipt":
            self._catch_up(db, job)
            head = db.execute("SELECT id FROM heads WHERE job = ?", (job,)).fetchone()
            receipt, file = write_receipt(
                self.directory,
                head[0] if head else None,
                job=job,
                wake=wake,
                disposition=disposition,
                as_of=as_of,
                idempotency_key=idempotency_key,
                error=error,
                written_at=written_at,
                result=result,
            )
            written.append(receipt)
            _note(db, file, receipt)
            db.execute("UPDATE about SET files = files + 1, newest = max(newest, ?)", (file,))
            return receipt

        def add_without() -> "Receipt":
            if written:  # only the index failed: the receipt is there, and the next run reads it
                return written[0]
            return by_reading_all(
                job=job,
                wake=wake,
                disposition=disposition,
                as_of=as_of,
                idempotency_key=idempotency_key,
                error=error,
                written_at=written_at,
                result=result,
            )

        return self._ask(add, add_without)

    def found_broken(self, broken: Mapping[str, str]) -> None:
        """Keep the damage a look at all receipts found: those jobs don't run until a run finds them whole again."""
        if not broken or not self.index.exists():
            return
        with contextlib.suppress(sqlite3.Error, OSError), self._locked(wait=A_MOMENT) as db:
            db.executemany("INSERT OR REPLACE INTO broken VALUES (?, ?)", broken.items())

    def remove(self, files: Sequence[str]) -> bool:
        """Remove the files of receipts that are in a pack; False if that has to wait, for a run uses the index.

        A run needs the index for its receipt, so pass a few files at a time. Killed in between, or without room for
        the new number, the next run finds fewer files than the index says and reads all receipts.

        Raises:
            OSError: If a file can't be removed.
        """
        if not self.index.exists():  # the next run makes it from what it finds
            for name in files:
                (self.directory / name).unlink(missing_ok=True)
            return True
        try:
            with self._locked(wait=A_MOMENT) as db:
                about = db.execute("SELECT newest FROM about").fetchone()
                known = 0
                for name in files:
                    try:
                        (self.directory / name).unlink()
                    except FileNotFoundError:
                        continue
                    known += about is not None and name <= about[0]  # a newer one isn't in the number yet
                db.execute("UPDATE about SET files = files - ?", (known,))
        except sqlite3.Error as exc:
            log_event(logger, "daemon.receipts.not_removed", level=logging.WARNING, error=broke(exc))
            return False
        return True

    def _ask[T](self, ask: Callable[[sqlite3.Connection], T], without: Callable[[], T]) -> T:
        """The answer of the index, or of all receipts if there is none to be had."""
        try:
            with self._locked() as db:
                return ask(db)
        except (sqlite3.Error, OSError) as exc:
            if getattr(exc, "sqlite_errorcode", None) == sqlite3.SQLITE_BUSY:  # another run still reads all receipts
                log_event(logger, "daemon.receipts.index_busy", level=logging.WARNING)
            else:
                log_event(logger, "daemon.receipts.index_failed", level=logging.WARNING, error=broke(exc))
                with contextlib.suppress(OSError):  # it is made anew by the next run
                    self.index.unlink(missing_ok=True)
        return without()

    @contextlib.contextmanager
    def _locked(self, wait: float = WAIT) -> Generator[sqlite3.Connection]:
        """Hold the index for this process alone; what was learned is kept even if the job's receipts are damaged.

        Yields:
            The open index, in one transaction that ends with the block.

        Raises:
            HeinzelError: As the block does.
        """
        private_dir(self.index.parent)
        os.close(os.open(self.index, os.O_WRONLY | os.O_CREAT, 0o600))
        with contextlib.closing(sqlite3.connect(self.index, timeout=wait, isolation_level=None)) as db:
            db.execute("BEGIN IMMEDIATE")
            try:
                for statement in _TABLES.split(";"):
                    db.execute(statement)
                yield db
            except HeinzelError:
                db.execute("COMMIT")
                raise
            except BaseException:
                with contextlib.suppress(sqlite3.Error):
                    db.execute("ROLLBACK")
                raise
            db.execute("COMMIT")

    def _catch_up(self, db: sqlite3.Connection, job: str) -> None:
        """Bring the index up to date for `job`.

        Raises:
            HeinzelError: If the job's receipts are damaged.
        """
        about = db.execute("SELECT files, newest, checked FROM about").fetchone()
        checked = about[2] if about else ""
        fits = about is not None and self._add_new(db, *about[:2]) and not self._odd(db, job)
        if not fits or (self.check not in {"", checked} and not self._all_whole(db, self.check)):
            self._read_all(db, self.check or checked)
        if found := db.execute("SELECT problem FROM broken WHERE job = ?", (job,)).fetchone():
            raise HeinzelError(found[0])

    def _add_new(self, db: sqlite3.Connection, files: int, newest: str) -> bool:
        """Read the receipts that came since the index was written; False if that doesn't add up."""
        try:
            names = [name for name in os.listdir(self.directory) if name.endswith(".json")]  # noqa: PTH208 - names only
        except FileNotFoundError:
            names = []
        new = sorted(name for name in names if name > newest)
        if len(names) - len(new) != files:
            return False
        for name in new:
            try:
                job, receipt, _problem = read_receipt(self.directory / name)
            except (OSError, ValueError):
                continue  # no receipt at all, and nobody can say of which job: ignored, as `Ledger` does
            if job is None:
                continue
            head = db.execute("SELECT id FROM heads WHERE job = ?", (job,)).fetchone()
            if receipt is None or receipt.prev != (head[0] if head else None):
                return False
            _note(db, name, receipt)
        if new:
            db.execute("UPDATE about SET files = ?, newest = ?", (len(names), new[-1]))
        return True

    def _odd(self, db: sqlite3.Connection, job: str) -> bool:
        """Whether the job was found broken, or its newest receipt isn't what the index says."""
        if db.execute("SELECT 1 FROM broken WHERE job = ?", (job,)).fetchone():
            return True
        head = db.execute("SELECT file, id FROM heads WHERE job = ?", (job,)).fetchone()
        if head is None:
            return False
        try:
            _job, receipt, _problem = read_receipt(self.directory / head[0])
        except (OSError, ValueError):
            return True
        return receipt is None or receipt.id != head[1]

    def _all_whole(self, db: sqlite3.Connection, check: str) -> bool:
        """Check every receipt of every job for this start; False if one is damaged or the index says otherwise."""
        ledger = Ledger(self.directory)
        if ledger.broken():
            return False
        newest = {job: one.id for job in ledger.jobs() if (one := ledger.last(job))}
        if newest != dict(db.execute("SELECT job, id FROM heads").fetchall()):
            return False
        db.execute("DELETE FROM broken")
        db.execute("UPDATE about SET checked = ?", (check,))
        log_event(logger, "daemon.receipts.checked", files=ledger.count, broken=0)
        return True

    def _read_all(self, db: sqlite3.Connection, checked: str) -> None:
        """Check every receipt of every job, and make the index anew from them."""
        ledger = Ledger(self.directory)
        broken = ledger.broken()
        for table in ("about", "heads", "rendered", "broken"):
            db.execute(f"DELETE FROM {table}")  # noqa: S608 - the four names above
        db.executemany("INSERT INTO broken VALUES (?, ?)", broken.items())
        for job in ledger.jobs():
            keys = ledger.rendered_keys(job)
            db.executemany("INSERT OR IGNORE INTO rendered VALUES (?, ?)", ((job, key) for key in keys))
            if newest := ledger.last(job):  # the packing leaves it in its own file; without one, all are read each time
                db.execute("INSERT INTO heads VALUES (?, ?, ?)", (job, ledger.files.get(newest.id, ""), newest.id))
        db.execute("INSERT INTO about VALUES (1, ?, ?, ?)", (ledger.count, ledger.newest, checked))
        log_event(logger, "daemon.receipts.checked", files=ledger.count, broken=len(broken))


def _note(db: sqlite3.Connection, file: str, receipt: "Receipt") -> None:
    db.execute("INSERT OR REPLACE INTO heads VALUES (?, ?, ?)", (receipt.job, file, receipt.id))
    if receipt.disposition == "rendered":
        db.execute("INSERT OR IGNORE INTO rendered VALUES (?, ?)", (receipt.job, receipt.idempotency_key))
