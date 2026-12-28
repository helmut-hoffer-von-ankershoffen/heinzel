"""Which release of each plugin automatic updates install: the newest that is old enough and fits (ADR 0116, 0137).

Not only the newest one counts. A plugin that releases several times a day would never arrive, because each release
starts the minimum age again. So its releases are looked at from the newest back, down to the installed one: the first
that is old enough, fits hz and can move with what it needs installs now, and the next follows once it is old enough.
A release that was withdrawn while it waited (yanked, or its GitHub Release or tag gone) is no longer there and is
passed over. That a newer release exists says nothing against an older one.
"""

__lazy_modules__ = ["heinzel.modules.system.updater._plugin_closure"]

from collections.abc import Callable, Iterator
from dataclasses import replace
from datetime import datetime
from typing import cast

from packaging.requirements import Requirement
from packaging.utils import canonicalize_name

from heinzel.kernel import Installation, PluginNews, PluginRelease, PluginReleases
from heinzel.modules.system.updater._plugin_closure import choose, needed_core
from heinzel.services.install._channels import shown_version

MISFITS = 5
"""Releases of one plugin whose metadata is read at one check, newest first, to find one that fits; also kept."""
UNRELEASED = "its release tag has no published GitHub Release"
"""Why a tagged plugin release waits: only a published GitHub Release dates a tag (ADR 0137)."""

type OldEnough = Callable[[PluginRelease], bool]


class PluginChoice(PluginReleases):
    """The choice among a plugin's releases; `PyPIPluginReleases` finds them and supplies what is declared here."""

    _installation: Installation
    _followed: list[str]
    _bare: list[str]
    _unread_why: dict[str, str]
    _pinned_out: list[str]
    _unread: list[str]
    _requires: Callable[[str], list[str]]

    def __init__(self) -> None:
        """Nothing is known yet."""
        self._older: dict[str, Callable[[OldEnough], Iterator[PluginRelease]]] = {}
        """For each plugin with news: its releases between the newest and the installed one, newest first."""
        self._gone: dict[str, Callable[[], bool]] = {}
        """For each plugin with news: whether its installed version was withdrawn, asked only when that matters."""
        self._needs: dict[tuple[str, str, str | None], list[str] | None] = {}
        """What each release needs, as its metadata says; that never changes, so it is read once."""

    def _at_once(
        self, found: dict[str, PluginRelease], old_enough: OldEnough, timeout: float
    ) -> dict[str, datetime | None]:
        """The newest releases that don't have to wait on Dev, each with its cutoff."""
        raise NotImplementedError

    def release_requires(self, name: str, release: PluginRelease, timeout: float) -> list[str] | None:
        """What a release needs, from its metadata; None when it says another version."""
        raise NotImplementedError

    def announceable(self, timeout: float, old_enough: OldEnough) -> PluginNews:
        """For each plugin the newest release that is `old_enough` and fits, with what it needs; dependencies first.

        A release whose plugin needs another plugin newer moves only with that plugin's own release, in the same
        update; when that one can't move (too new, held, not released), an older release that can goes first, and so
        for one that an installed plugin or hz (`old_enough.core`, the hz installed with them) doesn't allow. A tagged
        release must say the version of its tag. One line says why the newest such release waits.
        When `old_enough` also has `waiting(name, release)` (an `AgeGate`), the release that comes next and the newest
        one get their lines too, with when automatic updates accept them.

        Raises:
            HeinzelError: If the installed versions can't be read safely (from `Installation`).
        """
        found = self.newer_releases(timeout)
        followed = list(self._followed)
        held = [*self._pinned_out, *self._unread]  # a pin never moves by itself: say which update moves it
        at_once = self._at_once(found, old_enough, timeout)
        core: str | None = getattr(old_enough, "core", None)
        young: dict[str, list[PluginRelease]] = {name: [] for name in found}
        why: dict[str, str] = {}
        fitting = {
            name: self._fitting(name, self._ready(name, release, at_once, old_enough, young[name]), core, why, timeout)
            for name, release in found.items()
        }
        chosen: dict[str, PluginRelease] = {}

        def following(name: str) -> tuple[str, list[str]] | None:
            chosen.pop(name, None)
            if (one := next(fitting[name], None)) is None:
                return None
            chosen[name] = one[0]
            return one[0].version, one[1]

        first = {name: one for name in found if (one := following(name)) is not None}
        order: list[str] = []
        if first:
            names = [canonicalize_name(Requirement(pin.requirement).name) for pin in self._installation.plugin_pins()]
            installed = self._installation.installed_versions(names)
            order, waiting = choose(
                installed,
                {name: self._requires(name) for name in installed},
                {name: version for name, (version, _) in first.items()},
                {name: needs for name, (_, needs) in first.items()},
                {name: release.version for name, release in found.items()},
                following,
            )
            for line in waiting:  # of several releases of a plugin, why the newest waits
                why.setdefault(line.split(" ", 1)[0], line)
        too_new: Callable[[str, PluginRelease], str | None] | None = getattr(old_enough, "waiting", None)
        if too_new is not None:
            due = [(name, release) for name, releases in young.items() for release in _next_and_newest(releases)]
            held += [text for name, release in due if (text := too_new(name, release)) is not None]
        held += [f"{n} {release.version} waits: {UNRELEASED}." for n, release in found.items() if _unreleased(release)]
        ask = getattr(old_enough, "ask_withdrawn", False)
        withdrawn = [name for name in order if ask and name in self._gone and self._gone[name]()]
        return PluginNews(
            {name: chosen[name] for name in order},
            [*held, *why.values()],
            followed,
            withdrawn,
            self._bare,
            self._unread_why,
        )

    def _ready(
        self,
        name: str,
        newest: PluginRelease,
        at_once: dict[str, datetime | None],
        old_enough: OldEnough,
        young: list[PluginRelease],
    ) -> Iterator[PluginRelease]:
        """The releases of `name` that may install now, newest first; those too new are added to `young` on the way.

        Yields:
            Each release, older ones only when the caller goes on.
        """
        if name in at_once and not _unreleased(newest):
            cutoff = at_once[name]
            yield newest if cutoff is None else replace(newest, attested_until=cutoff)
        elif not _unreleased(newest) and old_enough(newest):
            yield newest
        else:
            young.append(newest)
        for release in self._older[name](old_enough) if name in self._older else ():
            if old_enough(release):
                yield release
            else:
                young.append(release)

    def _fitting(
        self, name: str, ready: Iterator[PluginRelease], core: str | None, why: dict[str, str], timeout: float
    ) -> Iterator[tuple[PluginRelease, list[str]]]:
        """Those of `ready` that say their tag's version and allow hz `core`, with what they need.

        `why` gets one line for the newest that doesn't. Metadata is read for `MISFITS` releases at one check.

        Yields:
            Each release with its requirements.
        """
        read = 0
        for release in ready:
            key = (name, release.version, release.commit)
            if key not in self._needs:
                if read == MISFITS:
                    return
                read += 1
                try:
                    self._needs[key] = self.release_requires(name, release, timeout)
                except LookupError:  # its commit has no such project: one release, never the whole look
                    self._needs[key] = None
                except OSError:  # not reached now: this plugin waits for the next look, the others go on
                    why.setdefault(name, f"{name} {release.version} waits: its release couldn't be read just now.")
                    return
            needs = self._needs[key]
            if needs is None:
                why.setdefault(
                    name, f"{name} {release.version} waits: its tag names a commit that doesn't say that version."
                )
            elif core is not None and (wanted := needed_core(needs, core)) is not None:
                line = f"{name} {release.version} waits: it needs hz {wanted}, not hz {core}."
                why.setdefault(name, shown_version(line))
            else:
                yield release, needs


def _unreleased(release: PluginRelease) -> bool:
    """Whether it is a tag without a published GitHub Release, which never installs by itself."""
    return release.commit is not None and release.uploaded_at is None


def _next_and_newest(young: list[PluginRelease]) -> list[PluginRelease]:
    """Of the releases still too new, newest first: the one that is old enough first, and the newest."""
    dated = [release for release in young if release.uploaded_at is not None]
    if not dated:
        return []
    following = min(dated, key=lambda release: cast("datetime", release.uploaded_at))
    return [following] if following is dated[0] else [following, dated[0]]
