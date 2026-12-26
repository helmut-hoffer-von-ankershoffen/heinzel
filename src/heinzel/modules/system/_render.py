"""How the CLI head presents system results."""

__lazy_modules__ = [
    "heinzel.modules.system._models",
    "heinzel.modules.system.updater._plugin_standing",
]

import json
from typing import TYPE_CHECKING, Any, cast

from packaging.version import InvalidVersion, Version
from rich.console import Group, RenderableType
from rich.markup import escape
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

from heinzel.kernel._desktop_app import label
from heinzel.modules.system._models import (
    ChannelReport,
    KeptReport,
    ModuleInfo,
    ReleaseCheck,
    SystemInfo,
    ToolReference,
    UpdateResult,
)
from heinzel.modules.system.updater._plugin_standing import standing
from heinzel.services.install import _channels

if TYPE_CHECKING:  # read only through attributes: an hz updated in place renders with the old models (see below)
    from heinzel.kernel import HeadRefresh
    from heinzel.modules.system._models import AutomaticUpdates, PluginUpdate, UpdatePlan


def render_modules(modules: list[ModuleInfo]) -> RenderableType:
    """A table of modules and their lets."""
    table = Table(title="Modules")
    for column in ("Module", "Summary", "Distribution", "Lets"):
        table.add_column(column, overflow="fold")
    for info in modules:
        lets = "\n".join(f"{kind}: {', '.join(names)}" for kind, names in info.lets.items())
        distribution = "built-in" if info.builtin else f"{info.distribution} {info.version}"
        if not info.builtin and (where := info.installed_from or info.repository):
            distribution += f"\n{where}"
        table.add_row(Text(info.qualname), Text(info.summary), Text(distribution), Text(lets))
    return table


def render_info(info: SystemInfo) -> RenderableType:
    """An overview panel, the modules, plugin errors and the module sections."""
    overview = Table(show_header=False, box=None)
    overview.add_column(style="bold cyan", overflow="fold")
    overview.add_column(overflow="fold")
    overview.add_row("Heinzelmännchen", info.version)
    if info.repository:
        overview.add_row("Repository", Text(info.repository))
    if info.latest_release:
        overview.add_row("Latest release", info.latest_release)
    overview.add_row("Python", f"{info.python_version} ({info.python_executable})")
    overview.add_row("Platform", info.platform)
    for key, value in info.settings.items():
        overview.add_row(f"HZ_{key.upper()}", Text(json.dumps(value) if not isinstance(value, str) else value))
    parts: list[RenderableType] = [Panel(overview, title="Heinzelmännchen", expand=False), render_modules(info.modules)]
    parts.extend(
        Panel(Text(error, style="red"), title=escape(f"Plugin failed to load: {name}"), expand=False)
        for name, error in info.plugin_errors.items()
    )
    for qualname, section in info.sections.items():
        table = Table(show_header=False, box=None)
        table.add_column(style="bold cyan", overflow="fold")
        table.add_column(overflow="fold")
        rows = cast("dict[str, Any]", section) if isinstance(section, dict) else {"value": section}
        for key, value in rows.items():
            table.add_row(Text(str(key)), Text(value if isinstance(value, str) else json.dumps(value)))
        parts.append(Panel(table, title=qualname, expand=False))
    return Group(*parts)


def render_release(check: ReleaseCheck) -> RenderableType:
    """One line: the update and where to read about it, that this is the latest, or why nobody could tell."""
    if check.latest is None:
        return Text("\n".join(f"Warning: {warning}" for warning in check.warnings), style="yellow")
    if check.update_available:
        notes = f"\n{check.url}" if check.url else ""
        latest, current = _channels.shown_version(check.latest or ""), _channels.shown_version(check.current)
        return Text(
            f"hz {latest} is available (installed {current}): hz system update\n"
            f"What's new: hz system changelog --newer{notes}"
        )
    return Text(f"hz {_channels.shown_version(check.current)} is up to date; the latest release is {check.latest}.")


def render_channel(report: ChannelReport) -> RenderableType:
    """The channel and what a switch changes, with how to confirm one that hasn't happened."""
    done = f"Switched to {_channels.label(report.channel)}." if report.changed else ""
    return Text("\n".join(filter(None, [report.statement, done])))


def render_update(result: UpdateResult) -> RenderableType:
    """What the update did as one checklist and a summary line, or the plan a preview shows.

    The hz that ran `hz system update` imports this file only after uv replaced it with the new release's, while it
    still holds its own `_models` in memory. So it imports no model and reads no field that 0.9.66, the oldest
    release that updates (ADR 0180), lacks: a later one is read with a default.
    """
    plan = result.plan
    if result.previewed:
        shown = [plan_text(plan)] if plan is not None else []
        return Text("\n".join([*shown, result.message, *(f"To update: {command}" for command in result.next)]))
    rows = update_rows(result)
    width = max([27, *(len(label) + 2 for _, label, _ in rows)])
    lines = [f" {mark} {label:<{width}}{detail}".rstrip() for mark, label, detail in rows]
    if not result.updated and result.next:
        lines += result.message.splitlines()[1:]
    if not _unasked(result):  # else it stands in hz's own row
        lines += (getattr(result, "left_out", None) or "").splitlines()
    lines.append(_summary(result, warned=any(mark != CHECK for mark, _, _ in rows)))
    lines += [f"To update: {command}" for command in result.next]
    automatic = result.automatic
    if result.updated and automatic is not None:
        lines.append(_automatic(automatic))
    if automatic is not None and automatic.enabled:
        lines += _schedule(automatic)
    return Text("\n".join(lines))


CHECK, WARN, CROSS = "✓", "!", "✗"
NOT_COMPARED, MADE_UP_FOR = "hz could not compare its files yet", "Its background service does that"
"""How the message of an update says that its proof is missing, and who makes up for it (`unproven_line`).

Kept here, not imported, and no field of its own: see `render_update`."""
NO_WAY_BACK = "This update had no copy to go back to"
"""How it says that it went on without one (`updater/_update_back.WITHOUT_COPY`)."""
PINNED = ("Installed from ", "Pinned to ")
"""How the message about an hz that a person pinned begins (`updater/_update_steps.PINNED`)."""
APP_STAYS = "The Mac app stays "
"""How `services.install._channels.app_stays` begins. Kept here too: an hz updated in place loads this file after the
install, and still holds what its list of steps had loaded before (`updater/_update_steps`) as it was."""
SETTLED = frozenset({"verified", "not-installed", "self"})


def update_rows(result: UpdateResult) -> list[tuple[str, str, str]]:
    """The checklist as (mark, label, detail): hz, plugins that changed or need a word, the rest as one, the rest."""
    rows = [_core_row(result)]
    heads = result.heads
    quiet = 0
    for update in result.plugins:
        if update.status == "upgraded":
            rows.append((CHECK, update.distribution, f"{update.before or '?'} → {update.after or '?'}"))
        elif update.status == "unchanged" and update.checked:
            if update.pinned is None:
                quiet += 1
            else:  # held where it is on purpose: a row of its own, no warning
                rows.append((CHECK, update.distribution, _plugin_word(update)))
        else:
            rows.append((WARN, update.distribution, _plugin_word(update)))
    if quiet:
        count = f"{quiet} plugin{'' if quiet == 1 else 's'}"
        rows.append((CHECK, count, "already newest" if len(rows) > 1 else "all newest"))
    services = [head for head in heads if head.head in {"daemon", "web"} and head.status != "not-installed"]
    app = next((head for head in heads if head.head == "desktop"), None)
    ends = [*([_services_row(services, result.after)] if services else []), *_proof_rows(result.message)]
    if app is not None:  # checked first when nothing was installed; after the services restarted when something was
        ends = [*ends, _app_row(app, result.after)] if result.updated else [_app_row(app, result.after), *ends]
    return [*rows, *ends]


def _core_row(result: "UpdateResult") -> tuple[str, str, str]:
    """What happened to hz itself: moved, reinstalled, or why it stays."""
    stands = f"hz {_channels.shown_version(result.after)}"
    if not result.updated and (result.next or result.message.startswith(PINNED)):  # the message says how to move it
        return WARN, stands, result.message.splitlines()[0]
    if result.updated and result.after != result.before:
        return CHECK, "hz", f"{result.before} → {result.after}"
    if result.updated and result.message.startswith("Reinstalled"):
        return CHECK, stands, "reinstalled"
    if (why := _unasked(result)) is not None:
        return WARN, stands, f"stays: {why.removesuffix('.')}"
    return CHECK, stands, _standing_word(result)


def _unasked(result: "UpdateResult") -> str | None:
    """Why nobody knows whether something newer passed its tests; None when that is known, or nothing was asked."""
    return getattr(result, "left_out", None) if result.latest is None and not result.updated else None


def _standing_word(result: "UpdateResult") -> str:
    """What an hz that stays is: the newest release, or newer than it, as a release candidate on stable is."""
    try:
        ahead = result.latest is not None and Version(result.after) > Version(result.latest)
    except InvalidVersion:  # a local build
        ahead = False
    if ahead:
        return f"stays, newer than {result.latest}"
    return "newest release that passed its tests" if getattr(result, "left_out", None) else "newest release"


def _plugin_word(update: "PluginUpdate") -> str:
    """Why a plugin has a row of its own although nothing moved: held back, taken out, failed or not asked."""
    if update.status == "unchanged":
        return standing(update).removesuffix(".")
    word = (
        "taken out: it does not allow this hz yet"
        if update.disabled
        else f"held back at {update.before or 'its version'}: it does not allow the new hz yet"
    )
    return f"{word}; `{update.next[0]}`" if update.next else word


def _services_row(services: "list[HeadRefresh]", after: str) -> tuple[str, str, str]:
    """The daemon and web server as one row: restarted or already running the new version, or what finishes it."""
    label = "Daemon, web server"
    bad = next((head for head in services if head.status not in SETTLED), None)
    if bad is not None:
        return (WARN if bad.status == "pending" else CROSS), label, bad.detail.removesuffix(".")
    ran = f"run {services[0].version or after}"
    restarted = any(head.restarted for head in services)
    return CHECK, label, f"restarted, {ran}" if restarted else ran


def _proof_rows(message: str) -> list[tuple[str, str, str]]:
    """A row while the installed files still have to be compared, with who does it; none when nothing is missing."""
    rows = [(WARN, "Way back", "none, hz's state folder is on another disk than hz")] if NO_WAY_BACK in message else []
    if NOT_COMPARED not in message:
        return rows
    later = "; the background service does it within an hour" if MADE_UP_FOR in message else ""
    return [*rows, (WARN, "File check", f"still missing, something kept writing there{later}")]


def _app_row(head: "HeadRefresh", after: str) -> tuple[str, str, str]:
    """The desktop app's row: its variant and versions, whether it was quit and reopened, or what finishes it."""
    detail = head.detail.removesuffix(".")
    before, running = head.before, head.was_running
    name = label(head.variant)
    if head.status == "failed":
        return CROSS, name, detail
    if head.status == "verified" and detail.startswith(APP_STAYS):
        return CHECK, name, detail  # hz is a build, which has no app, or its app needs a newer macOS
    if head.status != "verified":
        return WARN, name + (f" {before}" if before else ""), detail
    if not detail.startswith("Updated") and (before is None or before == after):
        return CHECK, f"{name} {after}", "newest, running" if running else "newest"
    words = (f"{before} → {after}" if before else f"updated to {after}") + (
        ", quit and reopened" if head.reopened else ""
    )
    return CHECK, name, words


def _summary(result: UpdateResult, *, warned: bool) -> str:
    """The one line under the checklist."""
    if warned:
        return f"Finished with warnings: the lines marked {WARN} or {CROSS} say what finishes the job."
    if not result.updated:
        return "Everything is up to date."
    seconds = result.seconds
    took = f" in {seconds:.0f} s" if seconds is not None else ""
    return f"Updated to hz {_channels.shown_version(result.after)}{took}. What's new: hz system changelog --newer"


def plan_text(plan: "UpdatePlan") -> str:
    """The plan in plain lines: hz, each plugin with where it goes or why it stays, the desktop app."""
    # An hz that loads this file once its files were replaced draws its own plan, which names nothing left out.
    lines = [plan.core, *filter(None, [getattr(plan, "left_out", None)])]
    if plan.plugins:
        lines.append("Plugins:")
    for plugin in plan.plugins:
        version = plugin.installed or "version unknown"
        head = {
            "update": f"{version} → {plugin.target}",
            "current": f"already newest ({version})",
            "refresh": f"asked again ({version})",
            "kept": f"kept at {version}",
            "unreadable": f"repository can't be read ({version})",
        }[plugin.action]
        lines.append(f"  {plugin.distribution}: {head}{f'. {plugin.detail}' if plugin.detail else ''}")
    if plan.desktop:
        lines.append(
            f"{label(plan.desktop_variant)}: updated with `hz app install`"
            + (", quit and reopened because it is open." if plan.desktop_running else ".")
        )
    if plan.daemon:
        lines.append("Daemon, web server: restarted when something changed or the daemon runs older code.")
    return "\n".join(lines)


def render_plan(plan: "UpdatePlan") -> RenderableType:
    """What the update would change, before the person is asked."""
    return Text(plan_text(plan))


UNANSWERED = "The web server, which runs automatic updates, did not say when it checks next."
"""`check_hold` when no owned web server answered (`lifecycle._web_models.SCHEDULE_UNAVAILABLE`): said only in JSON.

Kept here, not imported: a published process renders its update with this file before it restarts.
"""


def _schedule(automatic: "AutomaticUpdates") -> list[str]:
    """The web server's next automatic check, in local time, and what it holds back; nothing when it didn't answer."""
    at = automatic.next_check_at
    hold = automatic.check_hold
    held = list(automatic.not_accepted)
    try:
        local = at.astimezone() if at is not None else None
    except (ValueError, OverflowError, OSError):  # past this machine's calendar: say nothing rather than fail
        local, hold = None, None
    if local is not None:
        lines = [f"Next automatic update check: {local:%Y-%m-%d %H:%M %Z}."]
    elif hold and hold != UNANSWERED:
        lines = [f"No automatic update check is scheduled: {hold}"]
    else:
        lines = []
    if held:
        lines += ["Not installed automatically yet:", *(f"  {line}" for line in held)]
    return lines


PUBLISHED = {
    "stable": "published stable release (not a prerelease)",
    "beta": "release for Beta, prereleases included,",
    "dev": "release for Dev, prereleases included,",
}
"""What automatic updates install, by the channel followed; whoever follows `main` gets none."""


def _automatic(automatic: "AutomaticUpdates") -> str:
    """What automatic updates install and when, whether they are on, and how to turn them on."""
    channel = getattr(automatic, "channel", "stable")  # the hz that updates itself still has its own, older model
    if (release := PUBLISHED.get(channel)) is None:
        return f"Automatic updates follow Stable, Beta and Dev only; this installation follows {channel}."
    minutes = automatic.check_every_minutes
    often = "minute" if minutes == 1 else f"{minutes} minutes"
    age = "it is out" if channel == "stable" else "it passed its tests"
    if automatic.core_min_age_hours:
        age = f"it is {automatic.core_min_age_hours} h old"
    rule = (
        f"The web server checks about every {often} and installs the newest {release} once {age} "
        f"(plugins {automatic.plugin_min_age_hours} h). An update run by hand installs that same release now."
    )
    if automatic.enabled:
        return f"Automatic updates: on. {rule}"
    return f"Automatic updates: off. Turn them on with `hz system config set hz.auto_update true`. {rule}"


def render_kept(report: KeptReport) -> RenderableType:
    """What changed, and each plugin kept as installed with how to undo it."""
    lines = [report.message] if report.message else []
    lines += [
        f"Skipped: {plugin.distribution} {plugin.version or ''} (until its repository can be read; keep it for good: "
        f"hz system keep {plugin.distribution})"
        if plugin.once
        else f"Kept: {plugin.distribution} {plugin.version or ''} (undo: hz system keep {plugin.distribution} --undo)"
        for plugin in report.kept
    ]
    return Text("\n".join(lines or ["No plugin is kept at its installed version."]))


def render_tools(reference: ToolReference) -> RenderableType:
    """The reference as plain text, unwrapped, so it pipes into a file."""
    return Text(reference.text.rstrip("\n"), no_wrap=True, overflow="ignore")
