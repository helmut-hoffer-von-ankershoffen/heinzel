"""Process activity for Doctor (ADR 0184): the verdict sentence, the table, the check and the Today widget.

Everything here is a pure view over an `ActivityReport`; `read_report` is the one place that asks the sampler's reader.
"""

from datetime import UTC, datetime
from pathlib import Path

from pydantic import Field
from rich.console import Group, RenderableType
from rich.table import Table
from rich.text import Text

from heinzel import About, Check, GraphicWidget, ListEntry, ListWidget, Navigate, Status, WidgetView, WidgetViews
from heinzel.modules.system.doctor._about import ActivityAbout, activity_about
from heinzel.modules.system.doctor._compute import ComputeBreakdown, ComputeFamily
from heinzel.services.core._activity import activity_report
from heinzel.services.core._activity_recorder import label
from heinzel.spec._activity import (
    ActivityBucket,
    ActivityReport,
    ActivityWindow,
    BucketKind,
    ProcessActivity,
    WindowSeconds,
)
from heinzel.spec._contributions import MAX_GRAPHIC_DETAIL, MAX_TEXT, MAX_VALUE, ShareBar, ShareSegment, Tone
from heinzel.spec._model import BaseModel

QUIET_BELOW = 10.0
"""Percent of one core under which a process is called quiet."""
DEGRADED_ABOVE = 50.0
"""Percent of one core over five minutes above which the Doctor check degrades."""
SETTLED_SECONDS = 60
"""A process just started is busy for a moment: its figures count for Today once they cover this long."""
CHECK_WINDOW: WindowSeconds = 300
DEFAULT_WINDOW: WindowSeconds = 300
TOP = 3
"""Buckets the Doctor check detail and the Today widget name."""
SHARE_NAMED = 4
"""Buckets a share bar names before it folds the rest into `N others`."""
ONE_CORE = 100.0
"""Percent of one core above which a figure is also said in cores."""
TABLE_BUCKETS = 8
NO_DATA = "Process activity is not available: no long-lived hz process has reported yet."
DETAIL = "/doctor/activity"
"""The Doctor's full page of process activity, which the Today card opens."""
COMPUTE_DETAIL = "/doctor/activity?show=compute"
"""The same page, scrolled to compute by kind: what the card's compute view opens."""


def read_report(state_dir: Path) -> ActivityReport:
    """What the long-lived hz processes report, from the sampler's reader (`services.core._activity`)."""
    with label("internal", "diagnostics (this view)"):
        return activity_report(state_dir)


class ActivityOverview(BaseModel):
    """Where the long-lived hz processes spend their CPU time in one window, with a sentence saying so."""

    verdict: str = Field(description="One plain sentence about the busiest process.")
    window: WindowSeconds = Field(description="Which window the buckets and heads show, in seconds.")
    report: ActivityReport = Field(description="The processes, each with the chosen window only.")
    compute: ComputeBreakdown | None = Field(
        default=None,
        description="CPU time of everything Heinzel runs, by kind: Python, Mac app, graphics and media, web content, "
        "tools and other, each kind naming its processes.",
    )
    about: ActivityAbout | None = Field(
        default=None, description="Where these figures come from: what they count, how, and what is missing."
    )


def span(seconds: int) -> str:
    """`60` as `1 minute`, `300` as `5 minutes`, `3600` as `hour`."""
    if seconds == 3600:  # noqa: PLR2004 - the hour window
        return "hour"
    minutes = seconds // 60
    return f"{minutes} minute" if minutes == 1 else f"{minutes} minutes"


def window_of(process: ProcessActivity, seconds: int) -> ActivityWindow | None:
    """The process's window of this length, if it has one."""
    return next((window for window in process.windows if window.seconds == seconds), None)


def ranked(window: ActivityWindow) -> list[ActivityBucket]:
    """The buckets of a window, the busiest first, whatever order the reader left them in."""
    return sorted(window.buckets, key=lambda bucket: -bucket.cpu_percent)


def process_name(process: ProcessActivity) -> str:
    """`hz web`: the process name and the role it has."""
    name = process.facts.name
    return f"{name} {process.facts.role}"


def bucket_phrase(bucket: ActivityBucket) -> str:
    """`connector github (heinzel-github)`; areas, libraries and native time are named as they are."""
    base = f"{bucket.kind} {bucket.name}" if bucket.kind in {"connector", "job", "operation"} else bucket.name
    return f"{base} ({bucket.plugin})" if bucket.plugin else base


def percent(value: float) -> str:
    """A whole percent, or one decimal below ten (`0.4%`)."""
    return f"{value:.0f}%" if value >= QUIET_BELOW else f"{value:.1f}%"


def verdict_for(process: ProcessActivity, seconds: int) -> str:
    """The plain-language sentence about one process in one window.

    `<name> uses N% of one core over <window>, mostly <top bucket> (<plugin>)`; below 10 percent it says it is quiet.
    A sampler that is off or paused, estimated shares and a window not yet covered are said, not hidden.
    """
    name = process_name(process)
    sampler, window = process.sampler, window_of(process, seconds)
    if sampler.state == "off":
        return f"Sampling is off for {name} ([hz] activity_sampling); only its process facts are shown."
    if sampler.state == "paused":
        return f"Sampling is paused for {name}: it was using too much CPU itself; only its process facts are shown."
    if window is None or window.covered_seconds <= 0:
        return f"{name} was just started: warming up, no activity to report yet."
    lead = f"{name} uses {percent(window.cpu_percent)} of one core over {span(seconds)}"
    if window.cpu_percent < QUIET_BELOW:
        sentence = f"{name} is quiet: {percent(window.cpu_percent)} of one core over {span(seconds)}"
    elif window.buckets:
        sentence = f"{lead}, mostly {bucket_phrase(ranked(window)[0])}"
    else:
        sentence = lead
    if window.cpu_percent > 100:  # noqa: PLR2004 - more than one core
        sentence += f" (about {window.cpu_percent / 100:.1f} cores)"
    if window.covered_seconds + 1 < seconds:
        sentence += f"; warming up, {window.covered_seconds:.0f} of {seconds} seconds seen"
    if sampler.precision == "estimated":
        sentence += "; estimated, the per-thread clock is not available"
    return sentence + "."


def busiest(report: ActivityReport, seconds: int) -> ProcessActivity | None:
    """The process using most CPU in this window; one that is not sampled counts as none."""
    sampled = [p for p in report.processes if window_of(p, seconds) is not None and p.sampler.state != "off"]
    pool = sampled or report.processes
    return max(
        pool,
        key=lambda p: (w.cpu_percent if (w := window_of(p, seconds)) else -1.0, -p.facts.pid),
        default=None,
    )


def overview(report: ActivityReport, seconds: WindowSeconds, pid: int | None) -> ActivityOverview:
    """Narrow a report to the process `pid` (when given) and the one window, with its verdict."""
    processes = [p for p in report.processes if pid is None or p.facts.pid == pid]
    narrowed = [p.model_copy(update={"windows": [w for w in p.windows if w.seconds == seconds]}) for p in processes]
    shown = report.model_copy(update={"processes": narrowed})
    top = busiest(shown, seconds)
    verdict = verdict_for(top, seconds) if top is not None else NO_DATA
    if pid is not None and not narrowed:
        verdict = f"No long-lived hz process with pid {pid} is reporting."
    return ActivityOverview(verdict=verdict, window=seconds, report=shown)


def clock() -> datetime:
    """Now: when the computer's list of processes was read."""
    return datetime.now(UTC)


def explained(result: ActivityOverview, now: datetime) -> ActivityOverview:
    """The overview with where its figures come from; `now` is when the list of processes was read."""
    averaged = result.compute is not None and result.compute.estimated
    about = activity_about(result.window, averaged=averaged, read_at=now)
    return result.model_copy(update={"about": about})


def work_about(result: ActivityOverview, process: ProcessActivity) -> About | None:
    """Where the shares of `process` come from, with when its sampler last wrote them."""
    if result.about is None:
        return None
    lines = result.about.work_estimated if process.sampler.precision == "estimated" else result.about.work
    return lines.model_copy(update={"read_at": process.sampled_at})


def _said(about: About | None) -> list[Text]:
    """The lines under a table that say where its figures come from."""
    return [Text(line, style="dim") for line in about.lines()] if about is not None else []


def render(result: ActivityOverview) -> RenderableType:
    """The verdict, then per process its top buckets, its heads and its facts, and where the figures come from."""
    parts: list[RenderableType] = [Text(result.verdict, style="bold")]
    for process in result.report.processes:
        parts.append(Text(""))
        facts = process.facts
        parts.append(Text(f"{process_name(process)} (pid {facts.pid})", style="bold"))
        window = window_of(process, result.window)
        if window is not None and window.buckets:
            table = Table(title=f"Busiest work, last {span(result.window)}", title_justify="left")
            for column in ("Work", "Plugin", "CPU", "Share"):
                table.add_column(column, overflow="fold")
            for bucket in ranked(window)[:TABLE_BUCKETS]:
                table.add_row(
                    Text(
                        f"{bucket.kind} {bucket.name}"
                        if bucket.kind in {"connector", "job", "operation"}
                        else bucket.name
                    ),
                    Text(bucket.plugin or "core"),
                    percent(bucket.cpu_percent),
                    f"{bucket.share * 100:.0f}%",
                )
            parts.extend([table, *_said(work_about(result, process))])
        if window is not None and window.heads:
            parts.append(Text("Heads: " + ", ".join(f"{h.head} {percent(h.cpu_percent)}" for h in window.heads)))
        parts.append(Text(_facts_line(process)))
        parts.append(
            Text(
                f"Sampler: {process.sampler.state}, every {process.sampler.interval_ms} ms, its own cost "
                f"{percent(process.sampler.overhead_percent)}, shares {process.sampler.precision}."
            )
        )
    if result.compute is not None:
        parts.extend([Text(""), _compute_table(result.compute), *_said(result.about.compute if result.about else None)])
    parts.extend(Text(problem, style="yellow") for problem in result.report.problems)
    return Group(*parts)


def _compute_table(compute: ComputeBreakdown) -> Table:
    """Each kind of process and every member it names: processes, CPU time and share in the window."""
    title = f"Compute by kind, last {span(compute.window)}" + (" (estimated)" if compute.estimated else "")
    table = Table(title=title, title_justify="left")
    for column in ("Kind", "Processes", "CPU time", "CPU", "Share"):
        table.add_column(column, overflow="fold")
    for family in compute.families:
        table.add_row(
            family.name,
            str(family.processes),
            f"{family.cpu_seconds:.1f} s",
            percent(family.cpu_percent),
            f"{family.share * 100:.0f}%",
        )
        for member in family.members:
            by = f", from {member.parent}" if member.parent else ""
            table.add_row(
                Text(f"  {member.name}{by}", style="dim"),
                "",
                f"{member.cpu_seconds:.1f} s",
                percent(member.cpu_percent),
                f"{member.share * 100:.0f}%",
            )
    return table


def _compute_view(compute: ComputeBreakdown, about: About | None) -> WidgetView | None:
    """The Today view of the compute breakdown; none when nothing used CPU time."""
    families = [family for family in compute.families if family.share > 0]
    if not families:
        return None
    total = sum(family.cpu_percent for family in compute.families)
    value, caption = _cores(total)
    segments = [ShareSegment(label=family.name, share=family.share, detail=_members(family)) for family in families]
    words = ", ".join(f"{family.name} {family.share * 100:.0f}%" for family in families)
    graphic = GraphicWidget(
        label=_clip(f"Everything Heinzel runs, over {span(compute.window)}"),
        value=_short(value),
        caption=_clip(caption + (", estimated" if compute.estimated else "")),
        detail=_clip(f"Compute by kind: {words}", MAX_GRAPHIC_DETAIL),
        icon="activity",
        shares=ShareBar(summary=_summary(segments), segments=segments),
        tone="neutral",
        about=about,
    )
    return WidgetView(id="compute", label="Compute by kind", widget=graphic, detail=Navigate(path=COMPUTE_DETAIL))


def _members(family: ComputeFamily) -> str:
    """What a family holds, its busiest three by name: `Heinzel app`, `gws, node and 2 more`; else its count."""
    names = list(dict.fromkeys(member.name for member in family.members))
    if not names:
        return f"{family.processes} processes" if family.processes != 1 else "1 process"
    top = ", ".join(names[:3])
    more = family.processes - min(3, len(names))
    return _clip(top + (f" and {more} more" if more > 0 else ""))


def _facts_line(process: ProcessActivity) -> str:
    facts = process.facts
    line = (
        f"Process: up {span_uptime(facts.uptime_seconds)}, {facts.threads} threads, {facts.children} children"
        f"{' (' + ', '.join(facts.top_children) + ')' if facts.top_children else ''}, {facts.rss_mb:.0f} MB memory"
    )
    if facts.peak_rss_mb is not None:
        line += f" (peak {facts.peak_rss_mb:.0f} MB)"
    if facts.open_files is not None:
        line += f", {facts.open_files} open files"
    return line + "."


def span_uptime(seconds: float) -> str:
    """`3 h 4 min`, `4 min` or `20 s`."""
    whole = int(seconds)
    hours, rest = divmod(whole, 3600)
    minutes = rest // 60
    if hours:
        return f"{hours} h {minutes} min"
    return f"{minutes} min" if minutes else f"{whole} s"


def check_for(report: ActivityReport) -> Check:
    """`process activity`: degraded above half a core over five minutes, the top buckets in the detail."""
    busy = busiest(report, CHECK_WINDOW)
    if busy is None:
        return Check(name="process activity", status=Status.UP, detail="no long-lived hz process has reported yet")
    sampler = busy.sampler
    if sampler.state in {"off", "paused"}:
        reason = "sampling is off ([hz] activity_sampling)" if sampler.state == "off" else "sampling is paused"
        return Check(name="process activity", status=Status.UP, detail=f"{reason}; nothing to judge")
    degraded: list[tuple[ProcessActivity, ActivityWindow]] = [
        (p, w)
        for p in report.processes
        if p.sampler.state not in {"off", "paused"}
        and (w := window_of(p, CHECK_WINDOW)) is not None
        and w.cpu_percent > DEGRADED_ABOVE
    ]
    if not degraded:
        window = window_of(busy, CHECK_WINDOW)
        figure = f"{percent(window.cpu_percent)} of one core over {span(CHECK_WINDOW)}" if window else "no data yet"
        return Check(name="process activity", status=Status.UP, detail=f"{process_name(busy)}: {figure}")
    process, window = max(degraded, key=lambda pair: pair[1].cpu_percent)
    top = "; ".join(f"{bucket_phrase(b)} {percent(b.cpu_percent)}" for b in ranked(window)[:TOP])
    return Check(
        name="process activity",
        status=Status.DEGRADED,
        detail=f"{process_name(process)} uses {percent(window.cpu_percent)} of one core over {span(CHECK_WINDOW)}"
        + (f": {top}" if top else ""),
        fix="See what keeps it busy: hz system doctor activity",
        cause="Heinzel keeps this computer busy",
        remedy="Doctor shows with what",
    )


def _clip(text: str, limit: int = MAX_TEXT) -> str:
    """A sentence cut to fit its field; names are never cut here: the app shortens them where room runs out."""
    return text if len(text) <= limit else text[: limit - 1] + "…"


def _short(text: str) -> str:
    return text if len(text) <= MAX_VALUE else text[: MAX_VALUE - 1] + "…"


KIND_WORDS: dict[BucketKind, str] = {
    "connector": "connector",
    "job": "scheduled job",
    "operation": "on request",
    "internal": "Heinzel core",
    "library": "library",
    "native": "not attributed",
    "other": "other work",
}
"""What a kind of bucket means, in the words a share bar's legend says beside the name."""


def readable(name: str) -> str:
    """A job's id as words: `org:calendar-reminders` as `Calendar reminders`.

    A one-word job keeps its module's last name in front: `calendar:sync` is `Calendar sync`, not just `Sync`.
    """
    module, _, job = name.rpartition(":")
    words = job.replace("_", " ").replace("-", " ").split()
    if len(words) == 1 and module:
        words.insert(0, module.rpartition(".")[2])
    text = " ".join(words)
    return text[:1].upper() + text[1:] if text else name


def legend_words(bucket: ActivityBucket) -> tuple[str, str | None]:
    """The whole name a share bar's legend shows for a bucket, and what kind of work it is.

    `org:calendar-reminders` is `Calendar reminders`, a scheduled job; a core area keeps its dotted name
    (`hz modules.system.daemon`), Heinzel core; a plugin's connector or area names its plugin.
    """
    match bucket.kind:
        case "job":
            return readable(bucket.name), KIND_WORDS["job"]
        case "library":
            return bucket.name.removeprefix("library "), KIND_WORDS["library"]
        case "native":
            return "Native code", KIND_WORDS["native"]
        case "connector" | "internal":
            return bucket.name, bucket.plugin or KIND_WORDS[bucket.kind]
        case "operation":
            return bucket.name, KIND_WORDS["operation"]
        case _:
            return bucket.name, None


def _summary(segments: list[ShareSegment]) -> str:
    """`Share of CPU time: Calendar reminders 25%, …`: every part that fits, then how many more."""
    words = "Share of CPU time: "
    for n, segment in enumerate(segments):
        part = f"{segment.label} {segment.share * 100:.0f}%"
        more = f"and {len(segments) - n} more"
        tail = "" if n == len(segments) - 1 else f", {more}"
        if len(words) + len(part) + len(tail) > MAX_GRAPHIC_DETAIL:
            return words + more
        words += part + ("" if n == len(segments) - 1 else ", ")
    return words


def _shares(window: ActivityWindow) -> ShareBar | None:
    """The stacked bar: the busiest buckets, then one `N others` part; nothing when no bucket has time."""
    buckets = [b for b in ranked(window) if b.share > 0]
    if not buckets:
        return None
    named, rest = buckets[:SHARE_NAMED], buckets[SHARE_NAMED:]
    if len(rest) == 1:  # one rest bucket is shown as itself, not as "1 others"
        named, rest = buckets[: SHARE_NAMED + 1], []
    segments: list[ShareSegment] = []
    seen: set[str] = set()
    for bucket in named:
        label, detail = legend_words(bucket)
        if label in seen:
            label = _clip(f"{label} ({bucket.kind})")
        seen.add(label)
        segments.append(ShareSegment(label=_clip(label), share=bucket.share, detail=detail))
    if rest:
        segments.append(
            ShareSegment(
                label=f"{len(rest)} others", share=min(1.0, sum(b.share for b in rest)), detail="smaller parts"
            )
        )
    return ShareBar(summary=_summary(segments), segments=segments)


def _cores(value: float) -> tuple[str, str]:
    """The big figure and what it counts: `36%` of one core, or `1.4 cores`."""
    if value > ONE_CORE:
        return f"{value / 100:.1f} cores", f"{value:.0f}% of one core"
    return percent(value), "of one core"


def worth_showing(process: ProcessActivity, seconds: int) -> bool:
    """Whether Today should say something about this process: it is at work, or its sampler had to stop itself.

    A quiet one is no news, and sampling that a person switched off is no fault; Doctor's page always shows both.
    """
    if process.sampler.state in {"off", "paused"}:
        return process.sampler.state == "paused"
    window = window_of(process, seconds)
    return window is not None and window.covered_seconds >= SETTLED_SECONDS and window.cpu_percent >= QUIET_BELOW


def widget_for(result: ActivityOverview) -> WidgetViews | None:
    """The Today card: a graphic with the verdict and the share bar, and the process facts.

    None while everything is quiet, so Today starts with the day.
    """
    top = busiest(result.report, result.window)
    if top is None or not worth_showing(top, result.window):
        return None
    window = window_of(top, result.window)
    tone: Tone = "warn" if window is not None and window.cpu_percent > DEGRADED_ABOVE else "neutral"
    sampled = window is not None and top.sampler.state in {"running", "slowed"}
    value, caption = _cores(window.cpu_percent) if window is not None and sampled else ("Off", "No CPU figures")
    if top.sampler.state == "paused":
        value = "Paused"
    graphic = GraphicWidget(
        label=_clip(f"{process_name(top)}, over {span(result.window)}"),
        value=_short(value),
        caption=_clip(caption),
        detail=_clip(result.verdict, MAX_GRAPHIC_DETAIL),
        icon="activity",
        shares=_shares(window) if window is not None and sampled else None,
        tone=tone,
        about=work_about(result, top) if sampled else None,
    )
    about = result.about
    items = [
        ListEntry(text=_clip(f"{process_name(top)}, pid {top.facts.pid}"), detail=_clip(_process_line(top))),
        ListEntry(text=_clip(result.verdict), tone=tone),
    ]
    if sampled and window is not None:
        items.extend(
            ListEntry(
                text=_clip(bucket.name),
                detail=_clip(f"{bucket.plugin or 'core'}, {percent(bucket.cpu_percent)} of one core"),
            )
            for bucket in ranked(window)[:TOP]
        )
    views = [
        WidgetView(id="share", label="Where the CPU time goes", widget=graphic),
        WidgetView(
            id="process",
            label="Process",
            widget=ListWidget(title="Process activity", items=items, about=about.process if about else None),
        ),
    ]
    compute = _compute_view(result.compute, about.compute if about else None) if result.compute is not None else None
    if compute is not None:
        views.append(compute)
    return WidgetViews(views=views)


def _process_line(process: ProcessActivity) -> str:
    facts = process.facts
    return f"{facts.children} children, {facts.threads} threads, {facts.rss_mb:.0f} MB memory"
