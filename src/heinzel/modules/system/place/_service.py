"""Service of the place module: which place and which clock count for whoever asks now (ADR 0251)."""

__lazy_modules__ = ["heinzel.modules.system.place._asked", "heinzel.modules.system.place._unlisted"]

import contextlib
import hashlib
import os
import sys
from datetime import UTC, datetime, tzinfo
from pathlib import Path
from typing import TYPE_CHECKING, Final

from pydantic import ValidationError

from heinzel import Config, HeinzelError, ModuleSettings, Settings
from heinzel.modules.system.place._answer import CREDIT, OnlineTown
from heinzel.modules.system.place._asked import AskedFile
from heinzel.modules.system.place._kept import WORKSPACE, Device, Known, Measured, PlaceFiles, Switches
from heinzel.modules.system.place._models import PlaceDevice, PlaceSaid, PlaceSettings, PlacesView, WorkspaceTown
from heinzel.modules.system.place._towns import EXACT, ROUGH, Town, Towns
from heinzel.modules.system.place._unlisted import BY_HAND, Unlisted, point_of
from heinzel.services.ai._callers import caller_or_none
from heinzel.spec._place import (
    CURRENT,
    KNOWN,
    TOGETHER_KM,
    Age,
    Asker,
    BothPlaces,
    Fix,
    Place,
    Places,
    Word,
    fixed,
    kilometres,
    minutes_of,
    who_asks,
    zone_of,
)

if TYPE_CHECKING:
    from collections.abc import Callable

SECTION: Final = "system.place"
_ON: Final = {
    "iphone-app": "an iPhone",
    "ipad-app": "an iPad",
    "mac-app": "a Mac",
    "desktop-app": "a computer",
    "phone-browser": "a browser on a phone",
    "browser": "a browser",
}
_APPS: Final = frozenset({"iphone-app", "ipad-app", "mac-app"})
_WHY: Final = {
    "denied": "location is off on {this}",
    "off": "“Know where I am” is off on {this}",
    "insecure": "this address is not secure, so the browser gives no place",
}
_NOT_TOLD: Final = "not told to other programs"
_FORGOTTEN: Final = "it was forgotten; “Use where I am” tells it again"
_LOCALTIME: Final = Path("/etc/localtime")
_SEEN_AGAIN: Final = 60
"""Seconds within which a device that was heard is not written down again."""


class _Org(ModuleSettings):
    """The one thing of the profile that counts here."""

    timezone: str | None = None


class PlaceService(Places):
    """Where the person is and where the workspace runs, and the clock of each."""

    def __init__(self, config: Config, hz: Settings) -> None:
        """Create the service; the configuration and hz's folders are injected."""
        self._config = config
        self._files = PlaceFiles(hz.cache_dir, hz.state_dir)
        self.towns = Towns()
        self.clock: Callable[[], datetime] = lambda: datetime.now(UTC)
        self.portable: Callable[[], bool] = _portable
        self.zone_name: Callable[[], str] = _zone_name
        asked = AskedFile(hz.cache_dir)
        self._online = Unlisted(self._files, asked, lambda: self.towns, self._as_set, self._now)

    # What the Heinzels, the weather and every page ask ----------------------------------------------------------------

    def both(self) -> BothPlaces:
        """Both places for whoever asks; an outside agent hears only the workspace's, where that is open.

        So does a Heinzel that answers a message of one: what it finds out goes into that answer.
        """
        now, asker, known = self.clock(), who_asks(), self._files.known(self.clock())
        if _from_outside() or (asker is not None and asker.outside):
            return BothPlaces(workspace=self._workspace(known)[0] if self._is_open() else None, why=_NOT_TOLD)
        if asker is None and _at_this_mac():
            workspace, there = self._workspace(known)
            if there is not None or workspace is not None:
                return BothPlaces(person=workspace, workspace=workspace, together=True)
        key = self._whose(known, asker)
        device = known.devices.get(key)
        elsewhere = self._another_time(device, known, asker, now)
        person = self._place(device.fix, now, device, elsewhere or device.zone) if device and device.fix else None
        if person is None or not self._files.switches().wants(key):
            return BothPlaces(why=self._why(key, device, asker), workspace=self._workspace(known)[0])
        if not person.town:
            self._wonder(key)
        workspace, there = self._workspace(known)
        if person.age == "last":
            why = "the device used last is in another time zone" if elsewhere else "it has not been measured since"
            return BothPlaces(last=person, why=why, workspace=workspace)
        assert device is not None  # noqa: S101 - it has a place
        assert device.fix is not None  # noqa: S101 - as above
        together = there is not None and kilometres(device.fix.point, there) <= TOGETHER_KM
        return BothPlaces(person=person, workspace=workspace, together=together)

    def person_clock(self) -> tzinfo:
        """The clock of the device that asks; else of the own one used last, the profile's zone, or the workspace's.

        A device whose zone isn't known, such as a browser that hides it, sets no clock: the next of these does.

        The switch for jobs is about the place: whoever switched it off is still where that device shows the time.
        """
        if who_asks() is None and _at_this_mac():
            return self.workspace_clock()
        asker, known = who_asks() or Asker(), self._files.known(self.clock())
        those = map(known.devices.get, (asker.device, self._used_last(known)))
        said = zone_of(asker.zone) or next((zone for each in those if each and (zone := zone_of(each.zone))), None)
        if asker.minutes is not None:  # what it wrote then counts, also when the device has moved on since
            at = asker.at or self.clock()
            return said if said is not None and minutes_of(said, at) == asker.minutes else fixed(asker.minutes)
        return said or self._of_the_profile() or self.workspace_clock()

    def workspace_clock(self) -> tzinfo:
        """The zone of this Mac as it is set now."""
        return zone_of(self.zone_name()) or datetime.now().astimezone().tzinfo or UTC

    # What a device says -----------------------------------------------------------------------------------------------

    def heard(self, asker: Asker, credential: str, *, touched: bool) -> None:
        """A device asked something: its clock, and that the person is at it when they `touched` it just now."""
        now = self.clock()
        before = self._files.known(now).devices.get(asker.device)
        last = (before.used if touched else before.seen) if before is not None else None
        if last is not None and before and before.zone == asker.zone and (now - last).total_seconds() < _SEEN_AGAIN:
            return
        with self._files.change(now) as known:
            device = self._device(known, asker, credential)
            if touched:
                device.used = now

    def tell(  # noqa: PLR0913 - which device, and what it says
        self,
        asker: Asker,
        credential: str,
        word: Word,
        fix: Fix | None,
        *,
        guest: bool = False,
        pressed: bool = False,
    ) -> bool:
        """Keep what a device says of its place, in place of what it said before; whether it is wanted at all.

        `pressed`: the person pressed “Use where I am” for it, which brings back what they had forgotten.
        """
        if pressed:
            self._bring_back(asker.device)
        self._note_guest(asker.device, guest=guest)
        with self._files.change(self.clock()) as known:
            # Looked at under the lock: what is switched off meanwhile must not be written down after all.
            if not (wanted := self._files.switches().wants(asker.device)):
                word, fix = "off", None
            device = self._device(known, asker, credential)
            device.word, device.guest = "" if word == "given" else word, guest
            if word != "unknown":  # it couldn't measure: the last place stays, with its time
                device.fix = self._now_at_most(known, fix, device.zone) if word == "given" else None
        return wanted

    def _note_guest(self, device: str, *, guest: bool) -> None:
        """Keep whether a device is a guest's beside the switches: the places lie in a cache that may be cleaned."""
        if (device in self._files.switches().guests) is guest:
            return
        with contextlib.suppress(HeinzelError), self._files.switch() as switches:  # the cache holds it as well
            (switches.guests.add if guest else switches.guests.discard)(device)

    def wants_workspace(self) -> bool:
        """Whether the app that asks may measure where this Mac is; it asks each time before it does."""
        said_by = _device_that_asks()
        if self._files.known(self.clock()).workspace_from != said_by:
            with self._files.change(self.clock()) as known:  # so that its switch and its press count for this place
                known.workspace_from = said_by
        return self._files.switches().wants_workspace(said_by)

    def tell_workspace(self, fix: Fix | None) -> bool:
        """Keep where the Heinzel app on this very Mac says that the Mac is; None forgets it. Whether it is wanted."""
        said_by = _device_that_asks()
        with self._files.change(self.clock()) as known:
            wanted = self._files.switches().wants_workspace(said_by)
            known.workspace_from = said_by
            known.workspace = self._now_at_most(known, fix, self.zone_name()) if wanted else None
        return wanted

    def unpaired(self, credential: str) -> None:
        """Forget every device that came with a pairing that has ended."""
        mark = _mark(credential)
        with self._files.change(self.clock()) as known:
            known.devices = {key: device for key, device in known.devices.items() if device.credential != mark}

    # What the person sees and presses ---------------------------------------------------------------------------------

    def view(self) -> PlacesView:
        """Both places in words, for the person."""
        now, asker, both = self.clock(), who_asks(), self.both()
        known, switches = self._files.known(now), self._files.switches()
        why_not = self._why_no_workspace(known, switches)
        devices = [
            PlaceDevice(
                id=key,
                name=_ON.get(each.screen, "a device"),
                this=asker is not None and key == asker.device,
                used=each.used,
                know=switches.knows(key),
                jobs=self._works(key, each),
            )
            for key, each in known.devices.items()
        ]
        return PlacesView(
            you=self._said(both.person, both.last, both.why, self.person_clock(), now),
            workspace=self._said(both.workspace, None, why_not, self.workspace_clock(), now),
            together=both.together,
            same_time=self.same_time(now),
            devices=sorted(devices, key=lambda each: each.used or datetime.min.replace(tzinfo=UTC), reverse=True),
            tell_others=switches.tell_others,
            towns=self.towns.there,
        )

    def switch(self, *, know: bool | None, jobs: bool | None, device: str | None = None) -> PlacesView:
        """Change the switches of one device, the asking one when none is named.

        Off forgets its place, and that of the workspace where the app on this device says it.

        Raises:
            HeinzelError: If hz knows no such device, or its files can't be written.
        """
        key = self._named(device)
        with self._files.switch() as switches:
            if know is not None:
                switches.know[key] = know
            if jobs is not None:
                switches.jobs[key] = jobs
        if know is False:
            self._forget_place(key)
        return self.view()

    def forget(self, device: str | None = None) -> PlacesView:
        """Forget the place of a device, or of the workspace, until “Use where I am” is pressed there again.

        Raises:
            HeinzelError: If hz knows no such device, or its files can't be written.
        """
        key = WORKSPACE if device == WORKSPACE else self._named(device)
        with self._files.switch() as switches:
            switches.forgotten[key] = True
            if key == WORKSPACE:  # a press there brings it back, also once the cache was cleaned
                said_by = self._files.known(self.clock()).workspace_from
                switches.workspace_from = said_by or switches.workspace_from
        self._forget_place(key)
        return self.view()

    def look_up(self) -> PlacesView:
        """Find the town that is set by hand, online where hz's list doesn't have it. It takes a few seconds at most."""
        self._online.wait_for_the_hand()
        return self.view()

    def tell_others(self, *, tell: bool) -> PlacesView:
        """Whether other programs may hear the workspace's town."""
        with self._files.switch() as switches:
            switches.tell_others = tell
        return self.view()

    def for_others(self) -> WorkspaceTown:
        """The workspace's town, as another program hears it."""
        place = self._workspace()[0] if self._is_open() else None
        return WorkspaceTown(
            known=place is not None,
            town=place.name if place else "",
            country=place.country if place else "",
            credit=place.credit if place else "",
            clock=str(self.workspace_clock()),
        )

    # Which one counts -------------------------------------------------------------------------------------------------

    def _whose(self, known: Known, asker: Asker | None) -> str:
        """The device whose place counts: the one that asks; else the own one used last with its switch for jobs on."""
        if asker is not None and asker.device:
            return asker.device
        own = [(each.used, key) for key, each in known.devices.items() if each.used and self._works(key, each)]
        return max(own)[1] if own else ""

    def _used_last(self, known: Known) -> str:
        """The person's own device used last whose zone is known, also a browser.

        A guest's only where it is switched on for jobs.
        """
        own = [
            (each.used, key)
            for key, each in known.devices.items()
            if each.used and zone_of(each.zone) and (not each.guest or self._works(key, each))
        ]
        return max(own)[1] if own else ""

    def _another_time(self, device: Device | None, known: Known, asker: Asker | None, now: datetime) -> str:
        """The zone of the device used last where its clock shows another time than `device`, whose place would count.

        Then the person has moved on, and a place there would stand beside a clock that isn't its own.
        """
        if device is None or (asker is not None and asker.device):
            return ""
        last = known.devices.get(self._used_last(known))
        here, there = zone_of(device.zone), zone_of(last.zone) if last is not None else None
        if last is None or here is None or there is None or minutes_of(here, now) == minutes_of(there, now):
            return ""
        return last.zone

    def _knows(self, key: str) -> bool:
        return self._files.switches().knows(key)

    def _works(self, key: str, device: Device) -> bool:
        return self._files.switches().works(key, at_first=device.screen in _APPS and not device.guest)

    def _why(self, key: str, device: Device | None, asker: Asker | None) -> str:
        if device is None:
            return "" if asker is None or not asker.device else "this device has not said it"
        kind = _ON.get(device.screen, "a device").partition(" ")[2]
        this = f"{'this' if asker is not None and asker.device else 'the'} {kind}"
        if not self._knows(key):
            return _WHY["off"].format(this=this)
        if self._files.switches().waits(key):
            return _FORGOTTEN
        word = device.word
        if not word and device.fix is not None:
            return f"{this} could only measure it very roughly"
        return _WHY[word].format(this=this) if word in _WHY else "this device has not said it"

    def _place(self, fix: Measured, now: datetime, device: Device | None, zone: str) -> Place | None:
        if fix.accuracy > ROUGH:
            return None
        old = now - fix.at
        moved = bool(fix.zone and zone and fix.zone != zone)
        age: Age = "last" if moved or old > KNOWN else "now" if old <= CURRENT else "earlier"
        found = self.towns.at(fix.point, fix.accuracy)
        at = {"at": fix.at, "age": age, "on": _ON.get(device.screen, "") if device is not None else ""}
        if found is None and fix.answer is not None and fix.answer.town is not None:
            return _online(fix.answer.town, near=fix.accuracy > EXACT, **at)
        return _town(found[0], near=found[1], **at) if found else _nameless(fix.point, **at)

    def _workspace(self, known: Known | None = None) -> tuple[Place | None, tuple[float, float] | None]:
        """Measured while that is new; else set by hand; else the last one measured. With the point it is at."""
        now, switches = self.clock(), self._files.switches()
        known = known or self._files.known(now)
        fix = known.workspace if switches.wants_workspace(known.workspace_from) else None
        measured = self._place(fix, now, None, self.zone_name()) if fix is not None else None
        if measured is not None and not measured.town:
            self._wonder(WORKSPACE)
        by_hand = self._by_hand() if measured is None or measured.age == "last" else None
        if by_hand is not None:
            return by_hand, (by_hand.latitude, by_hand.longitude)
        if fix is None or measured is None:
            return None, None
        age = "last" if measured.age == "last" and self.portable() else "now"
        return measured.model_copy(update={"age": age, "on": "a Mac"}), fix.point

    def _by_hand(self) -> Place | None:
        said = self._settings(PlaceSettings, SECTION).workspace.strip()
        if not said:
            return None
        point = point_of(said)
        found = self.towns.at(point, 1000) if point is not None else None
        town = self.towns.named(said) if point is None else found[0] if found is not None else None
        if town is not None:
            return _town(town, on="a Mac")
        if (online := self._online.by_hand(said)) is not None:
            return _online(online, on="a Mac")
        self._wonder(BY_HAND)
        return _nameless(point, on="a Mac") if point is not None else None

    def _wonder(self, whose: str) -> None:
        """Have the map online asked. Not by a command in a terminal: it ends before an answer comes."""
        if not _in_a_terminal():
            self._online.wonder(whose)

    def _why_no_workspace(self, known: Known, switches: Switches) -> str:
        said = self._settings(PlaceSettings, SECTION).workspace.strip()
        if not said or self._by_hand() is not None:
            if not switches.knows(known.workspace_from):
                return "“Know where I am” is off in the Heinzel app on that Mac"
            if not switches.wants_workspace(known.workspace_from):
                return "it was forgotten; “Use where I am” in the Heinzel app on that Mac tells it again"
            return "the Heinzel app on that Mac says it"
        return self._online.why(said)

    def _is_open(self) -> bool:
        """A MacBook's place is its person's: others hear only one set by hand, or that of a Mac that stays."""
        return self._files.switches().tell_others and (self._by_hand() is not None or not self.portable())

    def _of_the_profile(self) -> tzinfo | None:
        return zone_of(self._settings(_Org, "org").timezone or "")

    def _now(self) -> datetime:
        return self.clock()

    def _as_set(self) -> PlaceSettings | None:
        """The settings of this module, or None while they can't be read: then nobody knows that asking is allowed."""
        try:
            return self._config.reread().settings(PlaceSettings, SECTION)
        except (HeinzelError, ValidationError):
            return None

    def _settings[S: ModuleSettings](self, kind: type[S], section: str) -> S:
        try:
            return self._config.reread().settings(kind, section)
        except (HeinzelError, ValidationError):
            return kind()  # a damaged file: as if nothing was set

    # The devices ------------------------------------------------------------------------------------------------------

    def _device(self, known: Known, asker: Asker, credential: str) -> Device:
        now = self.clock()
        device = known.devices.setdefault(asker.device, Device(seen=now))
        device.seen, device.credential = now, _mark(credential)
        device.screen, device.zone = asker.screen or device.screen, asker.zone or device.zone
        return device

    def _now_at_most(self, known: Known, fix: Fix | None, zone: str) -> Measured | None:
        if fix is None:
            return None
        return known.measured(fix.model_copy(update={"at": min(fix.at, self.clock()), "zone": zone}))

    def _named(self, device: str | None) -> str:
        asker = who_asks()
        key = device or (asker.device if asker is not None else "")
        if not key or (device and device not in self._files.known(self.clock()).devices):
            msg = "hz knows no such device; `hz system place show` lists them"
            raise HeinzelError(msg)
        return key

    def _bring_back(self, key: str) -> None:
        """The person pressed for this device, and so for the workspace where its app says that place."""
        switches = self._files.switches()
        said_by = self._files.known(self.clock()).workspace_from or switches.workspace_from
        again = [key, *([WORKSPACE] if said_by == key else [])]
        if any(map(switches.waits, again)):
            with self._files.switch() as switches:
                switches.forgotten |= dict.fromkeys(again, False)

    def _forget_place(self, key: str) -> None:
        """Take it out of the file; what one Mac measured for its person and for the workspace goes together."""
        with self._files.change(self.clock(), forgets=True) as known:
            if key in {WORKSPACE, known.workspace_from}:
                known.workspace = None
            if (device := known.devices.get(key)) is not None:
                device.fix = None

    def _said(self, place: Place | None, last: Place | None, why: str, clock: tzinfo, now: datetime) -> PlaceSaid:
        here = now.astimezone(clock)
        if place is None and last is None:
            note = f"Not known: {why}." if why else "Not known."
        else:
            told = place or last
            assert told is not None  # noqa: S101 - one of them is there
            at = f", {told.at.astimezone(clock):%Y-%m-%d %H:%M}" if told.at is not None else ", set by hand"
            on = f", from {told.on}" if told.on and told.at is not None else ""
            note = f"{'Last known: ' if place is None or told.age == 'last' else ''}{told.full}{on}{at}."
        return PlaceSaid(known=place is not None, place=place or last, clock=str(clock), time=here, note=note)


def _town(town: Town, *, near: bool = False, **more: object) -> Place:
    said = {"town": town.said, "near": near, "region": town.region, "country": town.country}
    return Place.model_validate(said | {"latitude": town.latitude, "longitude": town.longitude} | more)


def _online(town: OnlineTown, *, near: bool = False, **more: object) -> Place:
    """A town the map online names. Its words are a stranger's, which the credit tells whoever passes them on."""
    said = {"town": town.name, "near": near, "region": town.region, "country": town.country, "credit": CREDIT}
    return Place.model_validate(said | {"latitude": town.latitude, "longitude": town.longitude} | more)


def _nameless(point: tuple[float, float], **more: object) -> Place:
    """Only one decimal, some ten kilometres: nobody hears more of where the person is than a town would say."""
    return Place.model_validate({"latitude": round(point[0], 1), "longitude": round(point[1], 1)} | more)


def _device_that_asks() -> str:
    asker = who_asks()
    return asker.device if asker is not None else ""


def _from_outside() -> bool:
    """Whether an agent asks that is no Heinzel of this hz: over MCP, with a token, or another program."""
    caller = caller_or_none()
    return caller is not None and caller.agent and caller.kind != "heinzel"


def _in_a_terminal() -> bool:
    """Whether this is one command, whose process ends with its answer."""
    caller = caller_or_none()
    return caller is not None and (caller.kind, caller.id) == ("person", "cli")


def _at_this_mac() -> bool:
    """Whether a person types `hz` in a terminal of this very computer. SSH says so; tmux and screen hide it."""
    if not _in_a_terminal() or not sys.stdin.isatty():
        return False
    return not any(os.environ.get(name) for name in ("SSH_CONNECTION", "SSH_TTY", "TMUX", "STY"))


def _mark(credential: str) -> str:
    return hashlib.sha256(f"place\n{credential}".encode()).hexdigest()[:16]


def _portable() -> bool:
    """Whether this computer has a battery, so that it may be anywhere."""
    import psutil  # noqa: PLC0415 - only when somebody asks for the place

    try:
        return psutil.sensors_battery() is not None
    except (AttributeError, OSError, RuntimeError):
        return True  # not known: then its place is taken for its person's


def _zone_name() -> str:
    """The zone of this Mac as it is set now: `TZ`, else /etc/localtime."""
    _, _, linked = str(_LOCALTIME.resolve()).partition("zoneinfo/")
    return next((name for name in (os.environ.get("TZ", "").removeprefix(":"), linked) if zone_of(name)), "")
