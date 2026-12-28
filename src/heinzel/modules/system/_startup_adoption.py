"""Record the installed tool's startup state again when it is proven, and only then (ADR 0108).

A tool that differs from its record blocks every automatic update. Before the updater prepares one, and as the
automatic step of `hz system doctor fix`, this checks whether the tool is provably one a uv install of known sources
leaves (`heinzel.services.install._startup_adoption`). If so it records the tool again, and says so in a receipt
beside the daemon's state (`daemon/adopted-startup-state-<fingerprint>.json`: what was proven, the old record, the
time). Otherwise the old record stays and a person repairs it with `hz system doctor fix`.

It runs in three places, none of them a web request: the automatic updater before it stages recovery, `hz system
doctor fix`, and `hz system doctor heal`, which the web service's watcher starts on a timer when a background service
is unhealthy. The trusted release is read, and its wheel fetched when it is not at hand, before any lock is taken.

It never runs while a lifecycle gate exists; the gates are looked at before the walk, after it under the writer lock,
and again right before the record. One exception, for `hz system doctor fix` only: the pending marker of a change
whose owner provably ended, which the repair holds the daemon lifecycle lock over; only a proven tool lets the repair
archive it (otherwise the marker and the tool fence each other's repair for good).

A tool that only the computer's restart made differ (macOS numbers its disks anew) is recorded again from its own old
record, without any release: see `_restarted`.

One tool state that is definitely not proven is walked once: it leaves
`daemon/startup-state-attempt-<fingerprint>.json` with the reason and is not walked again. Nothing else is
remembered for good: a missing profile or release wheel is asked for again after a day, a walk that could not finish
(an unreadable file, a full disk, a kill) is tried again after an hour, after a day from the fifth time, and a busy
lock, a gate or an unreachable release server leaves no note at all.
"""

import json
import logging
import stat
from collections.abc import Callable
from contextlib import suppress
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import cast

from heinzel import HeinzelError
from heinzel.kernel import Installation, MaintenanceLocks, host_maintenance_lock, installation_mutation_paths
from heinzel.kernel._logging import log_event
from heinzel.kernel._private_control import private_write
from heinzel.services.install._startup_adoption import (
    CORE,
    AdoptionDeferredError,
    AdoptionRefusedError,
    CoreRelease,
    StartupTrust,
)
from heinzel.services.install._trusted_profile import (
    core_release,
    local_profile,
    local_wheel,
    published_core,
    release_wheel,
    release_wheel_url,
)

logger = logging.getLogger(__name__)

FIX = "hz system doctor fix"
RECORD = ".heinzel-startup-state"
PROFILE = "standard-app.json"
HISTORY = "plugins.jsonl"
ARTIFACTS = "app-artifacts"
_MAX_HISTORY = 16 * 1024 * 1024
UNKNOWN_RELEASE_HOLD = timedelta(hours=24)
"""How long a core release without a published profile is not asked again."""
RETRY_HOLD, LONG_HOLD, QUICK_RETRIES = timedelta(hours=1), timedelta(hours=24), 5
"""A walk that could not finish is tried again after an hour; from the fifth time on, after a day."""
KILLED_WALKS = 2
"""Walks of one state that ended without a word (a kill) before it is held for a day."""
Published = Callable[[str], tuple[str, bytes] | None]
Wheel = Callable[[str], CoreRelease | None]
WHEEL_TIMEOUT = 15.0
"""Seconds for asking GitHub which digest the release wheel of a core from Dev or Beta has."""


def wheel_core(version: str) -> CoreRelease | None:
    """The release's own wheel of hz `version`, held to the digest GitHub names for it; None when there is none.

    What Dev and Beta installed the core from (ADR 0114): no standard-app profile names a release candidate, so
    the digest GitHub computed for the release asset is the one the proof holds the installed core to.

    Raises:
        AdoptionDeferredError: If GitHub or the release server can't be asked now (its rate limit, no network).
    """
    from heinzel.modules.system._listed_releases import DEFAULT_REPOSITORY  # noqa: PLC0415 - only for a release wheel
    from heinzel.modules.system._service import GitHubReleases  # noqa: PLC0415 - only for a release wheel

    try:
        found = GitHubReleases(DEFAULT_REPOSITORY, signed=False).release_wheel(version, WHEEL_TIMEOUT)
    except OSError as exc:
        msg = f"GitHub could not be asked for the release of hz {version} ({exc})"
        raise AdoptionDeferredError(msg) from exc
    except (TypeError, ValueError):
        return None
    if found.wheel != release_wheel_url(version):
        return None
    try:
        return release_wheel(version, found.sha256)
    except AdoptionDeferredError:
        raise
    except HeinzelError:
        return None


@dataclass(frozen=True, slots=True)
class Adoption:
    """Whether the tool was recorded again, and why not; `receipt` names what was proven."""

    adopted: bool
    reason: str = ""
    receipt: Path | None = None
    undecided: bool = False
    """Nobody could say now (no network, a lock, a gate): a later look may. Else the refusal is about the tool."""


def receipt_path(state: Path, fingerprint: str) -> Path:
    """The receipt of the adoption of the tool state `fingerprint`."""
    return state / "daemon" / f"adopted-startup-state-{fingerprint}.json"


def attempt_path(state: Path, fingerprint: str) -> Path:
    """The note that the tool state `fingerprint` was walked and not adopted."""
    return state / "daemon" / f"startup-state-attempt-{fingerprint}.json"


def gates(installation: Installation, state: Path) -> tuple[Path, ...]:
    """Every lifecycle gate, rollback copy and unfinished marker; adoption needs all of them absent."""
    daemon = state / "daemon"
    return (
        *installation_mutation_paths(installation.prefix, state),
        daemon / "handover-pending.json",
        state / "auto-update/before-update.partial",
        state / "auto-update/after-update",
    )


def _present(paths: tuple[Path, ...], tolerated: frozenset[Path] = frozenset()) -> Path | None:
    for path in paths:
        if path in tolerated:
            continue
        try:
            path.lstat()
        except FileNotFoundError:
            continue
        except OSError:
            return path
        return path
    return None


def _history(path: Path) -> dict[str, str]:
    """The requirement of each plugin the history says was added and not removed since."""
    recorded: dict[str, str] = {}
    try:
        if path.stat().st_size > _MAX_HISTORY:
            return {}
        lines = path.read_text(encoding="utf-8").splitlines()
    except (OSError, ValueError):
        return {}
    for line in lines:
        try:
            event: object = json.loads(line)
        except ValueError:
            continue
        fields = cast("dict[str, object]", event) if isinstance(event, dict) else {}
        name, action, requirement = fields.get("distribution"), fields.get("action"), fields.get("requirement")
        if not isinstance(name, str):
            continue
        if action == "add" and isinstance(requirement, str):
            recorded[name] = requirement
        elif action in {"add", "develop", "remove"}:
            recorded.pop(name, None)
    return recorded


def trust(
    data: Path, version: str, published: Published = published_core, release_core: Wheel | None = None
) -> StartupTrust:
    """What this installation already trusts for a core of `version`: its profile, the release wheel, the history.

    The wheel is the verified one in `app-artifacts` when the installed profile names this version and it is there;
    otherwise the published one of exactly this release, which must carry the digest the installed profile names
    when that names this version too. A core Dev or Beta installed from its release's own wheel (`release_core`, given
    only then) is held to that wheel instead.

    Raises:
        AdoptionDeferredError: If the release server can't be asked now.
    """
    profile = local_profile(data / PROFILE)
    if release_core is not None:
        return StartupTrust(
            core=release_core(version), artifacts=data / ARTIFACTS, profile=profile, history=_history(data / HISTORY)
        )
    local = profile.get(CORE)
    digest = local[1] if local is not None and local[0] == version else None
    wheel = None if digest is None else local_wheel(data / ARTIFACTS, digest, version)
    origin = "app-artifacts"
    if wheel is None:
        found = published(version)
        if found is not None and digest in {None, found[0]}:
            digest, wheel, origin = found[0], found[1], "release"
    core = None if wheel is None or digest is None else core_release(wheel, version, digest, origin)
    return StartupTrust(core=core, artifacts=data / ARTIFACTS, profile=profile, history=_history(data / HISTORY))


def _old_record(prefix: Path) -> str | None:
    try:
        return (prefix / RECORD).read_bytes()[:128].decode("ascii", "replace").strip()
    except OSError:
        return None


def _write(path: Path, facts: dict[str, object], status: str) -> None:
    private_write(path, json.dumps(facts | {"status": status}, indent=2, sort_keys=True) + "\n")


def adopt(  # noqa: PLR0913 - the tool, its folders, and the proof's knobs, all keyword-only
    installation: Installation,
    state: Path,
    data: Path,
    *,
    published: Published = published_core,
    now: Callable[[], datetime] = lambda: datetime.now(UTC),
    tolerated: frozenset[Path] = frozenset(),
    release_core: Wheel = wheel_core,
    recorded: bool = False,
) -> Adoption:
    """Record the tool's startup state again if, and only if, the whole proof holds; never raises.

    The caller holds the update or repair it runs in (`adopt_locked` for one that holds nothing); this is never
    called from a web request. `tolerated` names gates the caller proved abandoned and holds the lock of (the
    pending marker of a change whose owner provably ended); every other gate still refuses.

    `recorded` is for a caller that holds other evidence that hz had verified the tool in this folder: uv takes the
    record along when it makes the folder anew, as `uv tool install --force` does.
    """
    try:
        return _adopt(
            installation,
            state,
            data,
            published=published,
            now=now,
            tolerated=tolerated,
            release_core=release_core,
            recorded=recorded,
        )
    except Exception as exc:  # noqa: BLE001 - whatever it is, nothing is adopted and the update goes on to refuse
        return _refused(f"the tool could not be checked ({type(exc).__name__}: {exc})")


def adopt_restarted(installation: Installation, state: Path) -> Adoption:
    """Record the tool again if only a restart of the computer renumbered its disk; proves nothing else, never raises.

    The caller holds the lock its update would hold; the two every other change takes are taken here (`adopt_locked`).
    Nothing is asked from a server. Undecided is an answer nobody could give now: a later look may.
    """
    try:
        with MaintenanceLocks((host_maintenance_lock(installation.prefix), state / "ui/lifecycle.lock")):
            # A record that was killed half way left its marker: it goes if the tool is still the recorded one.
            clear = getattr(installation, "clear_stale_startup_pending", None)
            if callable(clear):
                clear()
            blocked, changed = _blocked(installation, state, frozenset()), None
            if blocked is None:
                blocked, changed = _restarted(installation, state, datetime.now(UTC), frozenset())
    except (HeinzelError, OSError) as exc:
        return _refused(f"the tool can't be looked at now ({exc})", undecided=True)
    except Exception as exc:  # noqa: BLE001 - as in `adopt`
        return _refused(f"the tool could not be checked ({type(exc).__name__}: {exc})")
    said = "The tool changed since it was recorded."
    return blocked or Adoption(adopted=False, reason=said, undecided=changed is None)


def adopt_locked(
    installation: Installation, state: Path, data: Path, tolerated: frozenset[Path] = frozenset()
) -> Adoption:
    """`adopt` for a caller that holds no lock (the doctor): under the host maintenance and web lifecycle locks.

    A cooperating change (an update, a plugin change, an install) that runs now holds one of them: nothing is
    attempted then, and nothing is remembered.
    """
    try:
        with MaintenanceLocks((host_maintenance_lock(installation.prefix), state / "ui/lifecycle.lock")):
            return adopt(installation, state, data, tolerated=tolerated)
    except (HeinzelError, OSError) as exc:
        return _refused(f"another installation change holds the tool ({exc})", undecided=True)


def _refused(reason: str, *, undecided: bool = False) -> Adoption:
    log_event(logger, "install.startup.adoption_refused", level=logging.WARNING, reason=reason)
    return Adoption(adopted=False, reason=f"{reason}. Run `{FIX}`.", undecided=undecided)


def _blocked(
    installation: Installation, state: Path, tolerated: frozenset[Path], *, recorded: bool = False
) -> Adoption | None:
    """Why no proof is attempted at all: no tool, a gate, or nothing to adopt; None when one may be."""
    if not installation.is_tool or not callable(getattr(installation, "prove_startup_state", None)):
        return _refused("hz does not run from a uv tool of this release")
    gate = _present(gates(installation, state), tolerated)
    if gate is not None:
        return _refused(f"an installation change is unfinished ({gate.name})", undecided=True)
    if installation.startup_state_matches():
        return Adoption(adopted=False, reason="The tool matches its verified record.")
    with suppress(FileNotFoundError):
        recorded = stat.S_ISREG((installation.prefix / RECORD).lstat().st_mode)
    if not recorded:  # a record is only ever recorded again: a tool hz never verified is not enrolled by proof
        return _refused("hz never recorded this tool")
    return None


def _note(path: Path) -> dict[str, object]:
    """The note of an earlier look at this state; empty when there is none, or it can't be read (it is then redone)."""
    try:
        found: object = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return cast("dict[str, object]", found) if isinstance(found, dict) else {}


def _time(value: object) -> datetime | None:
    try:
        return datetime.fromisoformat(value) if isinstance(value, str) else None
    except ValueError:
        return None


def _held(note: dict[str, object], moment: datetime, *, from_wheel: bool) -> str | None:
    """Why a state with this note is not walked now; None when it may be."""
    status, until, count = note.get("status"), _time(note.get("until")), note.get("count")
    if status == "walking":  # a walk that ended without a word: the process was stopped
        started = _time(note.get("at"))
        killed = isinstance(count, int) and count >= KILLED_WALKS
        until = started + LONG_HOLD if killed and started is not None else None
        status = "deferred" if killed else None
    if status == "refused" and until is None:
        return "this state of the tool was checked before and is not proven"
    # An unlabelled timed miss can be from a doctor that looked only for a standard-app profile.
    if status == "refused" and from_wheel and "source" not in note and "reason" not in note:
        return None
    if status in {"refused", "deferred"} and until is not None and until > moment:
        return f"this state of the tool was checked before and is looked at again after {until.isoformat()}"
    return None


def _record(
    installation: Installation, state: Path, fingerprint: str, tolerated: frozenset[Path]
) -> tuple[str, bool] | None:
    """Record exactly `fingerprint` unless a gate exists now; else why not, and whether that may pass by itself."""
    gate = _present(gates(installation, state), tolerated)
    if gate is not None:
        return f"an installation change started while the tool was checked ({gate.name})", True
    try:
        installation.record_startup_state(expected=fingerprint)
        if installation.startup_state_matches():
            return None
    except BlockingIOError:
        return "another installation change holds the tool", True
    except (HeinzelError, OSError) as exc:
        return str(exc), False
    return "the record did not match after it was written", False


def _from_wheel(installation: Installation, version: str) -> bool:
    """Whether the installed core is pinned to its release's own wheel."""
    pin = installation.core_pin()
    return pin is not None and pin.kind == "url" and pin.ref == release_wheel_url(version)


def _lookup(version: str, data: Path, published: Published, release_core: Wheel | None) -> StartupTrust | str:
    """What is trusted for the installed core, or why it can't be asked now."""
    try:
        return trust(data, version, published, release_core)
    except AdoptionDeferredError as exc:
        return f"the tool could not be checked now ({exc})"


def _facts(
    installation: Installation, fingerprint: str, earlier: dict[str, object], moment: datetime
) -> dict[str, object]:
    count = earlier.get("count")
    return {
        "fingerprint": fingerprint,
        "previous_record": _old_record(installation.prefix),
        "prefix": str(installation.prefix),
        "at": moment.isoformat(),
        "count": (count if isinstance(count, int) else 0) + 1,
    }


def _later(attempt: Path, facts: dict[str, object], reason: str, hold: timedelta) -> Adoption:
    """Note that nothing was learned about this state, and when it is looked at again."""
    until = datetime.fromisoformat(cast("str", facts["at"])) + hold
    _write(attempt, facts | {"reason": reason, "until": until.isoformat()}, "deferred")
    return _refused(f"{reason}; hz looks again later", undecided=True)


def _adopt(  # noqa: PLR0913 - what `adopt` takes
    installation: Installation,
    state: Path,
    data: Path,
    *,
    published: Published,
    now: Callable[[], datetime],
    tolerated: frozenset[Path] = frozenset(),
    release_core: Wheel = wheel_core,
    recorded: bool = False,
) -> Adoption:
    changed: str | None = None
    answer = _blocked(installation, state, tolerated, recorded=recorded)
    if answer is None:
        answer, changed = _restarted(installation, state, now(), tolerated)
    if answer is not None:
        return answer
    fingerprint = installation.startup_fingerprint()
    attempt = attempt_path(state, fingerprint)
    earlier, moment = _note(attempt), now()
    version = installation.installed_core_version()
    from_wheel = _from_wheel(installation, version)
    held = _held(earlier, moment, from_wheel=from_wheel)
    if held is not None:
        return _refused(held, undecided=earlier.get("status") != "refused")
    facts = _facts(installation, fingerprint, earlier, moment) | ({RESTARTED: False} if changed == fingerprint else {})
    trusted = _lookup(version, data, published, release_core if from_wheel else None)
    if isinstance(trusted, str):
        return _refused(trusted, undecided=True)
    if trusted.core is None:
        miss = {"source": "wheel" if from_wheel else "profile", "until": (moment + UNKNOWN_RELEASE_HOLD).isoformat()}
        _write(attempt, facts | miss, "refused")
        if from_wheel:
            return _refused(f"no verified release wheel is available for heinzel {version}")
        return _refused("the installed heinzel is no release whose wheel a verified profile names")
    return _walk(installation, state, trusted, facts, tolerated)


def _restarted(
    installation: Installation, state: Path, moment: datetime, tolerated: frozenset[Path]
) -> tuple[Adoption | None, str | None]:
    """Record an unchanged tool again after a restart of the computer; else None, and the state that surely is not that.

    macOS gives its disks new numbers at every start, and the record counts the disk's. Nothing needs to be proven
    from a release then: the old record itself comes out of today's bytes with another disk number. This holds for
    every tool hz verified, also one from a build that no release names. The answer hangs on the record and the bytes
    alone, so the note of this state keeps a no, and such a tool is not read for it again.
    """
    look = getattr(installation, "startup_state_restarted", None)
    if not callable(look):  # a published release's updater has its own, older installation
        return None, None
    stored = _old_record(installation.prefix)
    try:
        fingerprint = installation.startup_fingerprint()
        attempt = attempt_path(state, fingerprint)
        note = _note(attempt)
        known = note.get(RESTARTED) if note.get("previous_record") == stored else None
        if known is True and (until := _time(note.get("until"))) is not None and until > moment:
            return _refused(f"the unchanged tool is recorded again after {until.isoformat()}", undecided=True), None
        said = False if known is False else look(expected=fingerprint)
        if said is None:  # something wrote meanwhile: no answer to keep
            return None, None
        if not said:
            if note and known is None:
                _write(attempt, note | {"previous_record": stored, RESTARTED: False}, str(note.get("status")))
            return None, fingerprint
    except HeinzelError:  # the ordinary proof looks too, and says what is wrong
        return None, None
    return _record_restarted(installation, state, _facts(installation, fingerprint, note, moment), tolerated), None


def _record_restarted(
    installation: Installation, state: Path, facts: dict[str, object], tolerated: frozenset[Path]
) -> Adoption:
    """Record the unchanged tool again; what an earlier proof of the same state found stays in its receipt."""
    fingerprint = cast("str", facts["fingerprint"])
    attempt, receipt = attempt_path(state, fingerprint), receipt_path(state, fingerprint)
    proven = _note(receipt).get("proven")  # also of one whose record did not land: the proof held
    kept = cast("dict[str, object]", proven) if isinstance(proven, dict) else {}
    facts |= {"proven": kept | {RESTARTED: True}}
    _write(receipt, facts, "proven")
    failure = _record(installation, state, fingerprint, tolerated)
    if failure is None:
        _write(receipt, facts, "adopted")
        with suppress(OSError):
            attempt.unlink()
        log_event(logger, "install.startup.restarted", fingerprint=fingerprint, receipt=receipt.name)
        return Adoption(adopted=True, receipt=receipt)
    reason, passing = failure
    _write(receipt, facts | {"reason": reason}, "not-recorded")
    reason = f"the unchanged tool could not be recorded now ({reason})"
    if passing:
        return _refused(reason, undecided=True)
    hold = RETRY_HOLD if cast("int", facts["count"]) < QUICK_RETRIES else LONG_HOLD
    return _later(attempt, facts | {RESTARTED: True}, reason, hold)


def _walk(
    installation: Installation,
    state: Path,
    trusted: StartupTrust,
    facts: dict[str, object],
    tolerated: frozenset[Path] = frozenset(),
) -> Adoption:
    """Prove the state `facts` names and record it; every way out leaves the note and the receipt that say which."""
    fingerprint = cast("str", facts["fingerprint"])
    attempt, receipt = attempt_path(state, fingerprint), receipt_path(state, fingerprint)
    _write(attempt, facts, "walking")
    try:
        proven = installation.prove_startup_state(
            trusted,
            expected=fingerprint,
            gate=lambda: found.name if (found := _present(gates(installation, state), tolerated)) else None,
        )
    except AdoptionDeferredError as exc:
        attempt.unlink()
        return _refused(f"the tool could not be checked now ({exc})", undecided=True)
    except (AdoptionRefusedError, ValueError) as exc:  # definite: these bytes are not a provable tool
        _write(attempt, facts | {"reason": str(exc)}, "refused")
        return _refused(f"the tool is not proven ({exc})")
    except Exception as exc:  # noqa: BLE001 - nothing was learned about this state: looked at again later
        hold = RETRY_HOLD if cast("int", facts["count"]) < QUICK_RETRIES else LONG_HOLD
        return _later(attempt, facts, f"the tool could not be checked ({type(exc).__name__}: {exc})", hold)
    facts = facts | {"proven": proven}
    # The receipt exists before the record, so no adopted record is ever without one; it says whether it landed.
    _write(receipt, facts, "proven")
    failure = _record(installation, state, fingerprint, tolerated)
    if failure is None:
        _write(receipt, facts, "adopted")
        with suppress(OSError):  # the tool is adopted and its receipt says so; a note that stays is only read again
            attempt.unlink()
        log_event(
            logger, "install.startup.adopted", level=logging.WARNING, fingerprint=fingerprint, receipt=receipt.name
        )
        return Adoption(adopted=True, receipt=receipt)
    reason, passing = failure
    _write(receipt, facts | {"reason": reason}, "not-recorded")
    if not passing:
        return _later(attempt, facts, f"the proven tool could not be recorded ({reason})", RETRY_HOLD)
    attempt.unlink()
    return _refused(f"the proven tool could not be recorded now ({reason})", undecided=True)


RESTARTED = "restarted"
"""In a note and a receipt: whether the record is of the same files before a restart of the computer."""
