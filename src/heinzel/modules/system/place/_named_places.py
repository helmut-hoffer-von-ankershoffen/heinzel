"""The places a person named: set, changed, forgotten, and how they stand to each of them (ADR 0264).

The exact point stays on the person's own device. hz keeps a point with two decimals, and for each line around a place
on which side the person is, as their device told it. Which device that is, `_who_tells` decides. Between rounded
points hz says only what they can say: that somebody is clearly outside.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.system.place._moved_ids",
    "heinzel.modules.system.place._named_told",
    "heinzel.modules.system.place._towns",
]

import secrets
import uuid
from collections.abc import Callable, Iterable, Mapping, Sequence
from datetime import UTC, datetime, timedelta
from typing import Final, override

from pydantic import ValidationError

from heinzel import HeinzelError, Settings
from heinzel.modules.system.place._kept import Device, Known, PlaceFiles
from heinzel.modules.system.place._moved_ids import MovedIds
from heinzel.modules.system.place._named_kept import Everything, KeptPlace, NamedFile, Teller
from heinzel.modules.system.place._named_models import NamedPlacesView, NamedPlaceView, NamedTeller
from heinzel.modules.system.place._named_told import Circle, Said, answer, circles_of, mark_of, take
from heinzel.modules.system.place._towns import Towns
from heinzel.modules.system.place._who_tells import (
    APPS,
    IPAD,
    IPHONE,
    MAC,
    NOTHING_MORE,
    SILENT,
    Candidate,
    leading,
)
from heinzel.services.ai._callers import caller_or_none
from heinzel.services.core._user_features import users_feature_enabled
from heinzel.spec._named_places import (
    MOST_NAME,
    Crossed,
    NamedPlace,
    NamedPlaces,
    Standing,
    Whereabouts,
    plain_name,
)
from heinzel.spec._place import CURRENT, Fix, device_key, from_outside, kilometres, who_asks
from heinzel.spec._text import clean_text

SWITCH: Final = "home_and_work"
MOST: Final = 50
"""How many places somebody can name."""
LEAST_KM: Final = 0.2
MOST_KM: Final = 100.0
_EXACT: Final = 1_000
"""Up to how many metres a measurement may be off to stand for “here”."""
_ROUNDED_KM: Final = 1.6
"""How far two points with two decimals may be from the real ones, together."""
_WIDE: Final = ((1_000_000, 15.0), (200_000, 8.0), (50_000, 5.0), (0, 3.0))
"""How far a town of so many people reaches from its middle, in kilometres."""
_KIND: Final = {IPHONE: "iPhone", IPAD: "iPad", MAC: "Mac"}
_TAKEN_WORDS: Final = frozenset({"here", "workspace"})
"""They mean something else in a rule."""
_SHUT: Final = "“Places you name” is switched off in Settings"
_NOT_TOLD: Final = "Where your person is stays between them and you"
NO_PLACE: Final = "This place is not named any more"


class NotHereError(HeinzelError):
    """No device tells well enough where the person is. The message is for a Heinzel, `to_them` for the person."""

    def __init__(self, why: str, to_them: str) -> None:
        """Say why, in words for each of the two."""
        super().__init__(f"Nothing was set, for hz doesn't know where your person is now: {why}")
        self.to_them = f"Nothing was set, for hz doesn't know where you are now: {to_them}"


class NamedPlaceService(NamedPlaces):
    """The person's own places."""

    def __init__(self, hz: Settings) -> None:
        """Create the service; hz's folders are injected."""
        self._devices, self._file = PlaceFiles(hz.cache_dir, hz.state_dir), NamedFile(hz.state_dir)
        self._state, self.towns = hz.state_dir, Towns()
        self.clock: Callable[[], datetime] = lambda: datetime.now(UTC)
        self.switched_on: Callable[[], bool] = lambda: users_feature_enabled(SWITCH)

    # What rules and Heinzels ask --------------------------------------------------------------------------------------

    @override
    def all(self) -> list[NamedPlace]:
        """Every place, in the order they were named; none for anybody but the person and their own Heinzels."""
        return [] if _to_others() else [each.place for each in self._file.read(self.clock()).places]

    @override
    def standing(self, place: str, km: float | None = None) -> Standing:
        """How the person stands to a line around a place, or without `km` to the place itself."""
        if why := self._shut():
            return Standing(why=why)
        now = self.clock()
        kept = self._file.read(now)
        return self._look(kept, now).stands(place, km)

    @override
    def measured_distance(self, place: str) -> tuple[float, datetime] | None:
        if self._shut():
            return None
        now = self.clock()
        kept = self._file.read(now)
        return self._look(kept, now).measured_distance(place)

    @override
    def crossed(self, place: str, after: datetime) -> list[Crossed]:
        """What a device told of this place after a moment, the oldest first by its own time."""
        if self._shut():
            return []
        heard = [
            each.crossed
            for each in self._file.read(self.clock()).crossings
            if each.place == place and each.crossed.at > after
        ]
        return sorted(heard, key=lambda each: each.at)

    @override
    def whereabouts(self) -> Whereabouts:
        """Where the person is among their places; the last word of a device that is silent, with its time."""
        if why := self._shut():
            return Whereabouts(why=why)
        now = self.clock()
        kept = self._file.read(now)
        look = self._look(kept, now, last_word=True)
        stands = [(each.place, look.stands(each.place.id)) for each in kept.places]
        away = [(place, each.km) for place, each in stands if each.inside is not True and each.km is not None]
        at = [(place, each.since) for place, each in stands if each.inside]
        return Whereabouts(
            at=at,
            away=sorted(away, key=lambda each: each[1]),
            told=look.told,
            on=look.kind,
            why="" if at or away else next((each.why for _, each in stands if each.why), ""),
        )

    @override
    def tasks(self, place: str) -> list[str]:
        """What the tasks are called that need this place."""
        return [] if _to_others() else self._file.read(self.clock()).tasks.get(place, [])

    # What the person says ---------------------------------------------------------------------------------------------

    @override
    def set_here(self, name: str, km: float | None = None) -> NamedPlace:
        """Set a place to where the person is now, by the device they write on, else by their iPhone.

        Raises:
            HeinzelError: If no device tells that well enough; it says what to press.
        """
        self._refuse_shut()
        now = self.clock()
        fix = self._here(now)
        found = self.towns.at(fix.point, fix.accuracy)
        town = f"{found[0].said}, {found[0].country}" if found is not None else ""
        with self._file.held(now) as kept:
            before = self._meant(kept, name)
            near = km if km is not None else before.km if before is not None and not before.rough else 1.0
            place = NamedPlace(
                id=before.id if before is not None else f"place-{secrets.token_hex(4)}",
                name=before.name if before is not None else self._new_name(kept, name),
                latitude=fix.latitude,
                longitude=fix.longitude,
                km=_distance(near),
                zone=fix.zone,
                where=town,
                point=str(uuid.uuid4()),
            )
            _put(kept, KeptPlace(place=place, asked=now, known=now), now)
        return place

    def name_here(self, name: str) -> NamedPlace:
        """As `set_here`, for the person who presses it themselves.

        Raises:
            HeinzelError: If no device tells that well enough; it says to them what to press.
        """
        try:
            return self.set_here(name)
        except NotHereError as exc:
            raise HeinzelError(exc.to_them) from exc

    @override
    def set_town(self, name: str, town: str, km: float | None = None) -> NamedPlace:
        """Set a place to a town out of hz's own list; it is then as wide as that town.

        Raises:
            HeinzelError: If the list has no such town.
        """
        self._refuse_shut()
        found = self.towns.named(town)
        if not self.towns.there:
            msg = "This hz has no list of towns. Your person can set the place by saying so when they are there"
            raise HeinzelError(msg)
        if found is None:
            msg = (
                f"hz's own list has no town “{town.strip()[:60]}”, and hz looks it up nowhere else. Name the town with "
                "its country, like “Porto, Portugal”, or let your person say it when they are there"
            )
            raise HeinzelError(msg)
        wide = next(wide for people, wide in _WIDE if found.people >= people)
        now = self.clock()
        with self._file.held(now) as kept:
            before = self._meant(kept, name)
            place = NamedPlace(
                id=before.id if before is not None else f"place-{secrets.token_hex(4)}",
                name=before.name if before is not None else self._new_name(kept, name),
                latitude=round(found.latitude, 2),
                longitude=round(found.longitude, 2),
                km=max(wide, _distance(km) if km is not None else 0),
                where=", ".join(dict.fromkeys(filter(None, (found.said, found.region, found.country)))),
                rough=True,
                point=str(uuid.uuid4()),
            )
            _put(kept, KeptPlace(place=place, known=now), now)
        return place

    @override
    def change(self, place: str, *, name: str | None = None, km: float | None = None) -> NamedPlace:
        """Another name, or another distance; the point stays.

        Raises:
            HeinzelError: If there is no such place, or the name is another one's already.
        """
        self._refuse_shut()
        now = self.clock()
        with self._file.held(now) as kept:
            its = _there(kept, place)
            new = its.place.model_copy(
                update={
                    "name": self._new_name(kept, name, but=place) if name is not None else its.place.name,
                    "km": _distance(km) if km is not None else its.place.km,
                }
            )
            self._renamed(kept, its.place, new)
            if new != its.place:
                _put(kept, its.model_copy(update={"place": new}), now)
        return new

    @override
    def forget(self, place: str) -> None:
        """Forget a place, and what the devices told of it. Its rounded point stays for one day, for Undo.

        Raises:
            HeinzelError: If there is no such place.
        """
        if _to_others():
            raise HeinzelError(_NOT_TOLD)
        now = self.clock()
        with self._file.held(now) as kept:
            its = _there(kept, place)
            kept.places = [each for each in kept.places if each is not its]
            _leave(kept, its, now)

    @override
    def bring_back(self, place: str, *, name: str, km: float, point: str) -> NamedPlace:
        """Undo: a place is as it was, with the point it had.

        Raises:
            HeinzelError: If that is longer ago than a day, or its name is another one's by now.
        """
        self._refuse_shut()
        now = self.clock()
        with self._file.held(now) as kept:
            today = kept.one(place)
            those = [*([today] if today is not None else []), *reversed(kept.before)]
            was = next((e for e in those if e.place.id == place and e.place.point == point), None)
            if was is None:
                msg = "hz keeps where a place was for one day only, so there is no Undo any more; say the place anew"
                raise HeinzelError(msg)
            new = was.place.model_copy(update={"name": self._new_name(kept, name, but=place), "km": _distance(km)})
            self._renamed(kept, today.place if today is not None else new, new)
            _put(kept, KeptPlace(place=new, known=was.known), now)
        return new

    def _renamed(self, kept: Everything, was: NamedPlace, new: NamedPlace) -> None:
        if new.name != was.name:
            MovedIds(self._state).hold([each.place for each in kept.places], was.id)

    # What the devices and the background service say ------------------------------------------------------------------

    @override
    def told(self, credential: str, body: bytes) -> dict[str, object] | None:
        """Take what an app says, and answer what it shall watch; None when that is no such word."""
        try:
            said = Said.model_validate_json(body)
        except ValidationError:
            return None
        if credential == "session" and said.screen != MAC:  # only the Mac app has a page without a pairing
            return None
        now, key = self.clock(), device_key(credential, said.own)
        if not self._wants(key, self._devices.known(now)):
            self.drop(key)
            taken = [each.id for each in said.crossings]
            return {"v": 1, "revision": 0, "watch": False, "taken": taken, "places": [], "circles": []}
        with self._file.held(now) as kept:
            its = kept.tellers.setdefault(key, Teller(screen=said.screen, heard=now))
            its.credential = mark_of(credential)
            said.about(its, now)
            self._lead(kept, now)
            taken = take(kept, key, said, now)
            point = its.fix.point if its.fix is not None and now - its.fix.at <= CURRENT else None
            return answer(kept, key, taken, point)

    @override
    def needs(
        self, lines: Mapping[str, Sequence[float]], tasks: Mapping[str, Sequence[str]], heard: datetime | None
    ) -> bool:
        """Take which lines the rules need; whether the devices should be woken to hear of it."""
        now = self.clock()
        if not lines and not self._file.is_there():
            return False
        with self._file.held(now) as kept:
            named = {each.place.id for each in kept.places}
            wanted = {place: sorted(set(those)) for place, those in lines.items() if place in named and those}
            kept.lines, kept.revision = wanted, kept.revision + (wanted != kept.lines)
            kept.tasks = {place: list(those)[:MOST] for place, those in tasks.items() if place in named}
            kept.crossings = [
                each for each in kept.crossings if each.place in wanted and (heard is None or each.heard >= heard)
            ]
            self._lead(kept, now)
            waits = bool(wanted) and any(each.knows < kept.revision for each in kept.tellers.values())
            unheard, kept.asked_for = waits and kept.asked_for != kept.revision, kept.revision
            return unheard or _is_silent(kept, now)

    @override
    def unpaired(self, credential: str) -> None:
        """Forget what the devices told that came with a pairing that has ended."""
        mark = mark_of(credential)
        self._drop(lambda _, each: each.credential == mark)

    def drop(self, device: str) -> None:
        """Forget what one device told: its switch is off, or its person had its place forgotten."""
        self._drop(lambda key, _: key == device)

    def tidy(self) -> None:
        """Forget what the devices told whose place the person wants no more."""
        known = self._devices.known(self.clock())
        self._drop(lambda key, _: not self._wants(key, known))

    def _drop(self, whom: Callable[[str, Teller], bool]) -> None:
        now = self.clock()
        if not self._file.is_there() or not any(whom(*each) for each in self._file.read(now).tellers.items()):
            return
        with self._file.held(now) as kept:
            gone = {key for key, each in kept.tellers.items() if whom(key, each)}
            kept.tellers = {key: each for key, each in kept.tellers.items() if key not in gone}
            kept.drop_crossings_of(gone)
            self._lead(kept, now)

    def the_id(self, said: str) -> str:
        """The id of the place somebody means.

        Raises:
            HeinzelError: If there is none.
        """
        if (found := self.one(said)) is None:
            msg = f"There is no place “{clean_text(said)[:60]}”"
            raise HeinzelError(msg)
        return found.id

    def forget_unless_needed(self, place: str, *, sure: bool) -> None:
        """Forget a place, but not without a word that tasks need it.

        Raises:
            HeinzelError: If tasks need it and nobody said that they are sure.
        """
        if (tasks := self.tasks(place)) and not sure:
            named = ", ".join(f"“{each}”" for each in tasks)
            msg = f"Tasks need this place: {named}. Without it that part of them is not known. Say that you are sure"
            raise HeinzelError(msg)
        self.forget(place)

    # What the person sees ---------------------------------------------------------------------------------------------

    def view(self) -> NamedPlacesView:
        """All of it in words, for the person.

        Raises:
            HeinzelError: If somebody else asks.
        """
        if _to_others():
            raise HeinzelError(_NOT_TOLD)
        now, asker, on = self.clock(), who_asks(), self.switched_on()
        kept = self._file.read(now)
        look = self._look(kept, now)
        circles = [each for each in circles_of(kept, None) if each.needed]
        cannot = set(look.teller.cannot) if look.teller is not None else set[str]()
        its = look.teller
        return NamedPlacesView(
            on=on,
            places=[self._viewed(kept, each, look, on=on) for each in kept.places],
            tells=NamedTeller(
                name=_a_kind(its),
                this=asker is not None and asker.device == look.key,
                heard=its.heard,
                since=kept.leads_since if kept.leads == look.key else None,
            )
            if on and its is not None
            else None,
            missing=(self._missing(kept, look, now) if kept.places else "") if on else "",
            wished=len(circles),
            watched=sum(each.id not in cannot for each in circles) if its is not None else 0,
        )

    @staticmethod
    def _viewed(kept: Everything, its: KeptPlace, look: "_Look", *, on: bool) -> NamedPlaceView:
        place = its.place
        holders = [_a_kind(each) for each in kept.tellers.values() if place.point in each.holds]
        stands = look.stands(place.id) if on else Standing(why=_SHUT)
        return NamedPlaceView(
            id=place.id,
            name=place.name,
            km=place.km,
            where=place.where,
            rough=place.rough,
            point=place.point,
            known=its.known,
            held=sorted(set(holders)),
            near=stands.inside,
            away=round(stands.km, 1) if stands.km is not None else None,
            since=stands.since,
            why=stands.why,
            tasks=kept.tasks.get(place.id, []),
        )

    def missing(self) -> str:
        """What is missing so that hz hears when the person comes and goes, and what to press; empty when nothing."""
        now = self.clock()
        kept = self._file.read(now)
        return self._shut() or self._missing(kept, self._look(kept, now), now)

    @staticmethod
    def _missing(kept: Everything, look: "_Look", now: datetime) -> str:
        if look.teller is None:
            return _why_nobody(kept, now)
        if look.teller.screen != MAC and look.teller.may == "open":
            return (
                f"Your {look.kind} tells it only while the Heinzel app is open there. “Also when the app is closed”, "
                "under Settings > Places in that app, changes that"
            )
        return ""

    # Inside -----------------------------------------------------------------------------------------------------------

    def _shut(self) -> str:
        return _NOT_TOLD if _to_others() else "" if self.switched_on() else _SHUT

    def _refuse_shut(self) -> None:
        if why := self._shut():
            msg = f"Nothing was done: {why}"
            raise HeinzelError(msg)

    def _wants(self, key: str, known: Known) -> bool:
        """Whether this device's word counts: its person switched nothing of it off, and hz is their own."""
        device, switches = known.devices.get(key), self._devices.switches()
        guest = key in switches.guests or (device is not None and device.guest)
        return switches.wants(key) and switches.works(key, at_first=not guest)

    def _lead(self, kept: Everything, now: datetime) -> None:
        leads = self._leads(kept, now)
        if leads != kept.leads:
            kept.leads, kept.leads_since = leads, now if leads else None

    def _leads(self, kept: Everything, now: datetime) -> str:
        known = self._devices.known(now)
        those = [_candidate(key, each) for key, each in kept.tellers.items() if self._wants(key, known)]
        return leading(those, now, kept.leads)

    def _look(self, kept: Everything, now: datetime, *, last_word: bool = False) -> "_Look":
        """`last_word`: also that of a device that counts for no rule any more, up to a day old."""
        key, known = self._leads(kept, now), self._devices.known(now)
        told: datetime | None = None
        if not key and last_word:
            late = [
                (each.touched or each.heard, one)
                for one, each in kept.tellers.items()
                if self._wants(one, known) and each.may in {"always", "open"} and now - each.heard < NOTHING_MORE
                if each.screen != MAC or each.portable
            ]
            key = max(late)[1] if late else ""
        teller = kept.tellers.get(key)
        if teller is not None:
            last = (teller.touched or teller.heard) if teller.screen == MAC else teller.heard
            always = teller.screen != MAC and teller.may == "always" and now - last < SILENT
            told = None if always or now - last <= CURRENT else last
            fixes = [each for each in (teller.fix, _fix_in(known, key)) if each is not None]
        else:
            fixes = [each for each in [self._used_last(known, now)] if each is not None]
        fix = max(fixes, key=lambda each: each.at, default=None)
        fix = fix if fix is not None and now - fix.at < NOTHING_MORE else None
        if teller is None and fix is not None and now - fix.at > CURRENT:
            fix = None
        return _Look(kept, now, key, teller, fix, told)

    def _used_last(self, known: Known, now: datetime) -> Fix | None:
        """Where the device is that the person used last, when no app tells more; never a Mac nobody sits at."""
        used = [
            (each.used, each.fix)
            for key, each in known.devices.items()
            if each.used is not None and each.fix is not None and self._works(key, each)
            if each.screen not in {MAC, "desktop-app"} or now - each.used <= CURRENT / 2
        ]
        return max(used, key=lambda each: each[0])[1] if used else None

    def _works(self, key: str, device: Device) -> bool:
        switches = self._devices.switches()
        return switches.wants(key) and switches.works(key, at_first=device.screen in APPS and not device.guest)

    def _here(self, now: datetime) -> Fix:
        """Where the person is: by the device they write on, else by their iPhone.

        Raises:
            NotHereError: If neither tells it well enough.
        """
        known, asker = self._devices.known(now), who_asks()
        this = asker.device if asker is not None else ""
        tellers = self._file.read(now).tellers
        screens = {key: each.screen for key, each in known.devices.items()}
        screens |= {key: each.screen for key, each in tellers.items()}
        phones = [key for key, screen in screens.items() if screen == IPHONE and self._wants(key, known)]
        for key in (*([this] if this else []), *phones):
            if key == this and not self._devices.switches().wants(key):
                continue
            its: list[Fix | None] = [known.devices[key].fix] if key in known.devices else []
            its += [tellers[key].fix] if key in tellers else []
            newest = max((each for each in its if each is not None), key=lambda each: each.at, default=None)
            if newest is not None and now - newest.at <= CURRENT and newest.accuracy <= _EXACT:
                zone = newest.zone or (known.devices[key].zone if key in known.devices else tellers[key].zone)
                return newest.model_copy(update={"zone": zone})
        raise NotHereError(*self._why_not_here(known, this, now))

    def _why_not_here(self, known: Known, this: str, now: datetime) -> tuple[str, str]:
        """Why, and what to press: as a Heinzel hears it of its person, and as the person reads it."""
        device = known.devices.get(this)
        how, now_you = "Then they say it once more", "Then say it once more"
        use = "“Use where I am” in Settings > Places"
        if this and not self._devices.switches().wants(this):
            why = "“Know where I am” is off for this device"
            return f"{why}. They press {use}. {how}", f"{why}. Press {use}. {now_you}"
        if device is not None and device.word == "denied":
            why = "the system gives this device's place to nobody"
            allow = "allow it in the system's settings"
            return f"{why}. They {allow}. {how}", f"{why}. {allow.capitalize()}. {now_you}"
        if device is not None and device.word == "insecure":
            why = "this address is not secure, so the browser gives no place"
            return f"{why}. {how} in the Heinzel app", f"{why}. Say it in the Heinzel app"
        if device is not None and device.fix is not None and now - device.fix.at <= CURRENT:
            why = "this device measured it only roughly"
            return (
                f"{why}. They switch on Precise Location for it, or say it on their iPhone, in the Heinzel app",
                f"{why}. Switch on Precise Location for it, or say it on your iPhone, in the Heinzel app",
            )
        why = "no device has told it in the last half hour"
        return f"{why}. They press {use}. {how}", f"{why}. Press {use}. {now_you}"

    @staticmethod
    def _meant(kept: Everything, name: str) -> NamedPlace | None:
        """The place that has this name already, also in another word for the same."""
        return _Named([each.place for each in kept.places]).one(_clean(name))

    @staticmethod
    def _new_name(kept: Everything, name: str, *, but: str = "") -> str:
        name = _clean(name)
        if plain_name(name) in _TAKEN_WORDS:
            msg = f"“{name}” means something else in hz, so the place needs another name"
            raise HeinzelError(msg)
        if any(plain_name(each.place.name) == plain_name(name) for each in kept.places if each.place.id != but):
            msg = f"There is a place “{name}” already"
            raise HeinzelError(msg)
        return name


class _Named(NamedPlaces):
    """Some places, to be found by name."""

    def __init__(self, places: list[NamedPlace]) -> None:
        self._places = places

    @override
    def all(self) -> list[NamedPlace]:
        return self._places


class _Look:
    """How the person stands to their places at one moment, by one device."""

    def __init__(  # noqa: PLR0913, PLR0917 - all that one look knows
        self, kept: Everything, now: datetime, key: str, teller: Teller | None, fix: Fix | None, told: datetime | None
    ) -> None:
        """`teller`: the device whose word counts; `fix`: the newest rounded point; `told`: when, if long ago."""
        self._kept, self._now, self._fix = kept, now, fix
        self.key, self.teller, self.told = key, teller, told
        self.kind = _KIND.get(teller.screen, "") if teller is not None else ""

    def measured_distance(self, place: str) -> tuple[float, datetime] | None:
        """Distance from an observed position, independent of crossings and their bounds."""
        its = self._kept.one(place)
        if its is None or self._fix is None or self._fix.at > self._now:
            return None
        return kilometres(self._fix.point, (its.place.latitude, its.place.longitude)), self._fix.at

    def stands(self, place: str, km: float | None = None) -> Standing:
        """To a line around a place, or without `km` to the place itself, which has a band."""
        its = self._kept.one(place)
        if its is None:
            return Standing(why=NO_PLACE)
        limit = km if km is not None else its.place.km
        far = kilometres(self._fix.point, (its.place.latitude, its.place.longitude)) if self._fix is not None else None
        side = None
        if self.teller is not None:
            side = self.teller.near.get(place) if km is None else self.teller.sides.get(Circle.name(place, km))
        if side is None or side.inside is None:
            return self._without_a_line(its, limit, far)
        return Standing(inside=side.inside, km=self._between(place, far, limit), since=side.since, anew=side.learned)

    def _without_a_line(self, its: KeptPlace, limit: float, far: float | None) -> Standing:
        """What is known before a device has told on which side of the line it is."""
        if its.asked is not None and timedelta(0) <= self._now - its.asked <= CURRENT:
            return Standing(inside=True, km=0, anew=its.asked)  # the person has just said so
        if far is None:
            return Standing(why=_why_nobody(self._kept, self._now) or "your device has not told it yet")
        if far - limit > _ROUNDED_KM:
            return Standing(inside=False, km=far)
        if limit - far > _ROUNDED_KM:
            return Standing(inside=True, km=far)
        near = max(1, round(far))
        return Standing(why=f"hz knows only that it is about {near} km; the Heinzel app tells it exactly")

    def _between(self, place: str, far: float | None, limit: float) -> float | None:
        """The rounded distance, held to the lines the device is inside and outside of."""
        assert self.teller is not None  # noqa: S101 - it told a line
        least, most = 0.0, float("inf")
        for each in circles_of(self._kept, None):
            side = self.teller.sides.get(each.id)
            if each.place == place and side is not None and side.inside is not None:
                least, most = (least, min(most, each.km)) if side.inside else (max(least, each.km), most)
        if far is None:
            return most if most <= limit else least or None
        return min(max(far, least), most)


def _to_others() -> bool:
    """Whether the answer goes to an agent that is no Heinzel of this person."""
    caller = caller_or_none()
    return from_outside() or (caller is not None and caller.agent and caller.kind != "heinzel")


def _a_kind(each: Teller) -> str:
    """“an iPhone”."""
    return f"{'an' if each.screen in {IPHONE, IPAD} else 'a'} {_KIND.get(each.screen, 'device')}"


def _candidate(key: str, each: Teller) -> Candidate:
    return Candidate(key, each.screen, each.may, each.heard, each.touched, each.portable)


def _fix_in(known: Known, key: str) -> Fix | None:
    device = known.devices.get(key)
    return device.fix if device is not None else None


def _is_silent(kept: Everything, now: datetime) -> bool:
    """Whether an iPhone that should tell has been silent for long, and was not woken since: once is enough."""
    phones = [each for each in kept.tellers.values() if each.screen != MAC and each.may == "always"]
    last = max((each.heard for each in phones), default=None)
    if last is None or not kept.lines or not SILENT <= now - last < NOTHING_MORE:
        return False
    if kept.woken is not None and kept.woken > last:
        return False
    kept.woken = now
    return True


def _why_nobody(kept: Everything, now: datetime) -> str:
    """Why no device tells when the person comes and goes, and what to press."""
    if not kept.tellers:
        return (
            "No app tells yet when you come and go. Open the newest Heinzel app once on your iPhone, or on your Mac; "
            "a browser can't tell it"
        )
    its = max(kept.tellers.values(), key=lambda each: (each.screen == IPHONE, each.heard))
    kind = _KIND.get(its.screen, "device")
    if its.may == "not-asked":
        return f"Your {kind} was not asked yet: press “Use where I am” under Settings > Places in its Heinzel app"
    if its.may == "no":
        return f"Location is off for Heinzel on your {kind}: allow it in the settings of the system"
    if its.may == "not-precise":
        return f"Precise Location is off for Heinzel on your {kind}: switch it on in the settings of the system"
    if its.screen == MAC and not its.portable:
        return "Nobody sits at your Mac now, and no iPhone tells it"
    hours = int((now - its.heard).total_seconds() // 3600)
    ago = f"{hours} hours" if hours > 1 else "a while"
    return f"Your {kind} has told nothing for {ago}: open its Heinzel app once"


def _clean(name: str) -> str:
    """A name as it is kept.

    Raises:
        HeinzelError: If nothing is left of it, or it is too long.
    """
    name = " ".join(clean_text(name).replace("`", " ").split()).strip(" .,;:!?\"'“”„«»")
    if not name or len(name) > MOST_NAME:
        msg = f"A place needs a short name, up to {MOST_NAME} letters"
        raise HeinzelError(msg)
    return name


def _distance(km: float) -> float:
    if not LEAST_KM <= km <= MOST_KM:
        msg = f"Near is between {LEAST_KM:g} and {MOST_KM:g} km"
        raise HeinzelError(msg)
    return round(km, 2)


def _there(kept: Everything, place: str) -> KeptPlace:
    its = kept.one(place)
    if its is None:
        raise HeinzelError(NO_PLACE)
    return its


def _put(kept: Everything, new: KeptPlace, now: datetime) -> None:
    """Let a place be as `new` says, in its old position; what it was stays for Undo.

    Raises:
        HeinzelError: If there are too many.
    """
    was = kept.one(new.place.id)
    if was is None:
        if len(kept.places) >= MOST:
            msg = f"There are {MOST} places already; one has to be forgotten first"
            raise HeinzelError(msg)
        kept.places = [*kept.places, new]
        kept.revision += 1
        return
    kept.places = [new if each is was else each for each in kept.places]
    _leave(kept, was, now, moved=was.place.point != new.place.point)


def _leave(kept: Everything, was: KeptPlace, now: datetime, *, moved: bool = True) -> None:
    """A place is gone or another one: what the devices told of it is about the old one."""
    kept.before = [*kept.before, was.model_copy(update={"gone": now})]
    kept.revision += 1
    for each in kept.tellers.values():
        each.near.pop(was.place.id, None)
        if moved:
            _pop_all(each, (circle for circle in each.sides if Circle.place_of(circle) == was.place.id))
    if moved:
        kept.crossings = [each for each in kept.crossings if each.place != was.place.id]


def _pop_all(teller: Teller, circles: Iterable[str]) -> None:
    for circle in list(circles):
        del teller.sides[circle]


__all__ = ["LEAST_KM", "MOST_KM", "NO_PLACE", "SWITCH", "NamedPlaceService"]
