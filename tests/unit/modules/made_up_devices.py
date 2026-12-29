"""Made-up devices that speak the contract of the named places as the apps do; nothing here measures anything."""

import json
import lzma
import uuid
from datetime import UTC, datetime

from heinzel import Settings
from heinzel.modules.system.place._named_places import NamedPlaceService
from heinzel.modules.system.place._towns import Towns
from heinzel.spec._place import Asker, asking, device_key, kilometres

LISBON, PORTO, CASCAIS = (38.72, -9.14), (41.15, -8.61), (38.70, -9.42)
TOWNS = """# made up for tests
Lisbon\tLisbon\tPortugal\t38.72\t-9.14\t500000\t
Porto\tPorto\tPortugal\t41.15\t-8.61\t230000\t
Cascais\tLisbon\tPortugal\t38.70\t-9.42\t60000\t"""


def places_in(tmp_path, clock) -> NamedPlaceService:
    """The real service over folders of a test, with three towns."""
    (tmp_path / "towns").write_bytes(lzma.compress(TOWNS.encode()))
    made = NamedPlaceService(Settings(cache_dir=tmp_path / "cache", state_dir=tmp_path / "state"))
    made.towns, made.clock, made.switched_on = Towns(tmp_path / "towns"), clock, lambda: True
    return made


def _iso(at: datetime) -> str:
    return f"{at.astimezone(UTC):%Y-%m-%dT%H:%M:%SZ}"


class App:
    """The Heinzel app on one device: it knows its circles, looks where it is, and tells what it crossed."""

    def __init__(  # noqa: PLR0913 - one device
        self,
        places: NamedPlaceService,
        name: str = "phone",
        screen: str = "iphone-app",
        *,
        at=LISBON,
        may: str = "always",
        portable: bool = False,
    ) -> None:
        self.places, self.screen, self.at, self.may, self.portable = places, screen, at, may, portable
        self.credential, self.own = f"device:{name}", name.ljust(16, "0")
        self.touched = places.clock() if screen == "mac-app" else None
        self.centres, self.sides, self.waits = dict[str, tuple[str, tuple]](), dict[str, bool](), list[dict]()
        self.answer = {"revision": 0, "places": [], "circles": [], "watch": True}

    @property
    def key(self) -> str:
        return device_key(self.credential, self.own)

    def asks(self):
        """While its person writes on it."""
        return asking(Asker(self.key, screen=self.screen, zone="Europe/Lisbon"))

    def body(self, **more) -> dict:
        now = self.places.clock()
        said = {
            "v": 1,
            "own": self.own,
            "screen": self.screen,
            "zone": "Europe/Lisbon",
            "may": self.may,
            "know": self.answer["revision"],
            "fix": {"latitude": self.at[0], "longitude": self.at[1], "accuracy": 20, "at": _iso(now)},
            "circles": [
                {
                    "id": each["id"],
                    "point": self.centres[each["place"]][0],
                    "inside": self.sides.get(each["id"]),
                    "at": _iso(now),
                }
                for each in self.answer["circles"]
            ],
            "crossings": self.waits[:20],
        }
        if self.screen == "mac-app":
            said |= {"portable": self.portable, "touched": _iso(self.touched)}
        return said | more

    def says(self, **more) -> dict | None:
        """One request; what was taken goes, and the list it gets counts from now on."""
        answer = self.places.told(self.credential, json.dumps(self.body(**more)).encode())
        if answer is None:
            return None
        self.waits = [each for each in self.waits if each["id"] not in answer["taken"]]
        self.answer = answer
        for each in answer["places"]:
            if self.centres.get(each["id"], ("",))[0] != each["point"]:
                rough = (each["latitude"], each["longitude"])
                exact = self.at if "asked" in each and kilometres(self.at, rough) < 3 else rough
                self.centres[each["id"]] = (each["point"], exact)
        self.sides = {each["id"]: self._inside(each) for each in answer["circles"]}
        return answer

    def syncs(self) -> dict | None:
        """It hears its list, and tells how it stands to it."""
        self.says()
        return self.says()

    def _inside(self, circle: dict) -> bool:
        return kilometres(self.at, self.centres[circle["place"]][1]) * 1000 <= circle["radius"]

    def goes(self, to, *, late: bool = False, tells: bool = True) -> None:
        """It moves, and the system wakes it at each line it crosses."""
        self.at = to
        for each in self.answer["circles"]:
            if (inside := self._inside(each)) is not self.sides.get(each["id"]):
                self.sides[each["id"]] = inside
                self.waits.append(
                    {
                        "id": str(uuid.uuid4()),
                        "circle": each["id"],
                        "point": self.centres[each["place"]][0],
                        "inside": inside,
                        "at": _iso(self.places.clock()),
                        "late": late,
                    }
                )
        if tells:
            self.says()


__all__ = ["CASCAIS", "LISBON", "PORTO", "App", "places_in"]
