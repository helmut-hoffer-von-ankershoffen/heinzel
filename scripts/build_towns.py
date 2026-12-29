#!/usr/bin/env python3
"""Make hz's list of towns from GeoNames files that lie in a folder: `scripts/build_towns.py FOLDER`.

FOLDER holds `cities5000.txt` (or `cities15000.txt`), `admin1CodesASCII.txt` and `countryInfo.txt`, as
download.geonames.org/export/dump has them (CC BY 4.0). It fetches nothing itself. A list over 1.5 MB is refused: take
`cities15000.txt` then.
"""

# /// script
# requires-python = ">=3.15"
# dependencies = []
# ///

import lzma
import sys
import unicodedata
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
LIST = ROOT / "src/heinzel/modules/system/place/towns.tsv.xz"
MOST = 1_500_000
NOTE = "# Towns from GeoNames (geonames.org), CC BY 4.0, shortened"
QUARTER = "PPLX"
GONE = frozenset({"PPLH", "PPLQ", "PPLW", "PPLCH"})
NEAR = 0.3
"""Degrees within which the largest town is a quarter's city."""
KNOWN = 50_000
"""People from which a town's names in other languages come along, such as München and Lissabon."""
SHORT = 3
"""Letters a name in another language has at least."""
SIGNS = frozenset(" -'\N{RIGHT SINGLE QUOTATION MARK}.")
"""What may stand in such a name beside letters."""


def plain(name: str) -> str:
    """A name without accents and capitals: the same as `plain` in the module that reads the list."""
    return "".join(sign for sign in unicodedata.normalize("NFKD", name.casefold()) if not unicodedata.combining(sign))


def other_names(row: list[str]) -> str:
    """What else a larger town is called, in Latin letters and folded with `plain`.

    No codes such as LHR, and nothing in small letters alone: so GeoNames spells what stands in another script.
    """
    if int(row[14] or 0) < KNOWN or row[7] == QUARTER:
        return ""
    names = set()
    for each in row[3].split(","):
        name = each.strip()
        letters = all("LATIN" in unicodedata.name(sign, "") or sign in SIGNS for sign in name)
        if len(name) >= SHORT and name not in {name.upper(), name.lower()} and letters:
            names.add(plain(name))
    names.discard(plain(row[1]))
    return "|".join(sorted(names))


def packed(cities: str, regions: str, countries: str) -> bytes:
    """The list, from the text of the three files."""
    region = {r[0]: r[1] for r in (line.split("\t") for line in regions.splitlines()) if len(r) > 1}
    country = {
        r[0]: r[4] for r in (line.split("\t") for line in countries.splitlines() if not line.startswith("#")) if r[4:]
    }
    rows = [line.split("\t") for line in cities.splitlines()]
    rows = [row for row in rows if len(row) > 14 and row[7] not in GONE]  # noqa: PLR2004 - the column of the people
    whole: dict[tuple[str, int], list[list[str]]] = {}
    for row in rows:
        if row[7] != QUARTER:
            whole.setdefault((row[8], round(float(row[4]))), []).append(row)
    lines = [NOTE]
    for row in rows:
        city, lat, lon, people = "", float(row[4]), float(row[5]), int(row[14] or 0)
        if row[7] == QUARTER:
            around = [
                each
                for at in range(round(lat) - 1, round(lat) + 2)
                for each in whole.get((row[8], at), ())
                if abs(float(each[4]) - lat) < NEAR and abs(float(each[5]) - lon) < NEAR and int(each[14] or 0) > people
            ]
            city = max(around, key=lambda each: int(each[14] or 0))[1] if around else ""
        said = row[1], region.get(f"{row[8]}.{row[10]}", ""), country.get(row[8], ""), f"{lat:.2f}", f"{lon:.2f}"
        lines.append("\t".join([*said, str(people), city, other_names(row)]))
    return lzma.compress("\n".join([lines[0], *sorted(lines[1:])]).encode(), preset=9 | lzma.PRESET_EXTREME)


def main(folder: Path) -> int:
    """Write the list; a word on its size, or on what is missing."""
    cities = next((each for name in ("cities5000.txt", "cities15000.txt") if (each := folder / name).exists()), None)
    others = [folder / "admin1CodesASCII.txt", folder / "countryInfo.txt"]
    if cities is None or not all(each.exists() for each in others):
        print("Missing: cities5000.txt or cities15000.txt, admin1CodesASCII.txt, countryInfo.txt", file=sys.stderr)
        return 2
    made = packed(cities.read_text("utf-8"), *(each.read_text("utf-8") for each in others))
    if len(made) > MOST:
        print(f"{len(made)} bytes are too many; use cities15000.txt", file=sys.stderr)
        return 1
    LIST.write_bytes(made)
    print(f"{LIST.relative_to(ROOT)}: {len(made)} bytes")
    return 0


if __name__ == "__main__":
    sys.exit(main(Path(sys.argv[1])) if len(sys.argv) == 2 else 2)  # noqa: PLR2004 - itself and the folder
