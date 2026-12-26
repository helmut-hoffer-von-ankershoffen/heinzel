"""The update service's channels, Stable, Beta, Dev and main, and the next release's hint."""

__lazy_modules__ = [
    "heinzel.modules.system._github",
    "heinzel.modules.system._listed_releases",
    "heinzel.modules.system._models",
    "heinzel.modules.system._service",
    "heinzel.modules.system.updater",
    "heinzel.modules.system.updater._update_rules",
]

import logging
import shlex
from contextlib import suppress
from pathlib import Path

from packaging.requirements import Requirement
from packaging.version import InvalidVersion, Version

from heinzel import HeinzelError, __version__
from heinzel.kernel import (
    CorePin,
    ReleaseCache,
    WheelRelease,
)
from heinzel.kernel._logging import get_logger, log_event
from heinzel.modules.system import _channel_file
from heinzel.modules.system._github import RateLimitedError
from heinzel.modules.system._listed_releases import DEFAULT_REPOSITORY
from heinzel.modules.system._models import UpdateResult
from heinzel.modules.system._service import RELEASE_TIMEOUT
from heinzel.modules.system.updater import _github_kept
from heinzel.modules.system.updater._update_install import UpdateInstall
from heinzel.modules.system.updater._update_rules import (
    AGREED,
    ASKS_AGAIN,
    DEFAULT_BRANCH,
    PLACEHOLDER_TAG,
    UpdateChannel,
    core_line,
    is_newer,
    parse_version,
    rate_limited_lookup,
    stays_line,
    stays_pinned,
)
from heinzel.modules.system.updater._update_steps import Steps
from heinzel.services.core._durable_state import StateUnreadableError
from heinzel.services.install import _chosen_wheel
from heinzel.services.install._channels import (
    CANDIDATE_CHANNELS,
    ChannelFileError,
    NothingOfferedError,
    label,
    shown_version,
)
from heinzel.services.install._passed import Choice, Named, NoVerdictError, beside, newest_passed, verdict

log = get_logger("update")
CHOICE, LOST, SIGNED = "Your choice", "Earlier choice", "Signed list"
"""The rows that say what an update by hand replaces or starts again."""
TODAY_SECONDS = 300
"""How long the answer of `channel_today` is kept for one repository: a Settings page and an open Updates pane ask it
again and again, and each ask is an unauthenticated GitHub request shared with the updater's own budget."""
_today: dict[str, tuple[float, Choice]] = {}
_STABLE = ("stable", "release")
"""Stable by its name and its earlier one (ADR 0114)."""


class UpdateChannels(UpdateInstall):
    """Moves the installation within or between the update channels."""

    _today_failure: str | None = None
    """Why `channel_today` last knew nothing, when the signed channel file or a release's missing verdict said so."""

    def _asked_latest(self, current: str, channel: UpdateChannel = "stable") -> str | None:
        """Hz's newest release: the one an agreed plan asked, else asked now; None if it can't be asked.

        A rate-limited lookup is remembered in `_lookup_failure`, so the update says so instead of only staying.
        """
        self._lookup_failure = None
        if (agreed := AGREED.get()).planned and agreed.core is not None:
            return agreed.core
        try:
            return self._newest(channel, current)
        except RateLimitedError as exc:
            self._lookup_failure = rate_limited_lookup(exc.reset)
            return None
        except (ChannelFileError, NoVerdictError, NothingOfferedError) as exc:
            self._lookup_failure = f"{exc}."
            return None
        # Isolation boundary: whatever the package source raises, the plan says it couldn't be asked.
        except Exception:  # noqa: BLE001
            return None

    def _again(self, current: str, channel: str) -> dict[str, str]:
        """What an update by hand replaces or starts again, by its row's name; it decides on this one look.

        Raises:
            StateUnreadableError: If hz can't read now whether a person chose the installed release.
        """
        found: dict[str, str] = {}
        shown, follows = shown_version(current), "Stable" if channel in {"stable", "release"} else label(channel)
        pin = self._installation.core_pin()
        choice = None if self._state is None else _chosen_wheel.choice(self._state.folder, pin)
        if choice == "chosen":
            found[CHOICE] = (
                f"You chose hz {shown} yourself. This update replaces it if {follows} has a newer one, and hz then "
                "updates itself; else your choice stays."
            )
        elif choice == "lost":
            found[LOST] = (
                f"Your earlier choice can't be read; hz {shown} may be one. This update follows {follows} from now on "
                "and replaces it with what is newer there."
            )
        if (signed := self._signed_list()) is not None and signed.problem == "damaged":
            found[SIGNED] = (
                "hz can't read which signed release list it used last. This update starts again from today's."
            )
        return found

    def _core_said(
        self, current: str, latest: str | None, channel: str, named: Named | None
    ) -> tuple[str | None, str, str | None]:
        """The version the update would move hz to, if any, and what the plan says of hz itself.

        Last, what was left out for `latest`, or what `named`'s tests said. An installation that is pinned on purpose
        stays, and the plan says so in the update's own words.
        """
        pin = self._installation.core_pin()
        if pin is not None and stays_pinned(pin, channel):
            why = self._pinned(pin, current).message.splitlines()[0]
            return None, self._said_before(f"hz {shown_version(current)} stays. {why}", current, channel), None
        moves = latest is not None and channel != "main" and is_newer(latest, current)
        left_out = None if latest is None else self.left_out(channel, current) if named is None else named.doubt
        line = core_line(current, latest, channel, self._lookup_failure, chosen=named is None and left_out is not None)
        return latest if moves else None, self._said_before(line, current, channel), left_out

    def _said_before(self, line: str, current: str, channel: str) -> str:
        """The plan's `line` about hz, and what the update would say before it, also that it would be refused now."""
        try:
            return "\n".join([line, *self._again(current, channel).values()])
        except StateUnreadableError as refused:
            return f"{line}\n{refused}"

    def _signed_list(self) -> _channel_file.ChannelFile | None:
        repository, cache = getattr(self._releases, "repository", None), getattr(self._releases, "cache_dir", None)
        if not isinstance(repository, str) or not isinstance(cache, Path):
            return None
        return _channel_file.ChannelFile(repository, cache)

    def _looked_by_hand(self, current: str, channel: UpdateChannel) -> str | None:
        """The newest release for a plan a person asks for, anew: it sees what the update will, and changes no note."""
        _github_kept.ask_again()
        with _channel_file.by_hand("look"):
            if channel not in _STABLE:
                return self._asked_latest(current, channel)
            _today.pop(self._today_key("stable") or "", None)  # a look without an answer leaves nothing to say
            if (latest := self._asked_latest(current, channel)) is not None:
                self._look_beside(latest)
        return latest

    def _look_beside(self, latest: str) -> None:
        """Keep for `left_out` which final releases newer than Stable's `latest` it leaves out, and why (ADR 0209)."""
        if (key := self._today_key("stable")) is None:
            return
        try:
            choice = beside(self._releases, WheelRelease(latest, "", ""), RELEASE_TIMEOUT)
        # Isolation boundary: naming what is left out must not stop an update to what passed.
        except Exception:  # noqa: BLE001
            choice = Choice(WheelRelease(latest, "", ""))
        _today[key] = (self._clock(), choice)

    def _by_hand(self, steps: Steps, source: str | None, current: str, channel: UpdateChannel) -> UpdateResult:
        """The update a person started: it says what it replaces or starts again, then does.

        Raises:
            StateUnreadableError: If hz can't read now whether a person chose the installed release; nothing changed.
        """
        if source is not None:  # names its own release, and is noted as chosen
            return self._update(source, current, channel)
        for name, detail in (again := self._again(current, channel)).items():
            steps.again(name.lower().replace(" ", "-"), name, detail)
        if SIGNED in again and (signed := self._signed_list()) is not None:
            with _channel_file.by_hand("start"), suppress(ChannelFileError, OSError):  # else the note stays as it is
                signed.read(RELEASE_TIMEOUT)
        result = self._update(source, current, channel)
        if LOST in again and self._state is not None:
            try:
                _chosen_wheel.start_again(self._state.folder, self._installation.core_pin())
            except (HeinzelError, OSError) as exc:  # the release still counts as chosen; the doctor says so
                problem = type(exc).__name__
                log_event(log, "update.own_wheel.unnoted", level=logging.WARNING, outcome="error", error=problem)
        return result

    def _newest(self, channel: str, current: str) -> str:
        """The newest release on Beta or Dev that passed its tests, else on stable, asked now.

        The plan and `hz system channel` ask here. Whatever the release source raises passes through.
        """
        if channel not in CANDIDATE_CHANNELS:
            return self._latest(current)
        return self._offered(channel, current).release.version

    def _offered(self, channel: str, current: str) -> Choice:
        """What Beta or Dev offers hz `current`, asked now, with what it left out (`newest_passed`, ADR 0209).

        The answer is kept for `channel_today`, so the channel says next what the plan or the update just learned, and
        on the followed channel for the hints (`ReleaseCache`). Whatever the release source raises passes through.
        """
        choice = newest_passed(self._releases, channel, RELEASE_TIMEOUT, current=current)
        if (key := self._today_key(channel)) is not None:
            _today[key] = (self._clock(), choice)
        cache = getattr(self._releases, "cache_dir", None)
        if choice.passed and isinstance(cache, Path) and getattr(self._releases, "channel", None) == channel:
            ReleaseCache(cache).remember(choice.release.version, channel=channel)
        return choice

    def left_out(self, channel: str, current: str = __version__) -> str | None:
        """What `channel` left out for the release it named last, and why, as someone with hz `current` reads it.

        Asks nothing: call it once `channel_today`, `channel_summary` or a plan named that release. None when nothing
        was left out.
        """
        return None if (kept := self._left_beside(channel)) is None else kept.said(current)

    def _left_beside(self, channel: str) -> Choice | None:
        """What the last look at `channel` kept; for Stable, which nothing asks again before this, only while new."""
        stable = channel in _STABLE
        kept = _today.get(self._today_key("stable" if stable else channel) or "")
        return None if kept is None or (stable and self._clock() - kept[0] >= TODAY_SECONDS) else kept[1]

    def named(self, version: str, current: str = __version__) -> Named:
        """The published release `version`, for a person on Dev who asks for exactly that one (ADR 0209).

        Raises:
            HeinzelError: If `version` is none, is older than hz `current`, or no such release can be installed.
        """
        try:
            wanted = str(Version(version))
        except InvalidVersion:
            msg = f"`{version}` is no version; a version reads like 0.9.100 or 0.9.99rc76."
            raise HeinzelError(msg) from None
        _github_kept.ask_again()
        shown = shown_version(wanted)
        if Version(wanted) < parse_version(current):
            msg = f"hz {shown} is older than {shown_version(current)}, which you have; hz never goes back."
            raise HeinzelError(msg)
        try:
            found = self._releases.named(wanted, RELEASE_TIMEOUT)
        # Isolation boundary: whatever the package source raises, the user gets one error, and nothing was changed.
        except Exception as exc:
            msg = f"hz {shown} can't be installed ({exc}); nothing was changed."
            raise HeinzelError(msg) from exc
        if found.passed or not is_newer(wanted, current):
            return Named(found.release)
        try:
            out = verdict(found, self._releases.marker(wanted, RELEASE_TIMEOUT))
        except (OSError, ValueError, TypeError):
            return Named(found.release, f"{NoVerdictError(wanted)}.")
        return Named(found.release, None if out is None else out.doubt)

    def _own_wheel(self, pin: CorePin, channel: str) -> bool:
        """Whether hz is installed from a release wheel that hz itself chose (`_chosen_wheel`)."""
        return _chosen_wheel.follows(None if self._state is None else self._state.folder, pin, channel)

    def _note_own(self, requirement: str) -> None:
        """Note the release wheel hz is about to install as its own; not being able to never stops an update."""
        if self._state is None:
            return
        try:
            _chosen_wheel.note_own(self._state.folder, requirement)
        except (HeinzelError, OSError) as exc:
            log_event(log, "update.own_wheel.unnoted", level=logging.WARNING, outcome="error", error=type(exc).__name__)

    def _today_key(self, channel: str) -> str | None:
        """Where `channel_today` keeps an answer; None when the release source names no repository."""
        repository = getattr(self._releases, "repository", None)
        if not isinstance(repository, str):
            return None
        return repository if channel == "dev" else f"{repository}#{channel}"

    def _update(self, source: str | None, current: str, channel: UpdateChannel) -> UpdateResult:
        pin, requirements = self._installation.core_pin(), self._installation.requirements()
        if pin is None or not requirements:
            msg = "Heinzelmännchen wasn't installed with `uv tool install`; update it the way you installed it."
            raise HeinzelError(msg)
        plugins = self._installation.plugin_pins()
        if source is not None:
            if self._state is not None:  # first: a choice that can't be noted would be undone by the next update
                _chosen_wheel.note_chosen(self._state.folder, source)
            return self._install(source, pin, plugins, current=current, latest=None, target=source, automatic=False)
        generation = self._automatic_generation(current)
        if channel == "main":
            result = self._install(
                self._at(pin, DEFAULT_BRANCH),
                pin,
                plugins,
                current=current,
                latest=None,
                target=None,
                channel="main",
                generation=generation,
            )
            return self._with_release_hint(pin, result)
        if stays_pinned(pin, channel):
            return self._with_plugins(self._pinned(pin, current), pin, plugins, generation)
        if channel in CANDIDATE_CHANNELS:
            return self._to_wheel(pin, plugins, current, generation, channel)
        return self._to_stable(pin, plugins, current, generation)

    def _to_stable(self, pin: CorePin, plugins: list[CorePin], current: str, generation: str | None) -> UpdateResult:
        """Follow stable from a release, main, the default branch or the index; it names what was left out, and why."""
        beside_it = self._left_beside("stable")  # now: the install may take longer than this is kept
        if pin.is_release_wheel:
            result = self._from_wheel(pin, plugins, current, generation)
        elif pin.kind == "release":
            result = self._to_latest_release(pin, plugins, current, generation)
        elif pin.kind == "ref" and pin.ref == DEFAULT_BRANCH:
            result = self._switch_to_releases(pin, plugins, current, generation)
        else:
            latest = self._asked_latest(current) if pin.git is None else None
            result = self._install(
                pin.requirement,
                pin,
                plugins,
                current=current,
                latest=latest,
                target=None,
                generation=generation,
                exact_core=self._exact_core(pin, current, latest),
            )
        return self._saying(
            result, None if result.latest is None or beside_it is None else beside_it.said(result.after)
        )

    @staticmethod
    def _saying(result: UpdateResult, left_out: str | None) -> UpdateResult:
        """`result` with what its channel left out, also as the last lines of its message."""
        if left_out is None:
            return result
        return result.model_copy(update={"message": f"{result.message}\n{left_out}", "left_out": left_out})

    def _stable_agreed(self, current: str) -> str:
        """Stable's release: the one the agreed plan named, else asked now; what the source raises passes through."""
        agreed = AGREED.get()
        return agreed.core if agreed.planned and agreed.core is not None else self._latest(current)

    @staticmethod
    def _exact_core(pin: CorePin, current: str, latest: str | None) -> str | None:
        """The hz an update of an index installation ends at: Stable's `latest`, or the one it has.

        That one too when nobody could say which is `latest`, or when a range the person asked for doesn't allow it: uv
        would take another one there, which may not have passed. None when the requirement names one version or git.
        """
        requirement = Requirement(pin.requirement)
        one = any(s.operator in ("==", "===") and not s.version.endswith(".*") for s in requirement.specifier)
        if pin.git is not None or requirement.url is not None or one:
            return None
        newer = latest is not None and Version(latest) > parse_version(current)
        return latest if newer and requirement.specifier.contains(str(latest), prereleases=True) else current

    @staticmethod
    def _at(pin: CorePin, ref: str) -> str:
        """The requirement at `ref`, of the default repository if the installation isn't from git."""
        if pin.git is not None:
            return pin.at(ref)
        return f"{pin.name} @ git+https://github.com/{DEFAULT_REPOSITORY}@{ref}"

    def _to_wheel(
        self,
        pin: CorePin,
        plugins: list[CorePin],
        current: str,
        generation: str | None,
        channel: UpdateChannel,
    ) -> UpdateResult:
        """Install the newest release of Dev or Beta that passed its tests, or stable once newer, from its own wheel.

        On Dev the release a person asked for by its number instead (`Agreed.named`). Nothing happens when that would
        move back. The result names what was left out, and why.

        Raises:
            HeinzelError: If the releases can't be asked for.
        """
        named = AGREED.get().named
        try:
            choice = self._offered(channel, current) if named is None else Choice(named.release)
        except NoVerdictError as exc:  # hz stays, as its plan says; the plugins the plan names update all the same
            return self._with_plugins(self._unasked(pin, current, f"{exc}."), pin, plugins, generation)
        # Isolation boundary: whatever the package source raises, the user gets one error with what to do.
        except Exception as exc:
            msg = (
                f"Could not ask for the newest release on {label(channel)} ({exc}); "
                f"hz {shown_version(current)} stays as it is."
            )
            raise HeinzelError(msg) from exc
        newest = choice.release
        if Version(newest.version) <= parse_version(current):
            said = choice.said(current)
            message = stays_line(current, newest.version, channel, chosen=said is not None)
            if named is not None:
                message = f"hz {shown_version(current)} is installed already."
            message = message if said is None else f"{message}\n{said}"
            same = UpdateResult(
                before=current,
                after=current,
                latest=newest.version,
                pinned_to=pin.ref,
                updated=False,
                message=message,
                next=[],
                left_out=said,
            )
            return self._with_plugins(same, pin, plugins, generation)
        self._note_own(newest.wheel)
        result = self._install(
            f"{pin.name} @ {newest.wheel}#sha256={newest.sha256}",
            pin,
            plugins,
            current=current,
            latest=newest.version,
            target=f"{label(channel)} {shown_version(newest.version)}",
            channel=channel,
            generation=generation,
        )
        said = choice.said(newest.version)
        if named is not None and named.doubt is not None:
            said = f"{named.doubt} You asked for it by its number; the next one that passes its tests replaces it."
        return self._saying(result, said)

    @staticmethod
    def _unasked(pin: CorePin, current: str, why: str) -> UpdateResult:
        """That hz `current` stays because nobody could say whether a newer release passed its tests."""
        return UpdateResult(
            before=current,
            after=current,
            latest=None,
            pinned_to=pin.ref,
            updated=False,
            message=f"hz {shown_version(current)} stays: {why}",
            next=[],
            left_out=why,
        )

    def _from_wheel(self, pin: CorePin, plugins: list[CorePin], current: str, generation: str | None) -> UpdateResult:
        """Move from Beta or Dev to stable once it is as new; until then hz stays, because nothing ever downgrades.

        Raises:
            HeinzelError: If Stable's release can't be asked for.
        """
        try:
            stable = self._stable_agreed(current)
        # Isolation boundary: whatever the package source raises, the user gets one error with what to do.
        except Exception as exc:
            msg = (
                f"Could not ask for the newest stable release ({exc}); hz {shown_version(current)} stays as it is.\n"
                f"{_unanswered(exc)}"
            )
            raise HeinzelError(msg) from exc
        if Version(stable) < parse_version(current):
            message = (
                f"{stays_line(current, stable, 'stable')} Your data is unchanged.\n"
                "To follow Beta or Dev again: hz system channel --to beta --yes, or --to dev --yes"
            )
            ahead = UpdateResult(
                before=current, after=current, latest=stable, pinned_to=pin.ref, updated=False, message=message, next=[]
            )
            return self._with_plugins(ahead, pin, plugins, generation)
        return self._install(
            f"{pin.name}>={stable}",
            pin,
            plugins,
            current=current,
            latest=stable,
            target=f"stable {stable}",
            channel="stable",
            generation=generation,
            exact_core=stable,  # the index may have a newer one that is not Stable yet
        )

    def channel_summary(self, selected: UpdateChannel, current: str = __version__) -> str:
        """Where the next update goes on the chosen channel; asks the network and changes nothing."""
        chosen = "stable" if selected == "release" else selected
        effect = self._channel_effect(chosen, current).replace("That update", "The next update", 1)
        return f"You are on {label(chosen)}. {effect}"

    @staticmethod
    def is_candidate(version: str) -> bool:
        """Whether `version` is a pre-release such as a release candidate; False for what can't be parsed."""
        try:
            return Version(version).is_prerelease
        except ValueError:
            return False

    def dev_today(self) -> tuple[str | None, bool]:
        """What Dev takes today (`channel_today`)."""
        return self.channel_today("dev")

    def channel_today(self, channel: str) -> tuple[str | None, bool]:
        """The release Beta or Dev offers today and whether its number names a build or a release candidate.

        (None, False) when it can't be asked. The same question the channel's update asks; it changes nothing. A known
        answer is kept `TODAY_SECONDS` per repository; not knowing is never kept, so the next read asks again.
        """
        now = self._clock()  # the service's monotonic clock
        key = self._today_key(channel)
        if key is not None and (kept := _today.get(key)) and now - kept[0] < TODAY_SECONDS:
            return kept[1].release.version, self.is_candidate(kept[1].release.version)
        try:
            version = self._newest(channel, __version__)
        # Isolation boundary: not knowing the channel's release must not stop showing it; the caller says so.
        except Exception as exc:  # noqa: BLE001
            self._today_failure = str(exc) if isinstance(exc, (ChannelFileError, NoVerdictError)) else None
            return None, False
        return version, self.is_candidate(version)

    def nothing_on_beta(self) -> bool:
        """Whether Beta has no release of its own now and takes Stable's; False when either can't be asked."""
        beta, _candidate = self.channel_today("beta")
        return beta is not None and beta == self._asked_latest(__version__)

    def waits(self, channel: str, current: str = __version__) -> bool:
        """Whether hz `current` is newer than all `channel` offers, so it stays; False when that can't be asked."""
        if channel == "main":
            return False
        early = channel in CANDIDATE_CHANNELS
        newest = self.channel_today(channel)[0] if early else self._asked_latest(current)
        return newest is not None and is_newer(current, newest)

    def channel_statement(self, selected: UpdateChannel, target: UpdateChannel, current: str = __version__) -> str:
        """What choosing `target` changes, said before it happens; asks the network and changes nothing."""
        chosen = "stable" if target == "release" else target
        if chosen == ("stable" if selected == "release" else selected):
            return f"You are already on {label(chosen)}, with hz {shown_version(current)}. Nothing changes."
        lines = [
            f"Moves from {label(selected)} to {label(chosen)}. Nothing is installed until you run hz system update."
        ]
        lines.append(self._channel_effect(chosen, current))
        lines.append("Your settings, plugins and data stay. Switch again at any time; the choice survives updates.")
        return "\n".join(lines)

    def _channel_effect(self, chosen: str, current: str) -> str:
        try:
            if chosen in CANDIDATE_CHANNELS:
                newest, _candidate = self.channel_today(chosen)  # kept a while: Settings and the pane ask it often
                if newest is None:
                    msg = self._today_failure or "the releases could not be read"
                    raise LookupError(msg)  # noqa: TRY301 - said below like any other failure to ask
                said = self.left_out(chosen, current)
                beside = "" if said is None else f"\n{said}"
                if not is_newer(newest, current):
                    return f"{stays_line(current, newest, chosen, chosen=said is not None)}{beside}"
                what = "the newest build, sooner and less tested"
                if chosen == "beta":
                    what = "the next release, still being tried out"
                    if self.nothing_on_beta():
                        what = "Stable's release, because nothing is on Beta right now"
                return (
                    f"That update moves hz {shown_version(current)} to {label(chosen)} {shown_version(newest)}: "
                    f"{what}.{beside}"
                )
            if chosen == "main":
                return f"That update moves hz {shown_version(current)} to the newest commit of main."
            _today.pop(self._today_key("stable") or "", None)  # a look without an answer leaves nothing to say
            stable = self._newest("stable", current)
            self._look_beside(stable)
        # Isolation boundary: not knowing the versions must not stop the choice; the statement says so.
        except Exception as exc:  # noqa: BLE001
            return f"The newest {label(chosen)} version could not be asked for now ({exc})."
        said = self.left_out("stable", current)
        beside_it = "" if said is None else f"\n{said}"
        if not is_newer(stable, current):
            return f"{stays_line(current, stable, 'stable', chosen=said is not None)}{beside_it}"
        moves = f"That update moves hz {shown_version(current)} to stable {stable}, which has passed acceptance."
        return f"{moves}{beside_it}"

    def _switch_to_releases(
        self, pin: CorePin, plugins: list[CorePin], current: str, generation: str | None
    ) -> UpdateResult:
        """Reinstall from the newest release's tag, unless that is a downgrade.

        Raises:
            HeinzelError: If the latest release can't be asked for.
        """
        try:
            latest = self._stable_agreed(current)
        # Isolation boundary: whatever the package source raises, the user gets one error with what to do.
        except Exception as exc:
            msg = f"Could not ask for the latest release ({exc}); hz {current} stays at {pin.ref}.\n{_unanswered(exc)}"
            raise HeinzelError(msg) from exc
        if Version(latest) < parse_version(current):
            message = (
                f"hz {current} (main) is ahead of the latest release, {latest}; it moves to releases with the next "
                "release.\nTo stay on main: hz system update --channel main"
            )
            ahead = UpdateResult(
                before=current, after=current, latest=latest, pinned_to=pin.ref, updated=False, message=message, next=[]
            )
            return self._with_plugins(ahead, pin, plugins, generation)
        return self._install(
            self._at(pin, f"v{latest}"),
            pin,
            plugins,
            current=current,
            latest=latest,
            target=f"v{latest}",
            channel="releases",
            generation=generation,
        )

    def _to_latest_release(
        self, pin: CorePin, plugins: list[CorePin], current: str, generation: str | None
    ) -> UpdateResult:
        try:
            latest = self._stable_agreed(current)
        # Isolation boundary: whatever the package source raises, the user gets one error with what to do.
        except Exception as exc:
            source = shlex.quote(pin.source_at(PLACEHOLDER_TAG))
            msg = (
                f"Could not ask for the latest release ({exc}); hz {current} stays at {pin.ref}.\n"
                f"{_unanswered(exc)}\nOr move to a release you choose: hz system update --source {source}"
            )
            raise HeinzelError(msg) from exc
        if Version(latest) <= parse_version(current):
            current_release = UpdateResult(
                before=current,
                after=current,
                latest=latest,
                pinned_to=pin.ref,
                updated=False,
                message=stays_line(current, latest, "stable")
                if is_newer(current, latest)
                else f"hz {current} is up to date (releases).",
                next=[],
            )
            return self._with_plugins(current_release, pin, plugins, generation)
        return self._install(
            pin.at(f"v{latest}"),
            pin,
            plugins,
            current=current,
            latest=latest,
            target=f"v{latest}",
            generation=generation,
        )

    def _release_hint(self, pin: CorePin, after: str) -> tuple[str | None, str | None]:
        """The newest release, and the command that moves to it, if it is newer than `after`; else None for both."""
        try:
            latest = self._latest(after)
        except Exception:  # noqa: BLE001 - isolation boundary: without the latest release there is nothing to suggest
            return None, None
        if Version(latest) <= parse_version(after):
            return latest, None
        release = (
            f"git+https://github.com/{DEFAULT_REPOSITORY}@v{latest}" if pin.git is None else pin.source_at(f"v{latest}")
        )
        return latest, f"hz system update --source {shlex.quote(release)}"

    def _with_release_hint(self, pin: CorePin, result: UpdateResult) -> UpdateResult:
        """`result` of an in-place update, with a line about a release newer than what is installed now."""
        latest, command = self._release_hint(pin, result.after)
        if command is None:
            return result.model_copy(update={"latest": latest})
        message = f"{result.message}\nA release newer than this build exists: run {command} to switch to releases."
        return result.model_copy(update={"latest": latest, "message": message, "next": [command]})

    def _pinned(self, pin: CorePin, current: str) -> UpdateResult:
        """Say what the installation is pinned to and which commands move it; change nothing."""
        latest, to_release = self._release_hint(pin, current)
        commands = [to_release] if to_release else []
        what = f"the latest release ({latest})" if latest else "a release"
        match pin.kind:
            case "commit":
                message = f"Pinned to commit {pin.ref}."
                if to_release:
                    message += f" To update to {what} run: {to_release}"
            case "ref":
                to_ref = f"hz system update --source {shlex.quote(pin.source_at(str(pin.ref)))}"
                commands.append(to_ref)
                message = f"Pinned to {pin.ref}; to get its newest commit run: {to_ref}"
                if to_release:
                    message += f"\nA release newer than this build exists: run {to_release} to switch to releases."
            case _:  # a local directory or file, or a URL
                message = f"Installed from {pin.ref}; to update, run hz system update --source with a newer build."
                if to_release:
                    message += f"\nA release newer than this build exists: run {to_release} to switch to releases."
        return UpdateResult(
            before=current,
            after=current,
            latest=latest,
            pinned_to=pin.ref,
            updated=False,
            message=message,
            next=commands,
        )


def _unanswered(exc: Exception) -> str:
    """When hz asks again after `exc` kept it from learning which release is Stable's."""
    return rate_limited_lookup(exc.reset) if isinstance(exc, RateLimitedError) else ASKS_AGAIN
