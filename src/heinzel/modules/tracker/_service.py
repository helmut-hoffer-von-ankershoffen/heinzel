"""Read and write the work items of the projects your settings name, through whatever provides the tracker."""

import json
import shlex
from datetime import datetime, timedelta

from heinzel import HeinzelError, Issue, NotSupportedError, Tracker, Window
from heinzel.modules.tracker._models import MAX_DAYS, Kind, Unread, Which, WorkItem, WorkItems, one_line

LABEL = "from-hz"
"""Marks every work item that was filed through Heinzel, as a suggestion is (`hz suggest`)."""
TYPES: dict[Kind, str] = {"task": "task", "wish": "feature", "bug": "bug"}
"""The tracker's `type` field for each kind (ADR 0178)."""
AHEAD = timedelta(minutes=5)
"""The tracker's clock may be ahead of this computer's: what just changed there is in the list too."""


def chosen(projects: list[str], project: str | None) -> list[str]:
    """The projects to read: `project`, or every one the settings name.

    The name never reaches the tracker unless the settings have it: a Heinzel can't look around in other projects, nor
    send words there as a name.

    Raises:
        HeinzelError: If the settings don't name `project`.
    """
    if project is None:
        return list(dict.fromkeys(projects))
    if project not in projects:
        names = shlex.quote(json.dumps([*projects, "NAME"], ensure_ascii=False))
        msg = (
            f"Your settings name no such project. They name: {', '.join(projects)}. "
            f"Add one with `hz system config set tracker.projects {names}`."
        )
        raise HeinzelError(msg)
    return [project]


def _changed(tracker: Tracker, project: str, now: datetime, days: int) -> list[Issue]:
    return tracker.issues_updated(project, Window(since=now - timedelta(days=days), until=now + AHEAD))


def _fits(issue: Issue, which: Which) -> bool:
    return which == "all" or (issue.closed_at is not None) == (which == "closed")


def list_items(  # noqa: PLR0913, PLR0917 - where, what and how much
    tracker: Tracker, projects: list[str], which: Which, days: int, limit: int, now: datetime
) -> WorkItems:
    """What changed in `projects` within `days`; a project that fails doesn't hide the others.

    Raises:
        HeinzelError: If none of them can be read.
    """
    found: list[WorkItem] = []
    unread: list[Unread] = []
    for project in projects:
        try:
            issues = _changed(tracker, project, now, days)
        except HeinzelError as exc:
            if len(projects) == 1:
                raise
            unread.append(Unread(project=project, problem=one_line(str(exc))))
            continue
        found += [WorkItem.of(issue, project) for issue in issues if _fits(issue, which)]
    if len(unread) == len(projects):
        reasons = "; ".join(f"{each.project}: {each.problem}" for each in unread)
        msg = f"No project could be read. {reasons}"
        raise HeinzelError(msg)
    found.sort(key=lambda item: item.updated_at, reverse=True)
    return WorkItems(
        items=found[:limit], since=now - timedelta(days=days), left_out=max(0, len(found) - limit), unread=unread
    )


def find_item(tracker: Tracker, projects: list[str], key: str, now: datetime) -> WorkItem:
    """The work item `key`, found among those of `projects`: the tracker itself never hears an unknown key.

    Raises:
        HeinzelError: If no project has it, or one can't be read and the others don't have it.
    """
    problems: list[str] = []
    for project in projects:
        try:
            issues = _changed(tracker, project, now, MAX_DAYS)
        except HeinzelError as exc:
            problems.append(f"{project} could not be read: {one_line(str(exc))}")
            continue
        for issue in issues:
            if issue.key == key:
                return WorkItem.of(issue, project)
    reasons = "".join(f" {each}." for each in problems)
    msg = f"No work item has this key in {', '.join(projects)}.{reasons}"
    raise HeinzelError(msg)


def file_item(  # noqa: PLR0913, PLR0917 - the work item's parts, then who asks for it
    tracker: Tracker, project: str, kind: Kind, title: str, text: str, actor: str
) -> WorkItem:
    """Open a work item; a tracker that takes no fields gets the kind as a label only.

    Raises:
        HeinzelError: If the title is empty, or the tracker refused it.
    """
    if not (named := one_line(title)):
        msg = "A work item needs a title."
        raise HeinzelError(msg)
    labels = [LABEL, kind]
    try:
        issue = tracker.create(project, named, text, actor, labels, fields={"type": TYPES[kind]})
    except NotSupportedError:
        # Refused before it reached the adapter (ADR 0178), so nothing was created; the label still says the kind.
        issue = tracker.create(project, named, text, actor, labels)
    return WorkItem.of(issue, project)


__all__ = ["chosen", "file_item", "find_item", "list_items"]
