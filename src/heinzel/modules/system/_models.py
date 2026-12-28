"""Models of the system module."""

import datetime as dt
from typing import Any, Literal

from pydantic import Field

from heinzel.kernel import HeadRefresh
from heinzel.kernel._desktop_app import DesktopApp
from heinzel.modules.system._trial_start import TrialStart
from heinzel.spec._model import BaseModel


class ModuleInfo(BaseModel):
    """A registered module."""

    qualname: str = Field(description="Qualified name, e.g. `system.changelog`.")
    summary: str = Field(description="What the module is for, in one sentence.")
    distribution: str = Field(description="Distribution that ships the module; `hz` for built-ins.")
    version: str = Field(description="Version of that distribution.")
    builtin: bool = Field(description="Whether the module ships with Heinzelmännchen.")
    repository: str | None = Field(
        description="Source repository of that distribution, from its Project-URL metadata; none if it names none."
    )
    installed_from: str | None = Field(
        default=None, description="For a plugin not from an index: the local path or repository URL installed from."
    )
    lets: dict[str, list[str]] = Field(description="Names of the advertised lets, by kind.")


class InstalledPlugin(BaseModel):
    """An installed plugin distribution."""

    name: str = Field(description="Distribution name.")
    version: str = Field(description="Installed version.")
    source: Literal["PyPI", "git", "path"] = Field(
        description="Where it was installed from: an index (PyPI), a git repository or a path."
    )
    repository: str | None = Field(
        description="Source repository, from its Project-URL metadata; none if it names none."
    )
    installed_from: str | None = Field(
        default=None,
        description="What it was installed from, unless from an index: a local path or a repository URL, with "
        "`#subdirectory=` and the short git commit.",
    )
    installed: dt.datetime | None = Field(description="The moment this version was installed here; none if unknown.")


class SystemInfo(BaseModel):
    """The state of this Heinzelmännchen installation."""

    version: str = Field(description="Installed Heinzelmännchen version.")
    repository: str | None = Field(description="Source repository of Heinzelmännchen, from its Project-URL metadata.")
    python_version: str = Field(description="Version of the Python running hz.")
    python_executable: str = Field(description="Path of the Python interpreter running hz.")
    platform: str = Field(description="Operating system and architecture.")
    installed: dt.datetime | None = Field(
        description="The moment this Heinzelmännchen version was installed here; none if unknown."
    )
    installation: Literal["uv tool", "environment"] = Field(
        description="Whether hz runs from a uv tool environment or from another Python environment."
    )
    settings: dict[str, Any] = Field(description="Kernel settings in effect, by name.")
    modules: list[ModuleInfo] = Field(description="Every registered module.")
    plugins: list[InstalledPlugin] = Field(description="Every installed plugin distribution, built-ins excluded.")
    plugin_errors: dict[str, str] = Field(description="Plugins that failed to load, by entry point name.")
    sections: dict[str, Any] = Field(description="Sections contributed by modules, by qualified module name.")
    latest_release: str | None = Field(
        description="Latest release last seen by `hz system release` or the CLI's hourly check, from the cache; "
        "none if never asked."
    )
    desktop_app: DesktopApp | None = Field(
        default=None,
        description="The desktop app in Applications on this Mac: native or electron, its version and path; none "
        "elsewhere or when there is none.",
    )


class ReleaseCheck(BaseModel):
    """The installed version, the latest release and whether updating would bring something new."""

    current: str = Field(description="Installed Heinzelmännchen version.")
    latest: str | None = Field(description="Version of the latest release; none if the source couldn't be asked.")
    update_available: bool = Field(description="Whether the latest release is newer than the installed version.")
    url: str | None = Field(description="Release notes of the latest release, on github.com.")
    source: str = Field(description="Where the latest release was asked for.")
    warnings: list[str] = Field(description="Why the source could not be asked, e.g. offline or rate-limited.")


class ReleaseNotes(BaseModel):
    """A release newer than the installed version and what it brings, from its release page."""

    version: str = Field(description="Version of the release.")
    date: dt.date | None = Field(description="The day it was published; none if the source didn't say.")
    published_at: dt.datetime | None = Field(
        default=None, description="The moment it was published (UTC); none if the source didn't say."
    )
    notes: str = Field(
        description="Its release notes as Markdown: third-party text, without control or bidirectional characters."
    )
    url: str | None = Field(description="Its release page, on github.com.")


class Change(BaseModel):
    """One change of a version, as it was merged."""

    kind: str = Field(description="What it is, by the changelog's heading, such as Features or Bug fixes.")
    place: str | None = Field(default=None, description="The part of hz it is about; none if it names none.")
    title: str = Field(description="Its title.")
    number: int | None = Field(default=None, description="The number of its pull request; none if it had none.")
    url: str | None = Field(default=None, description="The page of that pull request, on github.com.")


class PlainNotes(BaseModel):
    """What one version brings: sentences a person understands, then its changes."""

    version: str = Field(description="The version.")
    day: dt.date | None = Field(default=None, description="The day it was released; none if it isn't recorded.")
    sentences: list[str] = Field(
        default_factory=list[str],
        description="What a person can do now and what works again, at most eight plain sentences; empty when nobody "
        "wrote one, or when they are the titles of its changes.",
    )
    changes: list[Change] = Field(
        default_factory=list[Change],
        description="Every change it brought, of any kind, in the changelog's order; empty when it brought none, or "
        "when its changelog doesn't say which.",
    )


class ReleaseTime(BaseModel):
    """The installed release's publication time or the date recorded in its changelog."""

    version: str = Field(description="Version of the release.")
    published_at: dt.datetime | None = Field(description="GitHub's publication time (UTC), if known.")
    day: dt.date | None = Field(description="The UTC publication date or the date recorded in the changelog.")
    source: Literal["github", "changelog"] | None = Field(description="Where the answer came from; none if unknown.")


class PluginUpdate(BaseModel):
    """What `hz system update` did to one installed plugin."""

    distribution: str = Field(description="Distribution name, e.g. heinzel-clock.")
    status: Literal["upgraded", "unchanged", "failed", "skipped"] = Field(
        description="`upgraded` (a newer version or commit is installed), `unchanged` (it is as new as its install "
        "spec allows), `failed` (it couldn't be moved to the new hz; see `reason`) or `skipped` (kept as installed, "
        "its repository not read)."
    )
    before: str | None = Field(description="Version installed before; none if it couldn't be told.")
    after: str | None = Field(description="Version installed now; none if the plugin is no longer installed.")
    disabled: bool = Field(
        default=False,
        description="Whether the plugin does not work with the new hz at all and was taken out of the installation: "
        "it is not loaded until a release that allows the new hz is added (`next`).",
    )
    reason: str | None = Field(default=None, description="Why it failed, and what became of it.")
    next: list[str] = Field(default_factory=list, description="Commands that bring a failed plugin back.")
    pinned: str | None = Field(
        default=None,
        description="The tag, commit, file or exact version its install spec pins it to, so an update cannot move "
        "it; none if it follows a branch or the package index.",
    )
    checked: bool = Field(
        default=True,
        description="Whether the update asked for its newest version; false when the plugin update stopped before it.",
    )


class PluginPlan(BaseModel):
    """What a confirmed `hz system update` would do to one installed plugin."""

    distribution: str = Field(description="Distribution name, e.g. heinzel-clock.")
    installed: str | None = Field(description="Version installed now; none if it couldn't be told.")
    target: str | None = Field(default=None, description="The newer release it would move to; none if it stays.")
    action: Literal["update", "current", "refresh", "kept", "unreadable"] = Field(
        description="`update` (a newer release was found; a pin to the installed version or commit moves with it), "
        "`current` (asked, nothing newer), `refresh` (it follows a branch or a range, which the update asks again) or "
        "`kept` (its source is a tag, a branch commit without release tags, a folder or a URL, it is installed newer "
        "than its newest stable release, it couldn't be asked, it was skipped or it is kept by choice: an update "
        "leaves it as it is) or `unreadable` (its repository can't be read: skip or keep it, or the update stops)."
    )
    detail: str = Field(default="", description="Why, in one plain line: what it is pinned to or why it was not asked.")
    moves_to: str | None = Field(
        default=None,
        description="The requirement an update a person agreed to installs it from, when its pin moves: a version "
        "floor on the package index, or the commit of its release tag. None if its install spec stays as it is.",
    )
    remembered: bool | None = Field(
        default=None, description="Set when you chose to keep it at its installed version (`hz system keep`)."
    )


class UpdatePlan(BaseModel):
    """What `hz system update` would change, shown before a person agrees."""

    current: str = Field(description="Heinzelmännchen version installed now.")
    latest: str | None = Field(description="The newest release on the channel, when it could be asked.")
    target: str | None = Field(
        default=None,
        description="The release Heinzelmännchen moves to; none when it stays, or follows main, which names none.",
    )
    core: str = Field(description="What happens to Heinzelmännchen itself, in one line.")
    left_out: str | None = Field(
        default=None,
        description="What is newer but not offered, and why, such as a release that did not pass its tests; also when "
        "the installed version did not. None when nothing was left out.",
    )
    plugins: list[PluginPlan] = Field(default_factory=list[PluginPlan], description="Each installed plugin.")
    desktop: bool = Field(
        default=False, description="Whether a desktop app is installed that the update can bring along afterwards."
    )
    desktop_running: bool = Field(default=False, description="Whether that desktop app is open now.")
    desktop_variant: Literal["native", "electron"] | None = Field(
        default=None, description="Which desktop app that is: native or electron, from its bundle id."
    )
    daemon: bool = Field(default=False, description="Whether the daemon and the web server restart onto the update.")
    token: str = Field(
        default="",
        description="Names exactly this plan. Pass it back as `plan` with `yes`: the update then installs what was "
        "shown, or changes nothing and answers with the new plan if a release appeared in between.",
    )


class KeptPlugin(BaseModel):
    """A plugin held at its installed version: kept by choice, or skipped."""

    distribution: str = Field(description="Distribution name, e.g. heinzel-clock.")
    version: str | None = Field(description="Version installed; none if it couldn't be told.")
    once: bool = Field(
        default=False,
        description="Skipped rather than kept: it updates again by itself once its repository can be read.",
    )


class KeptReport(BaseModel):
    """The plugins kept at their installed version, and what the call changed."""

    kept: list[KeptPlugin] = Field(default_factory=list[KeptPlugin], description="Each kept plugin.")
    message: str = Field(default="", description="What changed; empty when the call only listed.")


class ChannelReport(BaseModel):
    """The update channel, and what a switch changes."""

    channel: str = Field(description="The channel followed now: stable, beta, dev or main.")
    changed: bool = Field(description="Whether this call switched the channel.")
    statement: str = Field(description="What the switch changes; said before anything happens.")
    dev: str | None = Field(
        default=None,
        description="The release Dev takes today, as the updater asks for it; none when it can't be asked now.",
    )
    beta: str | None = Field(default=None, description="The release Beta takes today; none when it can't be asked now.")
    beta_is_stable: bool = Field(
        default=False, description="Whether nothing is on Beta now, so that it takes Stable's release."
    )
    dev_candidate: bool = Field(
        default=False, description="Whether Dev's release is a build or a release candidate by its number."
    )
    left_out: str | None = Field(
        default=None,
        description="What is newer than the followed channel's release but not offered, and why, such as a release "
        "that did not pass its tests; also when the installed version did not.",
    )
    installed: str = Field(default="", description="The hz version running here.")
    installed_ahead: bool = Field(
        default=False,
        description="Whether that version is newer than the followed channel's newest release: it stays until the "
        "channel is as new, never downgraded.",
    )
    installed_candidate: bool = Field(
        default=False,
        description="Whether that version is a release candidate: on stable it stays until stable is as new, never "
        "downgraded.",
    )


class AutomaticUpdates(BaseModel):
    """The automatic-updates setting, as an update run by hand reports it."""

    enabled: bool = Field(description="The setting `auto_update`: whether hz updates itself and its plugins.")
    channel: str = Field(default="stable", description="The setting `update_channel`: whose releases it installs.")
    check_every_minutes: int = Field(description="How often the web server checks for the newest release.")
    core_min_age_hours: int = Field(description="How old a release of hz must be before it is installed.")
    plugin_min_age_hours: int = Field(description="How old a plugin's release must be before it is installed.")
    next_check_at: dt.datetime | None = Field(
        default=None, description="When the running web server checks next, as it says; none when it can't say."
    )
    check_hold: str | None = Field(
        default=None, description="Why no next check time is known: none scheduled, or the web server didn't answer."
    )
    not_accepted: list[str] = Field(
        default_factory=list[str],
        description="One line per newer release automatic updates hold back, such as a plugin release too new for "
        "`auto_update_plugin_min_age_hours`, with when it is accepted. This command installs them now.",
    )


class UpdateResult(BaseModel):
    """What `hz system update` did, or why it left the installation as it was."""

    before: str = Field(description="Heinzelmännchen version installed before.")
    after: str = Field(description="Heinzelmännchen version installed now; the same as `before` if nothing changed.")
    latest: str | None = Field(
        description="Highest published release in SemVer order, when it was asked for: for an installation pinned to "
        "a release tag, a branch, a commit or a local source; none otherwise or if it couldn't be asked."
    )
    pinned_to: str | None = Field(
        description="The release tag, branch, commit, path, URL or version specifier the installation is pinned to "
        "now; none if it follows a git repository's default branch or the package index without a specifier."
    )
    updated: bool = Field(description="Whether Heinzelmännchen was reinstalled.")
    message: str = Field(description="What happened, or what the installation is pinned to and how to move it.")
    next: list[str] = Field(description="Commands that would move the installation, when it was left pinned.")
    left_out: str | None = Field(
        default=None,
        description="What the channel has that is newer but did not pass its tests, or not yet, or that nobody could "
        "say; or what the tests said of the version asked for by its number. The message says it too.",
    )
    plugins: list[PluginUpdate] = Field(
        default_factory=list[PluginUpdate],
        description="What happened to each installed plugin: upgraded together with hz, unchanged or failed. A plugin "
        "that doesn't allow the new hz never blocks it.",
    )
    automatic: AutomaticUpdates | None = Field(
        default=None,
        description="Whether automatic updates are on and what they install, so a run by hand says why it was needed.",
    )
    heads: list[HeadRefresh] = Field(
        default_factory=list[HeadRefresh],
        description="What each installed long-running head runs after the update, as its live process reported it.",
    )
    plan: UpdatePlan | None = Field(
        default=None,
        description="What the update would change, when this answer is a preview or what it was run with.",
    )
    seconds: float | None = Field(default=None, description="How long the update took, in seconds.")
    previewed: bool = Field(
        default=False,
        description="Whether this was only a preview (`--preview`, or a plan that changed since it was shown), or the "
        "person said no to a version that did not pass its tests: nothing was changed.",
    )


class AnnouncedUpdate(BaseModel):
    """What an automatic update of exactly the announced versions did (ADR 0116)."""

    updated: bool = Field(description="Whether the announced versions are installed now and the new hz started.")
    after: str = Field(description="The hz version installed now.")
    restored: bool = Field(description="Whether hz and every plugin were put back as they were.")
    refused: bool = Field(description="Whether the update installed but didn't start: it is never tried again.")
    blocked: bool = Field(
        default=False,
        description="Whether nothing was installed because a plugin waits for the person's choice (`message` says "
        "which and how); the news stays and applies once that changes.",
    )
    message: str = Field(description="What happened, in one plain message.")
    trial: TrialStart | None = Field(default=None, description="How the new hz's trial start went, when there was one.")
    heads: list[HeadRefresh] = Field(
        default_factory=list[HeadRefresh],
        description="What each installed long-running head runs after the update, as its live process reported it.",
    )


Format = Literal["text", "markdown", "yaml", "json"]


class ToolReference(BaseModel):
    """The reference, rendered."""

    format: Format = Field(description="The format of `text`.")
    count: int = Field(description="How many operations it describes.")
    text: str = Field(description="The reference in that format.")
