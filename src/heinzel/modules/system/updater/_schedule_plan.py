"""The update plan as data: what was found, the countdown, postponements, failures and the status the app shows."""

import re
import threading
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any, Literal, cast

from packaging.version import InvalidVersion, Version
from pydantic import BaseModel, Field, JsonValue

from heinzel.services.core import _earlier_channel
from heinzel.services.install._channels import shown_version

ACCEPTANCE_EVENT = "web.auto_update.acceptance"
"""Once per check of a newer hz old enough to install: whether its release was accepted (ADR 0138)."""

CHECK_EVERY = timedelta(minutes=30)
"""How often the server asks for newer releases."""
DEV_CHECK_EVERY = timedelta(minutes=1)
"""How often a server on Dev asks, so a new release, hz or plugin, installs a minute after it is published
(ADR 0137 and 0114, amended 18 Dec). None of it spends GitHub's anonymous REST budget of 60 requests an hour: hz
itself is found on PyPI (kept with its ETag, so an unchanged answer is a `304`) and github.com's download redirect
(`_release_index`), its acceptance marker is one asset download; each plugin from the index is one GET of PyPI; a
tagged plugin's tags come from an anonymous `git ls-remote`. Only a new release is asked further, through the
person's `gh` login, kept for ten minutes (`_gh_kept.gh_keeps`): its commit, its GitHub Release and, for an index
plugin, that Release's files."""
DEV_JITTER = timedelta(seconds=15)
"""At most this much is added to each check on Dev at random."""


RECHECK_GAP = timedelta(seconds=60)
"""The least time between two looks that people ask for: a press of Check now never hammers GitHub or PyPI."""
JITTER = timedelta(minutes=5)
"""At most this much is added to each check at random, so many installations don't ask at the same second."""
FIRST_CHECK = (timedelta(minutes=1), timedelta(minutes=5))
"""The first check comes this long after start, at random within the range."""
COUNTDOWN = timedelta(seconds=30)
"""The warning every window gets before an update applies."""
MEETING = "a meeting countdown"
"""What holds a restart off, by name, while a countdown is on screen or about to be."""
POSTPONE = timedelta(hours=1)
"""How far one click on Postpone moves the apply time."""
RETRY_AFTER_FAILURE = timedelta(hours=6)
"""The earliest next attempt after a failed one."""
LONGEST_WAIT = timedelta(hours=24, minutes=5)
"""The longest wait hz plans itself is a day (`_schedule_slow`), and a clock is put right by minutes; each Postpone
adds an hour. A time further ahead can't be real: the clock was ahead when it was set, and the plan would otherwise
wait for that time, a year if need be."""
DOWNLOAD_RETRY = timedelta(minutes=5)
"""The next attempt after one that couldn't download the update; each in a row doubles it, up to six hours."""
REST = timedelta(hours=12)
"""On Stable: at least this long passes between an automatic update and the next one (`_schedule_calm`)."""
NOT_THERE_RETRY = (timedelta(minutes=5), timedelta(minutes=10), timedelta(minutes=20), timedelta(hours=1))
"""The next attempts while the package index doesn't list an announced release yet; the last one repeats."""
TIMEOUT = 10.0
"""Seconds a release source may take per network operation."""
STEP_SECONDS = 1.0
"""How often the server looks at its plan."""
RELOAD_RETRY = timedelta(minutes=1)
"""How soon a server that runs an older hz than is installed looks again, when work held off its restart."""
FILENAME = "auto-update.json"

UPDATE_MODULE, UPDATE_OPERATION, RECOVER_OPERATION = "system", "apply-announced", "recover-announced"
PROVE_OPERATION = "prove-left"
"""Makes up for the proof an update still owes (`_left_proof`); the updater asks it at a check, while one is owed."""
REPAIR_OPERATION = ("system.plugin", "repair")
"""Installs the plugins an installed plugin requires but lacks; the updater asks it when nothing else is due."""

type Phase = Literal["off", "idle", "waiting", "countdown", "applying"]


@dataclass
class Plan:
    """What is pending and when it applies; pure data, changed only by the functions below."""

    core: str | None = None
    """The newer hz release, if any."""
    plugins: dict[str, str] = field(default_factory=dict[str, str])
    """Plugins with a newer release, by distribution, mapped to it."""
    window_at: datetime | None = None
    """The earliest time the countdown may start; None when nothing is pending."""
    apply_at: datetime | None = None
    """When the running countdown ends and the update applies; None when no countdown runs."""
    postponements: int = 0
    retry_at: datetime | None = None
    """No attempt before this, after a failure."""
    message: str | None = None
    """One plain message for the person: an update that worked or failed."""
    applying: bool = False
    """The update runs now."""
    restarting_to: str | None = None
    """The version a restart in place is expected to load, saved before restarting."""
    commit: str | None = None
    """The commit the announced hz release's tag named when it was announced; checked once it is installed."""
    refused: dict[str, Any] | None = None
    """News that was installed but didn't start, and was put back: never applied again; newer news is."""
    refused_reason: str | None = None
    """Why, in one short line. A refusal without one is from hz 0.9.99rc33 or older, which took a slow start on a busy
    computer for a broken one: it is forgotten once, so that news gets one more try under today's rule."""
    refused_core: str | None = None
    """The hz release that was refused last: not tried again with other plugins either, while those go on without it."""
    refused_core_reason: str | None = None
    refused_tool: str | None = None
    """Only when a plugin updated by hand stood in its way: the tool as it was then. Another one is a new chance."""
    failed_on: str | None = None
    """The hz version that was running when `message` reported a failure; another version makes it history."""
    failed_target: str | None = None
    """The failed core target, retained even if a later release check temporarily holds it."""
    plugin_commits: dict[str, str] = field(default_factory=dict[str, str])
    """For announced plugins pinned to a GitHub commit: the commit their release tag named when announced."""
    plugin_cutoffs: dict[str, str] = field(default_factory=dict[str, str])
    """For plugins that install at once on Dev: the upload time (RFC 3339) of the last file the check verified;
    the install resolves nothing newer (ADR 0137, amended 13 Dec)."""
    followed: list[str] = field(default_factory=list[str])
    """Plugins pinned to a GitHub commit whose release tags the last check could read: not updated by hand."""
    held_plugins: list[str] = field(default_factory=list[str])
    """One line per plugin release the last check held back: still too new, or another plugin can't move with it."""
    core_held: str | None = None
    """A newer hz release the last check held back: not accepted (yet), or too new."""
    core_held_reason: str | None = None
    """Why `core_held` waits, in plain words, and from when it installs; None for stable's acceptance wait."""
    digest: str | None = None
    """On Dev and Beta: the sha256 of the announced hz release's wheel as announced; asked again before installing."""
    seen_version: str | None = None
    """On Dev and Beta: the newest release this installation saw there; `seen_digest` is its wheel's digest then."""
    seen_digest: str | None = None
    """The first digest of `seen_version`'s wheel: another one later holds that release for good (ADR 0114)."""
    earlier: bool = False
    """The file also keeps the names an earlier hz knows, which can still be put back (`_earlier_names`)."""
    failed_at: datetime | None = None
    """When the last automatic update failed; None once one worked (zeqvc)."""
    failed_reason: str | None = None
    """Why it failed, one short sentence without paths (`failure_reason`)."""
    blocked: str | None = None
    """Why the pending news waits for the person's choice about a plugin: said once, and nothing counts down."""
    failed_gate: bool = False
    """The failure was another installation change's gate that stayed past `BUSY_LIMIT`: once it is gone (a doctor
    fix or a reinstall archived it), the six hours no longer apply (4d0pr)."""
    failed_tool: str | None = None
    """The installed tool's startup fingerprint when the update failed: a different one later (a reinstall, a repair)
    means the failure was about another tool, so the six hours no longer apply (4d0pr)."""

    failed_handover: str | None = None
    """ID of the mutation-bound handover after a verified plugin rollback, awaiting a fresh daemon observation."""
    failed_downloads: int = 0
    """Attempts in a row that couldn't download the update; any other outcome ends the row."""
    not_there: int = 0
    """Attempts in a row that found an announced release not in the package index yet; other news starts afresh."""
    slow_starts: int = 0
    """Trial starts in a row that didn't get there, though nothing proved them broken (`_schedule_slow`)."""
    calm_by: datetime | None = None
    """After slow starts: until then the next try waits for a less busy computer."""
    trial: dict[str, Any] | None = None
    """How the trial start went that the last failure is about: `TrialStart` with its version and time."""
    updated_at: datetime | None = None
    """When the last automatic update worked, which restarted hz."""
    calm_from: datetime | None = None
    """On Stable: from when plugins alone may restart hz; None when they need not wait (`_schedule_calm`)."""
    calm_core: datetime | None = None
    """When an hz release that is still too new will be old enough: the plugins then go with it."""
    handover_retry_until: datetime | None = None
    """A recovery already enabled one early retry in this failure window. Further failures wait as usual."""

    @property
    def pending(self) -> bool:
        """Whether anything newer is waiting to be installed."""
        return self.core is not None or bool(self.plugins)

    def opens(self, now: datetime) -> bool:
        """Whether the countdown runs, or may start at `now` if nothing holds it off."""
        return self.pending and (self.apply_at is not None or self.window_at is None or now >= self.window_at)

    def expired(self, running: str, now: datetime) -> bool:
        """Whether the failure kept is history: its version is older than `running`, or its retry time passed."""
        old = self.failed_on is not None and _older(self.failed_on, running)
        return old or (self.retry_at is not None and self.retry_at <= now)

    def expire(self, running: str, now: datetime) -> bool:
        """Forget a failure that is `expired`; `failed_at` and `failed_reason` stay for the pane.

        "It will try again in 6 hours" is no longer true once `retry_at` passed: the attempt is due, and the news
        keeps its own window. Returns whether anything went.
        """
        if not self.expired(running, now):
            return False
        self.clear_retry()
        return True

    def clear_retry(self) -> None:
        """End the failure wait while keeping its time and reason for the Updates pane."""
        self.retry_at = self.message = self.failed_on = self.failed_target = None
        self.failed_gate, self.failed_tool, self.failed_handover = False, None, None

    def to_json(self) -> dict[str, Any]:
        """The plan as JSON for the state file."""

        def stamp(value: datetime | None) -> str | None:
            return value.isoformat() if value else None

        saved = {
            "core": self.core,
            "plugins": self.plugins,
            "window_at": stamp(self.window_at),
            "apply_at": stamp(self.apply_at),
            "postponements": self.postponements,
            "retry_at": stamp(self.retry_at),
            "message": self.message,
            "restarting_to": self.restarting_to,
            "refused": self.refused,
            "refused_reason": self.refused_reason,
            "refused_core": self.refused_core,
            "refused_core_reason": self.refused_core_reason,
            "refused_tool": self.refused_tool,
            "commit": self.commit,
            "failed_on": self.failed_on,
            "failed_target": self.failed_target,
            "plugin_commits": self.plugin_commits,
            "plugin_cutoffs": self.plugin_cutoffs,
            "followed": self.followed,
            "held_plugins": self.held_plugins,
            "core_held": self.core_held,
            "core_held_reason": self.core_held_reason,
            "digest": self.digest,
            "seen_version": self.seen_version,
            "seen_digest": self.seen_digest,
            "failed_at": stamp(self.failed_at),
            "failed_reason": self.failed_reason,
            "blocked": self.blocked,
            "failed_gate": self.failed_gate,
            "failed_tool": self.failed_tool,
            "failed_handover": self.failed_handover,
            "failed_downloads": self.failed_downloads,
            "handover_retry_until": stamp(self.handover_retry_until),
            "not_there": self.not_there,
            "slow_starts": self.slow_starts,
            "calm_by": stamp(self.calm_by),
            "trial": self.trial,
            "updated_at": stamp(self.updated_at),
            "calm_from": stamp(self.calm_from),
            "calm_core": stamp(self.calm_core),
        }
        return _earlier_channel.beside(saved) if self.earlier else saved

    @classmethod
    def from_json(cls, data: object, *, fresh: bool = False) -> "Plan":
        """A plan from the state file; anything unreadable starts afresh; `fresh` at a server's start."""
        if not isinstance(data, dict):
            return cls()
        values: dict[str, Any] = dict(data)  # pyright: ignore[reportUnknownArgumentType] - free-form JSON

        def when(name: str) -> datetime | None:
            value = values.get(name)
            try:
                parsed = datetime.fromisoformat(value) if isinstance(value, str) else None
            except ValueError:
                return None
            return parsed if parsed is None or parsed.tzinfo else parsed.replace(tzinfo=UTC)

        def text(name: str) -> str | None:
            value = values.get(name)
            return value if isinstance(value, str) else None

        found_plugins: object = values.get("plugins")
        plugins = (
            {str(k): str(v) for k, v in found_plugins.items()}  # pyright: ignore[reportUnknownVariableType, reportUnknownArgumentType]
            if isinstance(found_plugins, dict)
            else {}
        )

        def texts(name: str) -> list[str]:
            value: object = values.get(name)
            return [str(item) for item in cast("list[object]", value)] if isinstance(value, list) else []

        found_commits: object = values.get("plugin_commits")
        commits = (
            {str(k): str(v) for k, v in cast("dict[object, object]", found_commits).items()}
            if isinstance(found_commits, dict)
            else {}
        )
        found_cutoffs: object = values.get("plugin_cutoffs")
        cutoffs = (
            {str(k): str(v) for k, v in cast("dict[object, object]", found_cutoffs).items()}
            if isinstance(found_cutoffs, dict)
            else {}
        )
        count, downloads = values.get("postponements"), values.get("failed_downloads")
        absent = values.get("not_there")
        slow, trial, why = values.get("slow_starts"), values.get("trial"), text("refused_reason")
        return cls(
            core=text("core"),
            plugins=plugins,
            window_at=when("window_at"),
            # A countdown never survives a restart: the windows must see it again. Another server's countdown does.
            apply_at=None if fresh else when("apply_at"),
            postponements=count if isinstance(count, int) and count >= 0 else 0,
            retry_at=when("retry_at"),
            message=text("message"),
            restarting_to=text("restarting_to"),
            refused=_news(values.get("refused")) if why else None,
            refused_reason=why,
            refused_core=text("refused_core"),
            refused_core_reason=text("refused_core_reason"),
            refused_tool=text("refused_tool"),
            commit=text("commit"),
            failed_on=text("failed_on"),
            failed_target=text("failed_target"),
            plugin_commits=commits,
            plugin_cutoffs=cutoffs,
            followed=texts("followed"),
            held_plugins=texts("held_plugins"),
            failed_at=when("failed_at"),
            failed_reason=text("failed_reason"),
            blocked=text("blocked"),
            failed_gate=values.get("failed_gate") is True,
            failed_tool=text("failed_tool"),
            failed_handover=text("failed_handover"),
            failed_downloads=downloads if type(downloads) is int and downloads >= 0 else 0,
            handover_retry_until=when("handover_retry_until"),
            not_there=absent if type(absent) is int and absent >= 0 else 0,
            slow_starts=slow if type(slow) is int and slow >= 0 else 0,
            calm_by=when("calm_by"),
            trial=cast("dict[str, Any]", trial) if isinstance(trial, dict) else None,
            updated_at=when("updated_at"),
            calm_from=when("calm_from"),
            calm_core=when("calm_core"),
            core_held=text("core_held"),
            core_held_reason=text("core_held_reason"),
            digest=text("digest"),
            seen_version=_earlier_channel.seen(values, "seen_version"),
            seen_digest=_earlier_channel.seen(values, "seen_digest"),
            earlier=_earlier_channel.in_plan(values),
        )


def _news(value: object) -> dict[str, Any] | None:
    if not isinstance(value, dict):
        return None
    news = cast("dict[str, Any]", value)
    plugins: object = news.get("plugins")
    core: object = news.get("core")
    return {
        "core": core if isinstance(core, str) else None,
        "plugins": {str(k): str(v) for k, v in cast("dict[object, object]", plugins).items()}
        if isinstance(plugins, dict)
        else {},
    }


def found(plan: Plan, core: str | None, plugins: dict[str, str], now: datetime) -> None:
    """Record what a check found. The same news keeps its times; new news waits for its own window.

    News that was put back after it didn't start counts as no news, so the same broken release is never retried.
    """
    if plan.refused == {"core": core, "plugins": dict(plugins)}:
        core, plugins = None, {}
    if core == plan.core and plugins == plan.plugins:
        return
    first_news = not plan.pending or plan.blocked is not None
    plan.failed_handover = None  # a receipt for a former selection cannot shorten this one's retry
    plan.core, plan.plugins = core, dict(plugins)
    plan.blocked = None  # other news is tried once
    if core is None and not plugins:
        plan.window_at = plan.apply_at = None
        plan.postponements = 0
        return
    if plan.not_there:  # the wait was for another release
        plan.not_there = 0
        plan.window_at = min(plan.window_at or now, now + NOT_THERE_RETRY[0])
    if first_news:
        plan.window_at = max(now, plan.retry_at) if plan.retry_at else now
        plan.apply_at = None
        plan.postponements = 0


def refuse(plan: Plan, news: dict[str, Any], why: str | None, tool: str | None) -> None:
    """Never try `news` again, nor the hz in it with other plugins; `tool`: the installation, if that may change it."""
    plan.refused, plan.refused_reason = {"core": news["core"], "plugins": news["plugins"]}, why
    if news["core"] is not None:
        plan.refused_core, plan.refused_core_reason, plan.refused_tool = news["core"], why, tool


def forget_refusal(plan: Plan) -> None:
    """The refused hz is history, with the report of its trial: a newer one runs, or what stood in its way is gone."""
    if plan.trial is not None and plan.trial.get("version") == plan.refused_core:
        plan.trial = None
    plan.refused = plan.refused_reason = plan.refused_core = plan.refused_core_reason = plan.refused_tool = None


def step(plan: Plan, now: datetime, *, busy: bool) -> bool:
    """Advance the plan to `now`; True when the update should apply now.

    The countdown starts only when nothing is busy, and work that starts during it cancels it until all is idle again,
    when a fresh countdown warns every window once more.
    """
    if not plan.pending or plan.applying or plan.window_at is None or plan.blocked is not None:
        return False
    _end_far_waits(plan, now)
    if plan.retry_at is not None and now < plan.retry_at:
        plan.apply_at = None
        return False
    if plan.apply_at is None:
        if now >= plan.window_at and not busy:
            plan.apply_at = now + COUNTDOWN
        return False
    if busy:
        plan.apply_at = None
        plan.window_at = now
        return False
    return now >= plan.apply_at


def _end_far_waits(plan: Plan, now: datetime) -> None:
    """A wait until a time beyond `LONGEST_WAIT` ends after the longest real wait, 6 hours."""
    if plan.retry_at is not None and plan.retry_at - now > LONGEST_WAIT:
        plan.retry_at = now + RETRY_AFTER_FAILURE
    if plan.window_at is not None and plan.window_at - now > LONGEST_WAIT + plan.postponements * POSTPONE:
        plan.window_at = now + RETRY_AFTER_FAILURE


def postpone(plan: Plan, now: datetime) -> None:
    """Move the apply time one hour later; the countdown comes back 30 seconds before it."""
    if not plan.pending or plan.applying:
        return
    due = plan.apply_at or max(now + COUNTDOWN, (plan.window_at or now) + COUNTDOWN)
    plan.apply_at = None
    plan.window_at = due + POSTPONE - COUNTDOWN
    plan.postponements += 1


def block(plan: Plan, why: str) -> None:
    """Keep the news and say once why it waits; nothing counts down or retries until that changes."""
    plan.blocked = plan.message = why
    plan.applying = False
    plan.apply_at = plan.restarting_to = plan.retry_at = None
    plan.postponements = 0


def unblock(plan: Plan, now: datetime) -> None:
    """What the news waited for is gone: it waits for its window again."""
    plan.blocked = plan.message = None
    plan.window_at = now


def failed(plan: Plan, message: str, now: datetime, running: str | None = None, reason: str | None = None) -> None:
    """Keep the news, wait at least six hours, and say what happened once, naming the version still `running`.

    The failure's time and `reason` (else `message`) stay until an update works, for the Updates pane and the log.
    """
    plan.failed_at = now
    plan.failed_reason = failure_reason(reason or message)
    plan.failed_on = running
    plan.failed_target = plan.core or running
    plan.applying = False
    plan.apply_at = None
    plan.restarting_to = None
    plan.retry_at = now + RETRY_AFTER_FAILURE
    plan.window_at = plan.retry_at
    plan.message = message
    plan.failed_gate, plan.failed_tool, plan.failed_handover = False, None, None
    plan.failed_downloads = plan.slow_starts = plan.not_there = 0
    plan.calm_by = plan.trial = None


def download_failed(plan: Plan, reason: str, now: datetime, running: str) -> None:
    """As `failed`, for an update that couldn't be downloaded: nothing was installed, so it is tried again soon."""
    downloads, slow, calm, trial = plan.failed_downloads + 1, plan.slow_starts, plan.calm_by, plan.trial
    wait = min(DOWNLOAD_RETRY * 2 ** min(downloads - 1, 16), RETRY_AFTER_FAILURE)
    failed(plan, download_message(running, wait), now, running, reason)
    plan.retry_at = plan.window_at = now + wait
    plan.failed_downloads = downloads
    plan.slow_starts, plan.calm_by, plan.trial = slow, calm, trial  # nothing was tried, so that row goes on


def not_there_yet(plan: Plan, releases: list[str], now: datetime) -> timedelta:
    """An announced release isn't in the package index yet: no failure, nothing was changed. Returns the wait."""
    wait = NOT_THERE_RETRY[min(plan.not_there, len(NOT_THERE_RETRY) - 1)]
    plan.not_there += 1
    plan.applying, plan.apply_at, plan.window_at = False, None, now + wait
    names = ", ".join(release.replace("==", " ") for release in releases)
    again = f"{round(wait.total_seconds() / 60)} minutes" if wait < NOT_THERE_RETRY[-1] else "an hour"
    plan.message = (
        f"Just published: the package index doesn't have {names} everywhere yet. Nothing was changed; it is tried "
        f"again in {again}."
    )
    return wait


_SUCCESS = "hz is up to date: {version}, updated automatically."
_SUCCEEDED = re.compile(re.escape(_SUCCESS).replace(re.escape("{version}"), "(.+)"))


def success_message(running: str) -> str:
    """The one plain message after an update that worked."""
    return shown_version(_SUCCESS.format(version=running))


def done(plan: Plan, message: str) -> None:
    """Forget what was pending after an update that worked, keeping the message that says so and what is followed.

    An hz that was refused stays so: only plugins were updated beside it (`settle` forgets it once hz is newer).
    """
    kept = {name: getattr(plan, name) for name in ("earlier", "refused_core", "refused_core_reason", "refused_tool")}
    if plan.trial is not None and plan.refused_core is not None and plan.trial.get("version") == plan.refused_core:
        kept["trial"] = plan.trial  # the doctor still says why
    plan.__dict__.update(Plan(message=message, followed=list(plan.followed), **kept).__dict__)


def settle(plan: Plan, running: str, now: datetime) -> None:
    """At a server's start: forget what the installation already has, and what another version reported.

    An unread success message naming another version than `running` is no longer true, so it goes.

    hz may have been updated by other means since (`hz system update`, the footer, another server): news of a release
    that is not newer than `running` is done, and its failure, or one reported while another version ran, is history.
    A failure without a recorded version is history once its news is, or no news is left: older state files didn't
    record one.
    """
    if plan.applying or plan.restarting_to is not None:
        return
    succeeded = _SUCCEEDED.fullmatch(plan.message or "")
    if succeeded and succeeded[1] != shown_version(running):
        plan.message = None
    if plan.refused_core is not None and not_newer(plan.refused_core, running):
        forget_refusal(plan)
    done_news = plan.core is not None and not_newer(plan.core, running)
    if done_news:
        plan.core, plan.commit, plan.digest = None, None, None
        plan.slow_starts, plan.calm_by, plan.trial = 0, None, None
        if not plan.plugins:
            plan.window_at = plan.apply_at = None
            plan.postponements = 0
    stale = plan.failed_on is not None and _older(plan.failed_on, running)
    legacy = plan.failed_on is None and (done_news or not plan.pending)  # older files; no news left to retry
    if plan.retry_at is not None and (stale or legacy):
        plan.clear_retry()
        if plan.pending:  # other news, e.g. a plugin, waits only for its own window again
            plan.window_at = now
    elif stale:
        plan.failed_on = None
    plan.expire(running, now)


def _older(version: str, running: str) -> bool:
    try:
        return Version(version) < Version(running)
    except InvalidVersion:
        return version != running


def not_newer(release: str, running: str) -> bool:
    try:
        return Version(release) <= Version(running)
    except InvalidVersion:
        return False


_PATH = re.compile(r"(?:~|\.{1,2})?/[^\s'\"`,;:()]+")
"""An absolute, home or relative path in a failure's words."""
REASON_LENGTH = 200


def failure_reason(words: str) -> str:
    """A failure's words as one short line for the person: paths become `a file`, at most `REASON_LENGTH` chars."""
    line = " ".join(_PATH.sub("a file", words).split())
    return line if len(line) <= REASON_LENGTH else line[: REASON_LENGTH - 1].rstrip() + "\u2026"


def failure_message(running: str) -> str:
    """The one plain message after a failed attempt."""
    return (
        f"The automatic update didn't work, so hz {shown_version(running)} keeps running as before. "
        "It will try again in 6 hours; to update now, use Update in the footer."
    )


def no_copy_message(why: str) -> str:
    """The one plain message after an attempt that found no place for its copy: why, and when it is tried again."""
    return f"{why.removesuffix('.')}; hz tries again in {round(RETRY_AFTER_FAILURE.total_seconds() / 3600)} hours."


def download_message(running: str, wait: timedelta) -> str:
    """The one plain message after an attempt that couldn't download the update."""
    minutes = round(wait.total_seconds() / 60)
    when = f"{minutes} minutes" if minutes < 2 * 60 else f"about {round(minutes / 60)} hours"
    return (
        f"The update couldn't be downloaded, so hz {shown_version(running)} keeps running as before. "
        f"It will try again in {when}; to update now, use Update in the footer."
    )


class PluginHold(BaseModel):
    """One installed plugin that automatic updates leave alone, and why, in the words the Updates pane needs."""

    name: str = Field(description="The plugin's distribution name.")
    why: Literal["pinned", "source", "kept"] = Field(
        description="pinned: someone holds it to one version; source: it is installed from git, a folder or a URL; "
        "kept: you keep it as installed (`hz system keep`)."
    )
    version: str | None = Field(default=None, description="The version a pinned plugin is held to.")
    how: Literal["commit", "unread", "git", "folder", "link"] | None = Field(
        default=None,
        description="Where a source plugin comes from: git, a folder or a URL; commit: one commit of a repository "
        "that was read and tags no release; unread: one commit of a repository that couldn't be read.",
    )
    reason: str | None = Field(default=None, description="Why an unread repository couldn't be read.")


class UpdateFailure(BaseModel):
    """When the last automatic update failed and why, in one short line without paths."""

    at: datetime = Field(description="When it failed.")
    reason: str = Field(description="Why, in one short line without paths.")

    @classmethod
    def of(cls, at: datetime | None, reason: str | None) -> "UpdateFailure | None":
        """The failure a plan keeps, or None when it keeps none."""
        return cls(at=at, reason=reason) if at is not None and reason is not None else None


class AutoUpdateStatus(BaseModel):
    """What every window shows about automatic updates; the server's plan, never a browser's."""

    enabled: bool = Field(description="Whether automatic updates are on and can work here.")
    reason: str | None = Field(description="Why they can't work here, in plain words; none when they can.")
    phase: Phase = Field(description="off, idle (nothing newer), waiting, countdown or applying.")
    version: str = Field(description="The hz version this server loaded.")
    core: str | None = Field(description="The newer hz release that will be installed, if any.")
    plugins: dict[str, str] = Field(description="Plugins that will be updated, mapped to their new version.")
    seconds_left: int | None = Field(description="Seconds until the update applies, while the countdown runs.")
    apply_at: datetime | None = Field(description="When the update applies, while the countdown runs.")
    next_window_at: datetime | None = Field(description="When the next countdown may start, while waiting.")
    postponements: int = Field(description="How often the update has been put off.")
    message: str | None = Field(description="One plain message about the last automatic update.")
    update_app: bool = Field(
        default=False, description="Whether `message` is that the Mac app stays behind; a button then updates it."
    )
    development: str | None = Field(
        default=None,
        description="Why this hz runs for development, so it never updates itself and both switches are disabled.",
    )
    by_hand: list[str] = Field(
        default_factory=list[str],
        description="Installed plugins from git, a folder or a URL, which only a person updates; not those pinned to "
        "a GitHub commit whose repository tags their releases.",
    )
    plugins_held: list[str] = Field(
        default_factory=list[str],
        description="What waits of the plugins, one line each: the release that comes next and the newest one while "
        "they are too new for `auto_update_plugin_min_age_hours` (with when they install), or a release that another "
        "plugin or hz does not allow.",
    )
    core_held: str | None = Field(
        default=None,
        description="A newer hz release automatic updates hold back because it is not accepted yet or too new; an "
        "older one may install before it (`core`). Installing it by hand (`hz system update`) still works.",
    )
    core_held_reason: str | None = Field(
        default=None,
        description="Why automatic updates hold `core_held` back, in plain words, with when it installs if it is too "
        "new; None on stable while it is not accepted.",
    )
    blocked: str | None = Field(
        default=None,
        description="Why the news that waits is not installed until a person acts (a plugin that can't be read, say). "
        "It stays after its message was dismissed, until the cause is gone.",
    )
    holds: list[PluginHold] = Field(
        default_factory=list[PluginHold],
        description="Every installed plugin automatic updates leave alone, with the reason; by_hand lists the "
        "source installs among them.",
    )
    checked_at: datetime | None = Field(
        default=None, description="When this server last looked for hz and plugin news; None before its first look."
    )
    core_checked: bool | None = Field(
        default=None, description="Whether the last look at hz releases got an answer; None before the first look."
    )
    plugins_checked: bool | None = Field(
        default=None, description="Whether the last look at plugin releases got an answer; None before the first look."
    )
    held: str | None = Field(
        default=None,
        description="The one line both switches show, disabled, when the setting can't turn updates on here: "
        "development, or update checks off.",
    )
    error: str | None = Field(
        default=None,
        description="Why the last look for news or the last automatic update failed, in the words the failure gave; "
        "None when the last look and the last update went well.",
    )
    last_failure: UpdateFailure | None = Field(
        default=None,
        description="The last automatic update that failed, kept across restarts until one works; None after a "
        "success or before any failure.",
    )


def plan_phase(plan: Plan, reason: str | None) -> Phase:
    """The phase every window shows for `plan`."""
    if reason is not None:
        return "off"
    if plan.applying or plan.restarting_to:
        return "applying"
    if plan.apply_at is not None:
        return "countdown"
    return "waiting" if plan.pending else "idle"


class Activity:
    """Requests that change state and are still running in this server: a chat answer, an install."""

    def __init__(self) -> None:
        """Nothing running yet."""
        self._lock = threading.Lock()
        self._running: dict[str, int] = {}
        self.count = 0
        """How many requests began so far: one more means that someone uses hz."""

    def enter(self, what: str = "a request") -> None:
        """One more request is running; `what` names it (`POST /api/...`) for the log."""
        with self._lock:
            self._running[what] = self._running.get(what, 0) + 1
            self.count += 1

    def leave(self, what: str = "a request") -> None:
        """One request finished."""
        with self._lock:
            count = self._running.get(what, 0) - 1
            if count > 0:
                self._running[what] = count
            else:
                self._running.pop(what, None)

    @property
    def busy(self) -> bool:
        """Whether any is running."""
        with self._lock:
            return bool(self._running)

    def running(self) -> list[str]:
        """What is running, by name, for the log."""
        with self._lock:
            return sorted(self._running)


def check_answer(
    plan: Plan, reason: str | None, calm: list[str], *, waiting: bool, at: datetime
) -> dict[str, JsonValue]:
    """The next check, why there is none, and what is held, for `hz system update` (`Schedule.check_schedule`)."""
    holds: list[JsonValue] = [*calm, *plan.held_plugins]
    if plan.core_held is not None:
        accepting = (
            f"hz {shown_version(plan.core_held)} waits: it has not passed its acceptance tests yet; "
            "it installs itself once it has."
        )
        holds.insert(0, plan.core_held_reason or accepting)
    if reason is None and waiting:
        reason = "The web server has not scheduled its next check yet."
    return {
        "next_update_check": None if reason is not None else at.isoformat(),
        "update_check_hold": reason,
        "update_holds": holds,
    }
