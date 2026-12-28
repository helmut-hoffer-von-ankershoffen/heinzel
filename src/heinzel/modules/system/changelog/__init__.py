"""The changelog submodule of system: release notes of the installed version, and of the releases newer than it."""

__lazy_modules__ = [
    "heinzel.modules.system._github",
    "heinzel.modules.system._listed_releases",
    "heinzel.modules.system._models",
    "heinzel.modules.system._plain_notes",
    "heinzel.modules.system._plain_words",
    "heinzel.modules.system._service",
]

import time
import urllib.error
from datetime import datetime
from importlib.resources import files
from itertools import groupby
from operator import attrgetter
from pathlib import Path
from typing import Annotated, ClassVar

from packaging.version import InvalidVersion, Version
from pydantic import AliasChoices, Field, SecretStr
from pydantic_settings import SettingsConfigDict
from rich.console import Group, RenderableType
from rich.rule import Rule
from rich.style import Style
from rich.text import Text

from heinzel import HeinzelError, Kernel, Module, ModuleSettings, __version__
from heinzel.kernel import Installation
from heinzel.modules.system._github import RateLimitedError
from heinzel.modules.system._listed_releases import clean
from heinzel.modules.system._models import Change, PlainNotes, ReleaseNotes, ReleaseTime
from heinzel.modules.system._plain_notes import leads_to, notes_of, plain_notes
from heinzel.modules.system._plain_words import NONE
from heinzel.modules.system._service import RELEASE_TIMEOUT, GitHubReleases, github_releases, release_time
from heinzel.services.install._channels import shown_version

FILENAME = "CHANGELOG.md"

RATE_LIMITED = frozenset({403, 429})
"""Statuses GitHub answers with when the rate limit is exhausted."""


class ChangelogSettings(ModuleSettings):
    """Settings of the changelog module: the `[system.changelog]` table or `HZ_SYSTEM_CHANGELOG__*` variables."""

    # The aliases are environment variable names; the field name still works in the TOML table and in code.
    model_config = SettingsConfigDict(populate_by_name=True)
    section_title: ClassVar[str | None] = "Release notes"  # the heading in Settings
    ignored_in_project: ClassVar[frozenset[str]] = frozenset({"github_token"})

    github_token: SecretStr | None = Field(
        default=None,
        validation_alias=AliasChoices("HZ_SYSTEM_CHANGELOG__GITHUB_TOKEN", "GH_TOKEN", "GITHUB_TOKEN"),
        title="GitHub token",
        description="A GitHub token for reading what newer releases bring, which works without "
        "one at a lower rate limit. Also read from GH_TOKEN or GITHUB_TOKEN, used with "
        "GitHub only, and never by the hourly update check.",
        json_schema_extra={"x-expert": True},
    )


module = Module("changelog", "Release notes of the installed version and of newer releases.")
module.settings(ChangelogSettings)


def as_markdown(text: str, *, hyperlinks: bool = True) -> RenderableType:
    """Render the changelog as Markdown, showing text like `heinzel-<name>` verbatim.

    Rich's parser reads `<name>` as inline HTML and drops it; the changelog contains no HTML, so turn HTML off.
    Third-party notes get `hyperlinks=False`: a link shows its target next to its text instead of hiding it.
    """
    from markdown_it import MarkdownIt  # noqa: PLC0415 - only terminal changelog rendering needs a parser
    from rich.markdown import Markdown  # noqa: PLC0415 - API/web results are data, not terminal Markdown

    markdown = Markdown(text, hyperlinks=hyperlinks)
    markdown.parsed = MarkdownIt("commonmark", {"html": False}).enable("strikethrough").enable("table").parse(text)
    return markdown


def local_time(moment: datetime) -> str:
    """`moment` in this machine's time zone with the zone shown, e.g. `2026-11-22 08:41 CET`."""
    return moment.astimezone().strftime("%Y-%m-%d %H:%M %Z")


def render_released(result: ReleaseTime) -> RenderableType:
    """Show the local publication time or a labeled changelog date."""
    if result.source == "github" and result.published_at:
        return Text(f"hz {result.version} was released {local_time(result.published_at)}.")
    if result.source == "changelog" and result.day:
        return Text(f"The changelog for hz {result.version} is dated {result.day.isoformat()}.")
    return Text(f"When hz {result.version} was released is not known.")


def render(result: str | list[ReleaseNotes]) -> RenderableType:
    """The installed changelog, or each newer release under a heading with its date and page."""
    if isinstance(result, str):
        return as_markdown(result)
    if not result:
        return Text(f"hz {__version__} is the latest release; nothing newer to show.")
    parts: list[RenderableType] = [
        Text(
            f"{len(result)} {'release is' if len(result) == 1 else 'releases are'} newer than the installed "
            f"hz {__version__}, newest first:",
            style="bold",
        )
    ]
    for release in result:
        when = local_time(release.published_at) if release.published_at else release.date and release.date.isoformat()
        title = f"hz {release.version}" + (f" ({when})" if when else "")
        parts.append(Rule(Text(title, style="bold"), align="left"))
        if release.url:
            parts.append(Text(release.url, style="dim"))
        parts.append(as_markdown(release.notes or "_No release notes._", hyperlinks=False))
    parts.append(Text("Update with: hz system update"))
    return Group(*parts)


@module.operation(render=render)
def changelog(
    installation: Installation,
    settings: ChangelogSettings,
    kernel: Kernel,
    newer: Annotated[
        bool,
        Field(
            description="Show what the newer releases of your update channel bring instead, newest first, at most ten; "
            "asks PyPI and GitHub. As JSON: a list of {version, date, notes, url}."
        ),
    ] = False,
) -> str | list[ReleaseNotes]:
    """Show the installed version's changelog as Markdown, or with `--newer` what newer releases bring.

    Only `--newer` uses the network: GETs with a `heinzel/<version>` User-Agent to PyPI for the versions and to
    `raw.githubusercontent.com` for the changelog at each release's tag. For another repository in the uv tool receipt,
    or when those don't answer, to the GitHub releases API, a few pages at most, with the GitHub token of the settings
    (GH_TOKEN, GITHUB_TOKEN) if one is set; unauthenticated otherwise.

    Raises:
        HeinzelError: If the changelog is not part of this installation, or, with `--newer`, GitHub can't be asked.
    """
    if newer:
        return _newer(github_releases(installation, kernel), settings.github_token)
    if text := _read_changelog():
        return text
    msg = f"{FILENAME} is not packaged with this installation of Heinzelmännchen."
    raise HeinzelError(msg)


def _read_changelog() -> str:
    packaged = files("heinzel").joinpath(FILENAME)
    if packaged.is_file():
        return packaged.read_text(encoding="utf-8")
    # Editable installs don't contain the force-included copy; read it from the repository root instead.
    source_tree = Path(__file__).resolve().parents[5] / FILENAME
    return source_tree.read_text(encoding="utf-8") if source_tree.is_file() else ""


def _render_change(change: Change) -> Text:
    line = Text(f"- {change.place}: {change.title}" if change.place else f"- {change.title}")
    if change.number is not None:
        line.append(" ")
        line.append(f"#{change.number}", style=Style(dim=True, link=change.url))
    return line


def render_news(result: list[PlainNotes]) -> RenderableType:
    """Each version with its day, its sentences and its changes; a test version says first what it is."""
    if not result:
        return Text(f"hz {__version__} is the latest release; nothing newer to show.")
    parts: list[RenderableType] = []
    if (test := leads_to(result[0].version)) is not None:
        parts.append(Text(f"{result[0].version} is test version {test[1]} on the way to {test[0]}."))
    for notes in result:
        title = shown_version(f"hz {notes.version}") + (f" ({notes.day.isoformat()})" if notes.day else "")
        parts.append(Rule(Text(title, style="bold"), align="left"))
        parts += [Text(f"- {line}") for line in notes.sentences]
        for kind, changes in groupby(notes.changes, key=attrgetter("kind")):
            parts.append(Text(kind or "Changes", style="bold"))
            parts += [_render_change(change) for change in changes]
        if not notes.sentences and not notes.changes:
            parts.append(Text(NONE))
    parts.append(Text("Everything, for programmers: hz system changelog", style="dim"))
    return Group(*parts)


@module.operation(render=render_news)
def news(
    installation: Installation,
    settings: ChangelogSettings,
    kernel: Kernel,
    newer: Annotated[
        bool,
        Field(description="Show what the newer releases of your update channel bring instead; asks PyPI and GitHub."),
    ] = False,
) -> list[PlainNotes]:
    """Show what is new in your version and the ones before it, in at most eight plain sentences each.

    The changes of each follow below them. Sentences and titles are those the pull requests were merged with, not a
    summary: nothing is asked and nothing is made up. A test version has all of its own number before it.
    `hz system changelog` is the file itself, with every commit.
    """
    if not newer:
        return plain_notes(_read_changelog(), __version__)
    return [
        notes_of(release.version, release.date, release.notes)
        for release in _newer(github_releases(installation, kernel), settings.github_token)
    ]


@module.operation(render=render_released)
def released(installation: Installation, kernel: Kernel, settings: ChangelogSettings) -> ReleaseTime:
    """Show the installed version's GitHub publication time or changelog date.

    The GitHub publication time is cached. When unavailable, the command shows the date recorded in the changelog.
    """
    return release_time(installation, kernel.settings.cache_dir, __version__, _read_changelog(), settings.github_token)


def _newer(releases: GitHubReleases, token: SecretStr | None) -> list[ReleaseNotes]:
    try:
        Version(__version__)
    except InvalidVersion as exc:
        msg = f"hz {__version__} is no release version, so no release is newer or older than it."
        raise HeinzelError(msg) from exc
    try:
        return releases.newer_than(__version__, RELEASE_TIMEOUT, token)
    except RateLimitedError as exc:
        when = f" until {time.strftime('%H:%M', time.localtime(exc.reset))}" if exc.reset else " for now"
        msg = (
            f"GitHub takes no more questions from this network{when}. Try again then, or read what is new on "
            f"https://github.com/{releases.repository}/releases."
        )
        raise HeinzelError(msg) from exc
    # Offline or an odd answer: one clear error, never a traceback.
    except (OSError, ValueError, TypeError) as exc:
        # An HTTPError reads best whole (it carries the status); others by reason.
        reason: object = exc
        if isinstance(exc, urllib.error.URLError) and not isinstance(exc, urllib.error.HTTPError):
            reason = exc.reason
        reason = clean(str(reason))
        hint = ""
        if token is None and isinstance(exc, urllib.error.HTTPError) and exc.code in RATE_LIMITED:
            hint = " Set GH_TOKEN or GITHUB_TOKEN for a higher rate limit."
        msg = (
            f"Could not read what is newer than hz {__version__} ({reason}). Try again in a minute, "
            f"or read it on https://github.com/{releases.repository}/releases.{hint}"
        )
        raise HeinzelError(msg) from exc
