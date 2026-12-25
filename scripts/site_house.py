# /// script
# requires-python = ">=3.15"
# dependencies = []
# ///
"""The hz house: a cross-section drawing of how hz works, made of lines at build time (no provider imports).

One drawing for wide screens, one tall drawing for phones, and one list of rooms that carries every word. The list
works alone without JavaScript; `docs/assets/website/house.js` lets a visitor pick a room and answer at the gate.
Commands, counts and the "not built" line are checked by `tests/unit/site_catalog_test.py`.
"""

import html
import posixpath
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
ART = ROOT / "docs" / "assets" / "website"
Object = dict[str, Any]
Point = tuple[float, float]


@dataclass(frozen=True)
class Room:
    """One room: what it is called, what it does in two sentences, and one command to copy or one page to read."""

    key: str
    title: str
    text: str
    more: str
    command: str = ""
    link: str = ""
    action: str = ""


ROOMS: tuple[Room, ...] = (
    Room(
        "day",
        "Your day comes in",
        "Mail, calendar, chat, code and tickets. hz reads them with your logins, when a Heinzel needs them.",
        "A connector is a plugin that serves a capability, such as mail or a tracker. The credentials hz keeps for you "
        "are in your system's keychain.",
        command="hz system connector list",
    ),
    Room(
        "shelf",
        "The shelf",
        "{plugins} public plugins, each with its own releases. Take what you need and leave the rest.",
        "The drawers carry the names you type after hz system plugin add. The acme drawer holds {samples} samples of a "
        "made-up company, to show how yours could look.",
        link="CATALOG/",
        action="Open the drawers",
    ),
    Room(
        "kernel",
        "The kernel",
        "A surprisingly small engine room: {kernel} lines, {share} % of hz. It finds the modules and hands out what "
        "they offer, the lets.",
        "It knows no door and no plugin by name. A let is a typed declaration: an operation, a service, a setting, a "
        "job.",
        command="hz system modules",
    ),
    Room(
        "doors",
        "Five doors, one house",
        "Terminal, web and Mac app, iPhone, coding agents (MCP) and REST. Write an operation once, it opens every "
        "door.",
        "A typed Python function becomes a command, a tool and an endpoint. What it may do is declared once too, so an "
        "operation can keep a door shut.",
        command="hz ui open",
    ),
    Room(
        "night",
        "The night shift",
        "One Heinzel, one promise: a contract says what should be true, and when. The daemon watches the clock and "
        "starts each draft when it is due.",
        "The Friday report, the meeting brief and the tracker update are examples; you write your own. A contract is "
        "one Markdown file, and there are no workflow files. Install the daemon once: hz system daemon install.",
        command="hz heinzel new weekly-digest",
    ),
    Room(
        "workshop",
        "The workshop",
        "Here a Heinzel reads what its contract names and writes a draft that stays in the house, with the AI you "
        "chose. In a chat it can also propose an action, and that goes to the gate.",
        "A draft is a file and a record of how it was made. With Claude Code the tools for a draft can only read, and "
        "each run has a cost cap: 1 US dollar unless you change it.",
        command="hz heinzel drafts",
    ),
    Room(
        "gate",
        "The gate: you",
        "A Heinzel proposes, you answer. Nothing is sent, posted or deleted in your name without your yes, and what "
        "goes out is exactly what you saw.",
        "Yes runs it once. No means it never runs. Not yet leaves it on the belt. Like so is a reply in the chat, and "
        "the Heinzel proposes again. In the built-in browser it opens and fills in pages by itself; the step that "
        "sends, buys or deletes waits for you. The command lists what ran and what waited.",
        command="hz system write list",
    ),
    Room(
        "cellar",
        "The cellar",
        "Drafts, records and receipts are files on your machine. Drafts leave after {days} days, receipts stay.",
        "The receipt of a draft holds hashes, not your text. The command shows what would be cleared today and deletes "
        "nothing.",
        command="hz heinzel prune --dry-run",
    ),
)
"""The rooms in the order of the way through the house; braces are filled at build time by `facts`."""

NOT_BUILT = (
    "Not in the drawing, because it is not built yet: Heinzels that work with each other, a draft that is published "
    "by itself, and writing into shared documents beyond release drafts."
)

PARCELS: tuple[tuple[str, str, str, str], ...] = (
    ("chat", "Post to #team", "The Friday report is ready.", "Friday report: ready, one open risk."),
    ("calendar", "Decline the 14:00", "Sorry, the review runs late.", "Can we do Thursday at ten instead?"),
    ("ticket", "New ticket", "The refund fails on retry.", "Refund fails twice, then charges again."),
)
"""What waits at the gate, one after the other: three writes that hz and its connectors really make after a yes, first
as proposed and then as proposed again after a "like so"."""

ANSWERS: tuple[tuple[str, str, str], ...] = (
    ("yes", "Yes", "Yes. It goes out once, exactly as you saw it, and the record drops into the cellar."),
    ("no", "No", "No. Into the basket: it never runs."),
    ("later", "Not yet", "Not yet. Back on the belt: it waits until you say more."),
    ("back", "Like so …", "Like so. Back to the workshop with your note, and then it asks you again."),
)

SAMPLES = "heinzel-acme"
DRAWERS = 20


def drawers(plugins: list[Object]) -> list[tuple[str, bool]]:
    """(name, is a connector) of every drawer: connectors first, and all samples of the made-up company in one.

    Raises:
        ValueError: If the shelf would hide a plugin or runs out of room.
    """
    real = [plugin for plugin in plugins if not plugin["name"].startswith(SAMPLES)]
    real.sort(key=lambda plugin: (plugin.get("category") != "connectors", plugin["name"]))
    found = [(plugin["name"].removeprefix("heinzel-"), plugin.get("category") == "connectors") for plugin in real]
    if samples := len(plugins) - len(real):
        found.append((f"acme ×{samples}", False))  # noqa: RUF001 - lettering in a drawing, meant as "times"
    if not found or len(found) > DRAWERS:
        msg = f"The shelf has {DRAWERS} drawers and the catalog wants {len(found)}: draw a bigger shelf"
        raise ValueError(msg)
    return found


def lines_of(folder: Path) -> int:
    """The number of lines in a folder's Python files."""
    return sum(len(path.read_text().splitlines()) for path in folder.rglob("*.py"))


def facts(data: Object, root: Path = ROOT) -> dict[str, str]:
    """The numbers the house shows, counted when the site is built, so the drawing can't grow old.

    Raises:
        ValueError: If the kernel can't be counted or the retention of drafts can't be read.
    """
    kernel = lines_of(root / "src" / "heinzel" / "kernel")
    total = lines_of(root / "src" / "heinzel")
    row = re.search(r"`HZ_HEINZEL__RETENTION_DAYS` \| `(\d+)`", (root / "docs" / "CONFIGURATION.md").read_text())
    if row is None or not total:
        msg = "The house can't count the kernel or find how long drafts are kept"
        raise ValueError(msg)
    return {
        "kernel": f"{kernel:,}",
        "share": f"{100 * kernel / total:.0f}",
        "plugins": str(len(data["plugins"])),
        "samples": str(sum(plugin["name"].startswith(SAMPLES) for plugin in data["plugins"])),
        "days": row[1],
    }


# ---------------------------------------------------------------------------------------------------------------------
# Pen and paper


def num(value: float) -> str:
    """A coordinate with at most one decimal."""
    return f"{value:.1f}".rstrip("0").rstrip(".")


def rect(  # noqa: PLR0913, PLR0917 - a pen stroke: place, size and kind
    x: float, y: float, w: float, h: float, cls: str = "l", r: float = 0
) -> str:
    """A rectangle."""
    corner = f' rx="{num(r)}"' if r else ""
    return f'<rect class="{cls}" x="{num(x)}" y="{num(y)}" width="{num(w)}" height="{num(h)}"{corner}/>'


def path(d: str, cls: str = "l", extra: str = "") -> str:
    """A path."""
    return f'<path class="{cls}" d="{d}"{extra}/>'


def dot(x: float, y: float, r: float, cls: str = "l") -> str:
    """A circle."""
    return f'<circle class="{cls}" cx="{num(x)}" cy="{num(y)}" r="{num(r)}"/>'


def say(x: float, y: float, words: str, cls: str = "t", anchor: str = "") -> str:
    """A line of lettering."""
    place = f' text-anchor="{anchor}"' if anchor else ""
    return f'<text class="{cls}" x="{num(x)}" y="{num(y)}"{place}>{html.escape(words)}</text>'


def at(x: float, y: float, *parts: str, cls: str = "", scale: float = 1, extra: str = "") -> str:
    """A group moved to a place."""
    name = f' class="{cls}"' if cls else ""
    size = f" scale({scale:g})" if scale != 1 else ""
    return f'<g{name} transform="translate({num(x)} {num(y)}){size}"{extra}>{"".join(parts)}</g>'


def route(points: list[Point], radius: float = 8) -> str:
    """A path through right-angled points with rounded corners."""
    d = f"M{num(points[0][0])} {num(points[0][1])}"
    for before, here, after in zip(points, points[1:], points[2:], strict=False):
        steps = []
        for other in (before, after):
            dx, dy = other[0] - here[0], other[1] - here[1]
            length = (dx * dx + dy * dy) ** 0.5 or 1
            cut = min(radius, length / 2)
            steps.append((here[0] + dx / length * cut, here[1] + dy / length * cut))
        (ax, ay), (bx, by) = steps
        d += f"L{num(ax)} {num(ay)}Q{num(here[0])} {num(here[1])} {num(bx)} {num(by)}"
    return d + f"L{num(points[-1][0])} {num(points[-1][1])}"


def pipe(points: list[Point], *, cls: str = "", flanges: bool = True) -> str:
    """A pipe with things flowing through it, first point to last."""
    d = route(points)
    ends = ""
    if flanges:
        for end, inner in ((points[0], points[1]), (points[-1], points[-2])):
            dx, dy = inner[0] - end[0], inner[1] - end[1]
            length = (dx * dx + dy * dy) ** 0.5 or 1
            x, y = end[0] + dx / length * 3, end[1] + dy / length * 3
            ends += rect(x - 9, y - 3, 18, 6, "fl", 1.5) if dy else rect(x - 3, y - 9, 6, 18, "fl", 1.5)
    return f'<g class="pipe {cls}">{path(d, "po")}{path(d, "pi")}{path(d, "flow")}{ends}</g>'


def heinzel(name: str, x: float, y: float, height: float, cls: str = "") -> str:
    """One of the three guides, standing with the feet at (x, y)."""
    width = height * 512 / 860
    return (
        f'<use class="who {cls}" href="#hz-who-{name}" x="{num(x - width / 2)}" y="{num(y - height)}" '
        f'width="{num(width)}" height="{num(height)}"/>'
    )


def head(name: str, x: float, y: float, size: float) -> str:
    """A guide's head and hat, looking out of a small round window centred at (x, y)."""
    return (
        f'<svg x="{num(x - size)}" y="{num(y - size)}" width="{num(2 * size)}" height="{num(2 * size)}" '
        f'viewBox="16 96 480 480"><circle class="lit" cx="256" cy="336" r="232"/>'
        f'<g clip-path="url(#hz-round)"><use href="#hz-who-{name}" width="512" height="860"/></g>'
        f'<circle class="ring" cx="256" cy="336" r="232"/></svg>'
    )


def guide_symbol(name: str, file: str) -> str:
    """A guide's drawing from the site's own artwork, without the mood bubble beside the hat."""
    source = (ART / file).read_text()
    inner = re.sub(r"<!--.*?-->", "", source[source.index(">") + 1 : source.rindex("</svg>")], flags=re.DOTALL)
    bubble = inner.rfind('<g transform="translate(')
    if bubble > 0:
        inner = inner[:bubble]
    inner = re.sub(r">\s+<", "><", inner).strip()
    return f'<symbol id="hz-who-{name}" viewBox="0 0 512 860">{inner}</symbol>'


# ---------------------------------------------------------------------------------------------------------------------
# Small things


def letter() -> str:
    """An envelope, 30 by 20, centred."""
    return rect(-15, -10, 30, 20, "card", 2) + path("M-15 -8L0 4L15 -8", "a")


def leaf() -> str:
    """A calendar page, 24 by 24, centred."""
    return rect(-12, -11, 24, 23, "card", 2) + path("M-12 -4H12M-6 -14V-8M6 -14V-8", "a") + rect(-1, 2, 7, 6, "af", 1)


def bubble() -> str:
    """A chat bubble, 30 by 22, centred."""
    return path("M-12 -11H12Q15 -11 15 -8V4Q15 7 12 7H-2L-8 13V7H-12Q-15 7 -15 4V-8Q-15 -11 -12 -11Z", "card") + path(
        "M-8 -4H8M-8 1H3", "a"
    )


def code() -> str:
    """Angle brackets."""
    return path("M-6 -8L-14 0L-6 8M6 -8L14 0L6 8M3 -11L-3 11", "a2")


def ticket() -> str:
    """A ticket with a notch at each side."""
    return path("M-15 -9H15V-3A3 3 0 0 0 15 3V9H-15V3A3 3 0 0 0 -15 -3Z", "card") + path("M5 -9V9", "a dash")


THINGS = {"mail": letter, "calendar": leaf, "chat": bubble, "code": code, "ticket": ticket}


def gear(x: float, y: float, r: float, teeth: int, cls: str) -> str:
    """A wheel with teeth, as thick dashes around a ring."""
    round_ = 2 * 3.14159 * (r + 2.5)
    pitch = round_ / teeth
    return at(
        x,
        y,
        f'<g class="{cls}"><circle class="teeth" r="{num(r + 2.5)}" '
        f'stroke-dasharray="{pitch / 2:.2f} {pitch / 2:.2f}"/>'
        f'<circle class="rim" r="{num(r)}"/>'
        f'<path class="l" d="M0 {num(-r + 3)}V{num(r - 3)}M{num(-r + 3)} 0H{num(r - 3)}"/>'
        f'<circle class="lf" r="3.5"/></g>',
    )


def cathedral(x: float, ground: float, height: float, *, near: bool = True) -> str:
    """The two spires that every Cologne house has somewhere behind it."""
    out = []
    spire = height * 0.42
    tower = height - spire
    for left in (x, x + height * 0.105):
        w = height * 0.085
        top = ground - height
        mid = left + w / 2
        out.append(
            path(
                f"M{num(left)} {num(ground)}V{num(ground - tower)}L{num(left + w * 0.16)} {num(ground - tower - 8)}"
                f"L{num(mid)} {num(top)}L{num(left + w * 0.84)} {num(ground - tower - 8)}"
                f"L{num(left + w)} {num(ground - tower)}V{num(ground)}Z",
                "far",
            )
        )
        if not near:
            continue
        bars = "".join(
            f"M{num(left + 3)} {num(ground - tower * part)}H{num(left + w - 3)}" for part in (0.24, 0.5, 0.74, 0.98)
        )
        slits = "".join(
            f"M{num(left + w * f)} {num(ground - tower * a)}V{num(ground - tower * b)}"
            for f in (0.33, 0.67)
            for a, b in ((0.04, 0.2), (0.28, 0.46), (0.54, 0.7), (0.78, 0.94))
        )
        ribs = f"M{num(mid)} {num(top)}V{num(ground - tower - 6)}M{num(mid - 5)} {num(top - 0 + 14)}H{num(mid + 5)}"
        out.append(path(bars + slits + ribs, "far2"))
    nave = x + height * 0.19
    roof = ground - tower * 0.62
    out.append(
        path(
            f"M{num(nave)} {num(ground)}V{num(roof)}H{num(nave + height * 0.4)}L{num(nave + height * 0.43)} "
            f"{num(roof + 40)}V{num(ground)}Z",
            "far",
        )
    )
    out.append(
        path(
            "".join(
                f"M{num(nave + 14 + i * 20)} {num(ground)}V{num(roof + 46)}q6 -14 12 0V{num(ground)}" for i in range(9)
            ),
            "far2",
        )
    )
    return "".join(out)


def neighbours(ground: float) -> str:
    """The rest of the street, with somebody still up here and there."""
    houses = path(
        f"M-760 {num(ground)}V500H-660V470L-610 424L-560 470V520H-470V452H-446V430H-398V452H-374V540H-262V492L-214 446"
        f"L-166 492V560H-70V520H-46V498H-2V520H20V{num(ground)}Z",
        "far",
    )
    windows = "".join(
        rect(x, y, 11, 17, "up" if index % 4 == 1 else "far3")
        for index, (x, y) in enumerate(
            (left + column * 24, top + row * 34)
            for left, top, columns, rows in ((-640, 500, 3, 4), (-452, 480, 3, 5), (-240, 510, 3, 4), (-52, 550, 3, 3))
            for row in range(rows)
            for column in range(columns)
        )
    )
    return houses + windows


def cat(x: float, y: float) -> str:
    """The cat on the eaves; every Cologne roof has one."""
    return at(
        x,
        y,
        path("M-9 0Q-13 -14 -5 -20L-7 -29L-2 -25H4L9 -29L8 -19Q12 -10 9 0Z", "lf"),
        path("M9 -2Q22 -2 20 -14Q19 -20 24 -21", "l tail"),
        dot(-1, -21, 1.1, "af"),
        dot(4.5, -21, 1.1, "af"),
    )


def stars(x0: float, x1: float, y1: float, *lettering: tuple[float, float, float, float]) -> str:
    """A fixed handful of stars, out only at night and never on lettering (left, top, right, bottom)."""
    spots = []
    seed = 7
    for index in range(46):
        seed = (seed * 1103515245 + 12345) % 2**31
        x = x0 + (x1 - x0) * (seed / 2**31)
        seed = (seed * 1103515245 + 12345) % 2**31
        y = y1 * (seed / 2**31) ** 1.4
        if any(left < x < right and top < y < bottom for left, top, right, bottom in lettering):
            continue
        spots.append(
            path(f"M{num(x - 3)} {num(y)}h6M{num(x)} {num(y - 3)}v6", f"star s{index % 3}")
            if index % 5 == 0
            else dot(x, y, 0.9 + (index % 3) * 0.3, f"starf s{index % 3}")
        )
    return f'<g class="night">{"".join(spots)}</g>'


def heaven(x: float, y: float) -> str:
    """The moon by night, the sun by day, at the same place."""
    rays = "".join(f'<path class="sunl" d="M0 -30V-38" transform="rotate({angle})"/>' for angle in range(0, 360, 30))
    return at(x, y, path("M8 -24A25 25 0 1 0 24 8A20 20 0 0 1 8 -24Z", "moon"), cls="night") + at(
        x, y, dot(0, 0, 21, "sun"), rays, cls="day"
    )


# ---------------------------------------------------------------------------------------------------------------------
# The rooms, each drawn from its own top left corner


def frame(w: float, h: float) -> str:
    """Walls, floor and lamplight."""
    return rect(0, 0, w, h, "room") + rect(0, 0, w, h, "glow")


def hit(key: str, w: float, h: float, shape: str = "") -> str:
    """The room as a link to its words; house.js answers it in place."""
    title = next(room.title for room in ROOMS if room.key == key)
    area = f'<path class="hit" d="{shape}"/>' if shape else rect(0, 0, w, h, "hit")
    return f'<a href="#hz-room-{key}" data-room="{key}" aria-label="{html.escape(title)}">{area}</a>'


def shelf(  # noqa: PLR0913, PLR0917 - a pen stroke: place, size and kind
    plugins: list[Object], x: float, y: float, w: float, h: float, columns: int
) -> str:
    """A cabinet with one drawer for every public plugin, connectors with a coloured knob."""
    found = drawers(plugins)
    rows = -(-len(found) // columns)
    width, height = w / columns, h / rows
    out = [rect(x, y, w, h, "lp")]
    for index, (name, connector) in enumerate(found):
        px, py = x + index % columns * width, y + index // columns * height
        out.append(rect(px, py, width, height, "drawer"))
        out.append(say(px + 9, py + height / 2 + 4, name, "m"))
        out.append(dot(px + width - 10, py + height / 2, 2.6, "af" if connector else "lf"))
    out.append(rect(x, y, w, h, "l"))
    return "".join(out)


def door(  # noqa: PLR0913, PLR0917 - a pen stroke: place, size and kind
    x: float, y: float, w: float, h: float, mark: str, words: str
) -> str:
    """One door with a mark in its window."""
    r = w / 2
    return at(
        x,
        y,
        path(f"M0 {num(h)}V{num(r)}A{num(r)} {num(r)} 0 0 1 {num(w)} {num(r)}V{num(h)}Z", "door"),
        path(f"M5 {num(h)}V{num(r)}A{num(r - 5)} {num(r - 5)} 0 0 1 {num(w - 5)} {num(r)}V{num(h)}", "thin"),
        at(w / 2, r + 5, mark),
        dot(w - 10, h * 0.7, 2.2, "af"),
        path(f"M-3 {num(h)}H{num(w + 3)}", "l"),
        say(w / 2, h + 16, words, "s", "middle"),
    )


def doors(w: float, h: float) -> str:
    """Five doors on one wire: what the kernel offers is there at every one."""
    marks = (
        (path("M-10 -6L-3 0L-10 6M1 7H10", "a2"), "Terminal"),
        (rect(-12, -9, 24, 18, "a", 2) + path("M-12 -4H12M-9 -6.5H-8M-6 -6.5H-5", "a"), "Web, Mac"),
        (rect(-7, -12, 14, 24, "a", 3) + path("M-2 8.5H2", "a"), "iPhone"),
        (path("M-4 -11V-5M4 -11V-5M-8 -5H8V0A8 8 0 0 1 -8 0ZM0 8V13", "a"), "Agents"),
        (
            path(
                "M-6 -9Q-10 -9 -10 -5V-3Q-10 0 -13 0Q-10 0 -10 3V5Q-10 9 -6 9"
                "M6 -9Q10 -9 10 -5V-3Q10 0 13 0Q10 0 10 3V5Q10 9 6 9",
                "a",
            ),
            "REST",
        ),
    )
    gap = 9
    width = (w - 24 - 4 * gap) / 5
    top = 66
    height = h - top - 26
    out = [frame(w, h), say(12, 24, "FIVE DOORS", "h"), say(118, 24, "one house", "t")]
    out.append(path(f"M{num(w)} 46H{num(12 + width / 2)}", "wire"))
    for index, (mark, words) in enumerate(marks):
        x = 12 + index * (width + gap)
        out.append(path(f"M{num(x + width / 2)} 46V{num(top)}", "wire") + dot(x + width / 2, 46, 2.6, "lf"))
        out.append(door(x, top, width, height, mark, words))
    return "".join(out)


def kernel(w: float, h: float, lines: str, *, tall: bool = False) -> str:
    """The engine: one small boiler under the pipe, one flywheel. The tall house has room for a sentence beside it."""
    floor = h - 12
    engine = (
        path(f"M100 {num(floor - 62)}H122V{num(floor - 50)}H100Z", "lp"),
        rect(66, floor - 50, 62, 36, "lp", 10),
        path(f"M76 {num(floor - 14)}V{num(floor)}M118 {num(floor - 14)}V{num(floor)}"),
        path(f"M82 {num(floor - 25)}q5 -12 10 0q5 -12 10 0q5 -12 10 0", "a fire"),
        gear(34, floor - 27, 20, 16, "spin"),
        path(f"M34 {num(floor - 28)}H64", "rod"),
    )
    beside = (
        say(12, 42, f"{lines} lines. That is all.", "t"),
        say(12, 68, "It finds the modules, hands", "t"),
        say(12, 85, "out what they offer, and", "t"),
        say(12, 102, "knows nobody by name.", "t"),
        *(
            rect(12 + i % 2 * 94, 113 + i // 2 * 23, 88, 18, "bunk", 4)
            + say(19 + i % 2 * 94, 126 + i // 2 * 23, word, "m")
            for i, word in enumerate(("operation", "service", "settings", "job"))
        ),
        at(w - 136, 0, *engine),
    )
    alone = (say(12, 42, f"{lines} lines.", "t"), say(12, 58, "That is all.", "t"), *engine)
    return "".join(
        (
            frame(w, h),
            say(12, 24, "KERNEL", "h"),
            *(beside if tall else alone),
            path(f"M6 {num(floor)}H{num(w - 6)}", "l"),
        )
    )


def clock(x: float, y: float, r: float) -> str:
    """A station clock whose hands keep going."""
    ticks = "".join(
        f'<path class="l" d="M0 {num(-r + 3)}V{num(-r + (9 if angle % 90 == 0 else 6))}" transform="rotate({angle})"/>'
        for angle in range(0, 360, 30)
    )
    return at(
        x,
        y,
        dot(0, 0, r, "face"),
        ticks,
        f'<path class="hand slowhand" d="M0 4V{num(-r * 0.5)}"/>'
        f'<path class="hand fasthand" d="M0 6V{num(-r * 0.74)}"/>',
        dot(0, 0, 3, "af"),
    )


def night(w: float, h: float) -> str:
    """A clock, and three bunks: one Heinzel, one promise each."""
    out = [frame(w, h), say(12, 24, "NIGHT SHIFT", "h"), say(12, 41, "One Heinzel, one promise.", "t")]
    promises = (
        ("pip", "Friday report", "Fri 14:00"),
        ("ada", "Meeting brief", "daily 7:30"),
        ("otto", "Tracker update", "Mon 9:00"),
    )
    left = 96
    row = (h - 54) / 3
    out.append(clock(48, 54 + (h - 56) / 2 - 2, 34))
    for index, (who, promise, when) in enumerate(promises):
        y = 52 + index * row
        out.append(rect(left, y, w - left - 10, row - 6, "bunk", 4))
        out.append(head(who, left + 20, y + (row - 6) / 2, min(15, row / 2 - 5)))
        out.append(say(left + 42, y + (row - 6) / 2 - 3, promise, "s b"))
        out.append(say(left + 42, y + (row - 6) / 2 + 11, when, "m"))
    out.append(path(f"M82 {num(54 + (h - 56) / 2 - 2)}H{num(left)}", "wire"))
    return "".join(out)


BELT = 166
"""How far under its ceiling the desk, the belt and the counter at the gate stand."""


def workshop(w: float, h: float, *, tall: bool) -> str:
    """Ada at the desk, a sheet that fills line by line, and the way out for what needs an answer."""
    floor = h - 10
    x, y, sheet_w = 98, 72, 92
    writing = "".join(
        path(f"M{x + 11} {y + 34 + i * 12}h{num((sheet_w - 22) * part)}", f"write w{i}")
        for i, part in enumerate((1, 0.86, 0.94, 0.6, 0.8))
    )
    out = [
        frame(w, h),
        say(12, 24, "WORKSHOP", "h"),
        say(12, 42, "Drafts stay here,", "t"),
        say(12, 58, "proposals go to you.", "t"),
        heinzel("ada", 44, floor, 134),
        rect(x, y, sheet_w, BELT - y - 6, "paper", 2),
        path(f"M{x + 11} {y + 18}h{num(sheet_w * 0.5)}", "a3"),
        f'<g class="writing">{writing}</g>',
        path(f"M{x + 20} {BELT - 6}L{x + 12} {BELT}M{x + sheet_w - 20} {BELT - 6}L{x + sheet_w - 12} {BELT}"),
        rect(84, BELT, 122, 8, "lp", 1),
        path(
            f"M92 {BELT + 8}V{num(floor)}M198 {BELT + 8}V{num(floor)}"
            f"M136 {BELT + 8}V{BELT + 28}H198M136 {BELT + 18}H198"
        ),
        # a glass of Koelsch, within reach
        path(f"M87 {BELT}l-1 -26h10l-1 26Z", "lp") + path(f"M87.5 {BELT - 1}l-.8 -18h8.6l-.8 18Z", "warm"),
        # the bell the clock rings
        path("M206 14V24M196 38Q198 24 206 24Q214 24 216 38Z", "lp") + dot(206, 41, 2.6, "af"),
        path(f"M6 {num(floor)}H{num(w - 6)}", "l"),
    ]
    if tall:
        out.append(dot(272, 70, 9, "lp") + dot(272, 70, 2, "lf") + path("M272 0V61", "l"))
        out.append(path("M263 70H212M281 70H332", "l"))
    else:
        out.append(path("M250 0V62") + path("M250 76L214 166H286Z", "cone"))
        out.append(path("M233 76Q237 62 250 62Q263 62 267 76Z", "lp") + dot(250, 78, 4, "warm"))
    return "".join(out)


def broken(words: str, limit: int = 22) -> tuple[str, str]:
    """A sentence on two lines of the card."""
    cut = words.rfind(" ", 0, limit)
    return words[:cut], words[cut + 1 :]


def parcel(kind: str, title: str, words: str, again: str, index: int) -> str:
    """The card that waits at the gate: what would happen, in the words that would go out."""
    texts = ""
    for cls, sentence in (("first", words), ("again", again)):
        one, two = broken(sentence)
        texts += f'<g class="{cls}">{say(-58, 14, one, "s")}{say(-58, 28, two, "s")}</g>'
    return (
        f'<g class="parcel" data-parcel="{index}" data-kind="{kind}">'
        + rect(-66, -35, 132, 70, "sheet", 5)
        + at(-49, -17, THINGS[kind](), scale=0.72)
        + say(-34, -13, title, "s b")
        + path("M-58 0H58", "thin")
        + texts
        + "</g>"
    )


def answers(  # noqa: PLR0913, PLR0917 - a pen stroke: place, size and kind
    x: float, y: float, w: float, h: float, gap: float, columns: int
) -> str:
    """The four answers as buttons; without JavaScript they are lettering on the wall."""
    out = []
    for index, (key, words, _) in enumerate(ANSWERS):
        px = x + index % columns * (w + gap)
        py = y + index // columns * (h + gap)
        out.append(
            f'<g class="answer" data-answer="{key}" transform="translate({num(px)} {num(py)})">'
            + rect(0, 0, w, h, "key", 8)
            + dot(18, h / 2, 6, "pip")
            + say(33, h / 2 + 5, words, "k")
            + "</g>"
        )
    return "".join(out)


def basket(x: float, y: float) -> str:
    """The waste paper basket, standing at (x, y)."""
    return at(
        x,
        y,
        path("M-19 -36H19L15 0H-15Z", "lp"),
        path("M-9 -30L-7 -6M0 -30V-6M9 -30L7 -6"),
        path("M-22 -36H22"),
        scale=0.82,
    )


def arch(x: float, floor: float, w: float, h: float, beyond: str = "") -> str:
    """The gate itself: two leaves that open only on a yes."""
    r = w / 2
    shape = f"M0 0V{num(-h + r)}A{num(r)} {num(r)} 0 0 1 {num(w)} {num(-h + r)}V0Z"
    half = f"M0 0V{num(-h + r)}A{num(r)} {num(r)} 0 0 1 {num(r)} {num(-h)}V0Z"
    other = f"M{num(w)} 0V{num(-h + r)}A{num(r)} {num(r)} 0 0 0 {num(r)} {num(-h)}V0Z"
    planks = "".join(f"M{num(w * f)} -4V{num(-h * 0.72)}" for f in (0.16, 0.33))
    more = "".join(f"M{num(w * f)} -4V{num(-h * 0.72)}" for f in (0.67, 0.84))
    return at(
        x,
        floor,
        path(shape, "beyond"),
        path(f"M{num(w * 0.2)} 0L{num(w * 0.42)} {num(-h * 0.36)}H{num(w * 0.58)}L{num(w * 0.8)} 0Z", "way"),
        beyond,
        f'<g class="leaf left">{path(half, "wood")}{path(planks, "plank")}{dot(w * 0.42, -h * 0.4, 3.4, "bolt")}</g>',
        f'<g class="leaf right" style="transform-origin:{num(w)}px 0">{path(other, "wood")}{path(more, "plank")}'
        f"{dot(w * 0.58, -h * 0.4, 3.4, 'bolt')}</g>",
        path(shape, "gateframe"),
    )


def steps_to(points: dict[str, list[Point]]) -> str:
    """The invisible ways a parcel takes, one for each answer; house.js moves it along them."""
    return "".join(f'<path class="way-{name}" d="{route(way, 14)}" fill="none"/>' for name, way in points.items())


def cellar(w: float, h: float, racks: int) -> str:
    """Files in the racks, receipts on the spike."""
    floor = h - 9
    out = [
        frame(w, h),
        say(12, 24, "CELLAR", "h"),
        say(12, 42, "Receipts and files.", "t"),
        say(12, 58, "They stay here.", "t"),
    ]
    width, half = 100, (h - 20) / 2
    for column in range(racks):
        x = 152 + column * (width + 14)
        out.append(
            path(
                f"M{num(x)} 10V{num(floor)}M{num(x + width)} 10V{num(floor)}"
                f"M{num(x)} {num(floor - half)}H{num(x + width)}"
            )
        )
        for level, base in enumerate((floor - half, floor)):
            if (column + level) % 2:
                for i in range(3):
                    out.append(rect(x + 5 + i * 31, base - 25, 27, 24, "lp", 1.5))
                    out.append(path(f"M{num(x + 11 + i * 31)} {num(base - 17)}h15", "a"))
            else:
                for i in range(8):
                    tall_ = 20 + (i * 7 % 3) * 3
                    out.append(rect(x + 6 + i * 11, base - tall_ - 1, 8.4, tall_, "lp", 1))
    spike = w - 52
    out.append(path(f"M{num(spike)} {num(floor)}V{num(floor - 62)}M{num(spike - 20)} {num(floor)}H{num(spike + 20)}"))
    for i, tilt in enumerate((-4, 3, -2, 5)):
        out.append(slip(spike, floor - 6 - i * 9, tilt))
    out.append(f'<g class="slip">{slip(spike, floor - 44, -3)}</g>')
    out.append(path(f"M6 {num(floor)}H{num(w - 6)}", "l"))
    return "".join(out)


def slip(x: float, y: float, tilt: int) -> str:
    """One receipt on the spike."""
    return (
        f'<g transform="rotate({tilt} {num(x)} {num(y)})">{rect(x - 24, y - 6, 48, 9, "paper", 1)}'
        f"{path(f'M{num(x - 18)} {num(y - 1.5)}h20', 'a')}</g>"
    )


# ---------------------------------------------------------------------------------------------------------------------
# The two drawings


def falling(x: float, top: float) -> str:
    """What comes down the chimney, one thing after the other."""
    return "".join(
        f'<g class="fall f{index}" transform="translate({num(x + shift)} {num(top)})"><g>{thing()}</g></g>'
        for index, (thing, shift) in enumerate(zip(THINGS.values(), (0, 2, -2, 1, 0), strict=True))
    )


def numbers(places: list[Point]) -> str:
    """1 to 6 along the way through the house, shown when nothing moves."""
    marks = "".join(
        at(x, y, dot(0, 0, 10.5, "num"), say(0, 4.6, str(index), "numt", "middle"))
        for index, (x, y) in enumerate(places, 1)
    )
    return f'<g class="nums" aria-hidden="true">{marks}</g>'


def belt(x0: float, x1: float, y: float) -> str:
    """A conveyor belt from x0 to x1 with its top at y."""
    line = f"M{num(x0 + 7)} {num(y + 7)}H{num(x1 - 7)}"
    return rect(x0, y, x1 - x0, 14, "belt", 7) + path(line, "flow")


def signpost(ground: float) -> str:
    """Where a yes sends things: one board for each kind of parcel."""
    out = [path(f"M832 {num(ground)}V{num(ground - 118)}")]
    for index, (kind, words, width) in enumerate(
        (("chat", "Chat", 46), ("calendar", "Calendar", 68), ("ticket", "Tickets", 60))
    ):
        y = ground - 110 + index * 27
        out.append(
            f'<g class="board" data-sign="{kind}">'
            + path(f"M832 {num(y)}H{832 + width}L{842 + width} {num(y + 11)}L{832 + width} {num(y + 22)}H832Z", "sign")
            + say(841, y + 15.5, words, "s")
            + "</g>"
        )
    return "".join(out)


def otto(x: float, floor: float, height: float) -> str:
    """Otto beside the draft, asking."""
    top = floor - height - 9
    return (
        heinzel("otto", x, floor, height)
        + '<g class="asks">'
        + path(
            f"M{num(x - 30)} {num(top - 24)}H{num(x + 30)}Q{num(x + 35)} {num(top - 24)} {num(x + 35)} {num(top - 19)}"
            f"V{num(top - 7)}Q{num(x + 35)} {num(top - 2)} {num(x + 30)} {num(top - 2)}H{num(x + 8)}"
            f"L{num(x + 4)} {num(top + 7)}"
            f"L{num(x - 2)} {num(top - 2)}H{num(x - 30)}Q{num(x - 35)} {num(top - 2)} {num(x - 35)} {num(top - 7)}"
            f"V{num(top - 19)}Q{num(x - 35)} {num(top - 24)} {num(x - 30)} {num(top - 24)}Z",
            "stick",
        )
        + say(x, top - 8.5, "Shall I?", "s b on", "middle")
        + "</g>"
    )


def wide(data: Object, count: dict[str, str]) -> str:
    """The house for tablets and desktops, 900 wide."""
    ground = 686
    bottom = 812
    left, right = 20, 780
    outline = f"M{left} {ground}V182H110V128H200V74H320V34H480V74H600V128H690V182H{right}V{ground}"
    attic = "M212 86H588V140H678V250H122V140H212Z"
    low = 460
    shop, gate_x, gate_w, high = 290, 334, 434, ground - low
    out = [
        cathedral(806, ground, 610),
        neighbours(ground),
        heaven(660, 58),
        rect(-900, ground, 2800, 3000, "soil"),
        path(f"M-900 {ground}H1900", "l"),
        # what lies under every street in Cologne
        at(842, 752, path(AMPHORA, "root")),
        say(842, 796, "Roman, probably", "s q", "middle"),
        path(f"{outline}V{bottom}H{left}Z", "wall"),
        path(f"{outline}V{bottom}H{left}Z", "outer"),
        chimney(48, 90, 92),
        falling(70, 48),
        say(110, 6, "YOUR DAY COMES IN", "h"),
        say(110, 25, "Mail, calendar, chat, code, tickets.", "t"),
        say(110, 42, "With your logins.", "t"),
        dot(400, 56, 13, "lit2"),
        path("M400 43V69M387 56H413M400 34V12M388 20H412"),
        path("M392 12q-6 -8 2 -10q2 6 8 5q6 -1 8 -7q6 8 -4 12Z", "a"),
        path(attic, "room"),
        path(attic, "glow"),
        say(226, 110, "THE SHELF", "h"),
        say(226, 128, f"{count['plugins']} plugins, in and out as you like", "t"),
        shelf(data["plugins"], 134, 146, 532, 74, 4),
        at(32, 262, doors(296, 176)),
        at(340, 262, kernel(136, 176, count["kernel"])),
        at(488, 262, night(280, 176)),
        at(32, low, workshop(shop, high, tall=False)),
        at(gate_x, low, gate_room(gate_w, high)),
        rect(321, low + BELT - 84, 14, 102, "hole"),
        path(f"M322 {low + BELT - 84}H334M322 {low + BELT + 18}H334"),
        belt(32 + 212, gate_x + 144, low + BELT),
        at(32, 706, cellar(736, 96, 4)),
        cat(732, 182),
        signpost(ground),
        # the way: chimney, under the shelf, into the kernel, on to the workshop
        pipe([(70, 182), (70, 235), (451, 235), (451, 364)]),
        pipe([(437, 424), (437, 450), (176, 450), (176, 530)]),
        path(f"M329 308H340M536 {262 + 176}V443H238V474", "wire"),
        pipe([(716, ground), (716, 730)], cls="chute", flanges=False),
        path(f"M768 {ground - 5}H832", "street"),
        numbers([(30, 118), (570, 106), (429, 281), (306, 477), (751, 478), (832, 556)]),
        # rooms as links
        hit("day", 0, 0, "M34 -14H350V30H314V68H194V122H104V182H34Z"),
        hit("shelf", 0, 0, attic),
        at(340, 262, hit("kernel", 136, 176)),
        at(32, 262, hit("doors", 296, 176)),
        at(488, 262, hit("night", 280, 176)),
        at(32, low, hit("workshop", shop, high)),
        at(gate_x, low, hit("gate", gate_w, high)),
        at(gate_x, low, counter_wide(high)),
        at(32, 706, hit("cellar", 736, 96)),
    ]
    return drawing(
        "wide",
        f"0 -24 900 {bottom + 36}",
        stars(-700, 1500, 430, (104, -16, 352, 50), (900, -40, 1240, 420)) + "".join(out),
    )


AMPHORA = (
    "M-10 -34H10M-7 -34V-26Q-22 -16 -18 2Q-14 22 0 26Q14 22 18 2Q22 -16 7 -26V-34"
    "M-7 -28Q-20 -30 -17 -14M7 -28Q20 -30 17 -14"
)


def chimney(x: float, y: float, h: float) -> str:
    """A brick chimney, 44 wide, with its top at y."""
    rows = int((h - 12) // 16)
    joints = "".join(
        f"M{num(x)} {num(y + 28 + i * 16)}h44M{num(x + (14, 30)[i % 2])} {num(y + 12 + i * 16)}v16" for i in range(rows)
    )
    return rect(x, y + 10, 44, h - 10, "brick") + path(joints, "thin") + rect(x - 6, y, 56, 12, "brick", 2)


def gate_words(*lines: str) -> str:
    """The gate's light and its name."""
    return say(14, 28, "THE GATE: YOU", "h big") + "".join(
        say(14, 47 + i * 17, line, "t") for i, line in enumerate(lines)
    )


def gate_room(w: float, h: float) -> str:
    """The room of the four answers, wide: belt, basket, Otto, and the gate at the far end."""
    floor = h - 10
    return "".join(
        (
            rect(0, 0, w, h, "room"),
            rect(0, 0, w, h, "gateglow"),
            gate_words("Nothing is posted without your yes."),
            basket(118, floor),
            path(f"M6 {num(floor)}H{num(w - 6)}"),
            otto(182, floor, 124),
            arch(w - 98, floor, 90, 164),
        )
    )


def counter(cards: Point, keys: str, ways: dict[str, list[Point]], parked: Point) -> str:
    """What moves and what can be pressed at the gate; drawn above the room's own link."""
    parcels = "".join(parcel(*one, index) for index, one in enumerate(PARCELS))
    note = path("M30 -48H78V-14L66 -4H30Z", "stick") + path("M38 -37H70M38 -28H62M38 -19H56", "stickl")
    return (
        f'<g class="ways">{steps_to(ways)}</g>'
        f'<g class="parked" transform="translate({num(parked[0])} {num(parked[1])}) scale(.5)"></g>'
        f'<g class="courier" transform="translate({num(cards[0])} {num(cards[1])})">{parcels}'
        f'<g class="note">{note}</g></g>{keys}'
    )


def counter_wide(h: float) -> str:
    """The counter beside the belt; from here the workshop is to the left and the street to the right."""
    x, y = 76, BELT - 36
    door = (381, y + 20)
    sign = {f"yes{i}": [(x, y), door, (470, y + 20), (524, h - 99 + i * 27)] for i in range(3)}
    ways = {
        "in": [(-158, y), (x, y)],
        **sign,
        "no": [(x, y), (118, y), (118, h - 22)],
        "later": [(x, y), (-52, BELT - 18)],
        "again": [(-52, BELT - 18), (x, y)],
        "back": [(x, y), (-158, y)],
    }
    return counter((x, y), answers(226, 55, 104, 36, 5, 1), ways, (-52, BELT - 18))


def gate_tall(w: float) -> str:
    """The room of the four answers for phones: the proposal comes down on a lift, the signs stand behind the gate."""
    floor = 214
    signs = path("M48 0V-92") + "".join(
        f'<g class="board" data-sign="{kind}">{rect(26, -92 + i * 26, 44, 21, "sign", 2)}'
        f"{at(48, -81.5 + i * 26, THINGS[kind](), scale=0.62)}</g>"
        for i, kind in enumerate(("chat", "calendar", "ticket"))
    )
    return "".join(
        (
            rect(0, 0, w, 344, "room"),
            rect(0, 0, w, 344, "gateglow"),
            gate_words("Nothing is posted", "without your yes."),
            path("M212 0V178M332 0V178", "l"),
            rect(202, 178, 140, 8, "lp", 2),
            basket(272, floor),
            path(f"M6 {floor}H{num(w - 6)}"),
            arch(14, floor, 96, 136, signs),
            otto(160, floor, 108),
        )
    )


def counter_tall() -> str:
    """The counter for phones; the workshop is one floor up."""
    x, y = 272, 142
    ways = {
        "in": [(143, -110), (x, -110), (x, y)],
        **{f"yes{i}": [(x, y), (62, y), (62, 133 + i * 26)] for i in range(3)},
        "no": [(x, y), (x, 200)],
        "later": [(x, y), (x, -50)],
        "again": [(x, -50), (x, y)],
        "back": [(x, y), (x, -110), (143, -110)],
    }
    return counter((x, y), answers(14, 228, 156, 46, 10, 2), ways, (x, -50))


def tall(data: Object, count: dict[str, str]) -> str:
    """The house for phones: 390 wide, one room above the other, in the order of the way through it."""
    width, x = 350, 20
    heights = {"shelf": 190, "kernel": 176, "doors": 160, "night": 190, "workshop": 226, "gate": 344}
    top = 176
    places: dict[str, float] = {}
    y = float(top + 12)
    for key, height in heights.items():
        places[key] = y
        y += height + 18
    ground = places["gate"] + heights["gate"]
    places["cellar"] = ground + 22
    bottom = places["cellar"] + 108
    outline = f"M8 {num(ground)}V{top}H60V136H110V100H280V136H330V{top}H382V{num(ground)}"
    small = 214
    bodies = {
        "shelf": frame(width, 190)
        + say(12, 24, "THE SHELF", "h")
        + say(12, 42, f"{count['plugins']} plugins, in and out as you like", "t")
        + shelf(data["plugins"], 10, 54, 330, 104, 3),
        "kernel": kernel(width, 176, count["kernel"], tall=True),
        "doors": doors(width, 160),
        "night": night(width, 190),
        "workshop": workshop(width, 226, tall=True),
        "gate": gate_tall(width),
        "cellar": cellar(width, 96, 1),
    }
    k, w4 = places["kernel"], places["workshop"]
    out = [
        cathedral(292, ground, ground - 22, near=False),
        heaven(338, 32),
        rect(-400, ground, 1200, 3000, "soil"),
        path(f"M-400 {num(ground)}H800", "l"),
        path(f"{outline}V{num(bottom)}H8Z", "wall solid"),
        path(f"{outline}V{num(bottom)}H8Z", "outer"),
        chimney(65, 64, 72),
        falling(87, 38),
        say(122, 26, "YOUR DAY COMES IN", "h"),
        say(122, 44, "Mail, calendar, chat,", "t"),
        say(122, 61, "code, tickets.", "t"),
        say(122, 78, "With your logins.", "t"),
        dot(195, 142, 15, "lit2"),
        path("M195 127V157M180 142H210", "l"),
        *(at(x, places[key], body) for key, body in bodies.items()),
        rect(x + 206, w4 + 214, 132, 44, "hole"),
        path(f"M{x + 206} {num(w4 + 226)}v20M{x + 338} {num(w4 + 226)}v20"),
        path(f"M{x + 212} {num(w4 + 70)}V{num(places['gate'])}M{x + 332} {num(w4 + 70)}V{num(places['gate'])}"),
        # the way
        pipe(
            [
                (87, 136),
                (87, 160),
                (14, 160),
                (14, places["shelf"] + 174),
                (x + small + 111, places["shelf"] + 174),
                (x + small + 111, k + 102),
            ]
        ),
        pipe(
            [
                (x + small + 97, k + 162),
                (x + small + 97, k + 185),
                (14, k + 185),
                (14, w4 - 9),
                (x + 144, w4 - 9),
                (x + 144, w4 + 70),
            ]
        ),
        path(
            f"M{x + small + 20} {num(k + 164)}V{num(places['doors'] + 46)}"
            f"M{x + 206} {num(places['night'] + 190)}V{num(w4 + 14)}",
            "wire",
        ),
        pipe([(318, ground), (318, places["cellar"] + 24)], flanges=False, cls="chute"),
        numbers(
            [
                (56, 60),
                (348, places["shelf"] + 20),
                (x + small + 20, k + 88),
                (143, w4 + 20),
                (212, places["gate"] + 24),
                (34, places["gate"] + 92),
            ]
        ),
        hit("day", 0, 0, "M50 4H282V92H112V136H50Z"),
        at(x, places["shelf"], hit("shelf", width, 190)),
        at(x, k, hit("kernel", width, 176)),
        *(at(x, places[key], hit(key, width, heights[key])) for key in ("doors", "night", "workshop", "gate")),
        at(x, places["gate"], counter_tall()),
        at(x, places["cellar"], hit("cellar", width, 96)),
    ]
    return drawing("tall", f"0 0 390 {num(bottom + 14)}", stars(-200, 600, 150, (112, 4, 312, 90)) + "".join(out))


def drawing(kind: str, box: str, inside: str) -> str:
    """One of the two drawings; both carry the same rooms, and only one is ever shown."""
    return (
        f'<svg class="hz-plan hz-plan-{kind}" viewBox="{box}" role="group" '
        f'aria-label="A cross-section of the hz house" data-search-exclude>{inside}</svg>'
    )


def shared() -> str:
    """The three guides, the lamplight and the hatching, once for both drawings."""
    return (
        '<svg class="hz-plan-parts" width="0" height="0" aria-hidden="true" focusable="false"><defs>'
        + guide_symbol("pip", "helper-timekeeper.svg")
        + guide_symbol("ada", "helper-draftkeeper.svg")
        + guide_symbol("otto", "helper-reviewer.svg")
        + '<clipPath id="hz-round"><circle cx="256" cy="336" r="226"/></clipPath>'
        '<radialGradient id="hz-lamp" cx=".5" cy=".3" r=".8"><stop class="g1" offset="0"/><stop class="g2" offset="1"/>'
        '</radialGradient><radialGradient id="hz-gatelight" cx=".85" cy=".6" r=".9"><stop class="g3" offset="0"/>'
        '<stop class="g4" offset="1"/></radialGradient>'
        '<pattern id="hz-hatch" width="9" height="9" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">'
        '<path class="hatchline" d="M0 0V9"/></pattern>'
        '<pattern id="hz-soil" width="64" height="40" patternUnits="userSpaceOnUse">'
        '<path class="hatchline" d="M4 9h12M30 5h6M46 17h11M14 25h7M34 32h13M56 36h5"/></pattern></defs></svg>'
    )


def copy_icons() -> str:
    """The copy glyph and the check of every copy button on the site."""
    return (
        '<svg class="hz-copy__icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" '
        'stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect width="14" height="14" x="8" y="8" '
        'rx="2" ry="2"/><path d="M4 16c-1.1 0-2-.9-2-2V4c0-1.1.9-2 2-2h10c1.1 0 2 .9 2 2"/></svg>'
        '<svg class="hz-copy__done" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" '
        'stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M20 6 9 17l-5-5"/></svg>'
        '<span class="hz-visually-hidden" aria-live="polite"></span>'
    )


def words(room: Room, count: dict[str, str], page_url: str, *, full: bool) -> str:
    """A room in words: two sentences, and one command or one link."""
    text = html.escape(room.text.format(**count))
    more = f"<p>{html.escape(room.more.format(**count))}</p>" if full else ""
    level = "h2" if full else "h3"
    if room.command:
        identity = f"hz-house-{room.key}"
        action = (
            f'<div class="hz-command"><code id="{identity}">{html.escape(room.command)}</code>'
            f'<button type="button" data-copy="{identity}" aria-label="Copy command" title="Copy" hidden>'
            f"{copy_icons()}</button></div>"
        )
    else:
        base = page_url.rstrip("/") or "."
        target = posixpath.relpath(room.link, base) + "/"
        action = (
            f'<p><a class="hz-button hz-button-quiet" href="{html.escape(target)}">{html.escape(room.action)}</a></p>'
        )
    return (
        f'<li id="hz-room-{room.key}" data-words="{room.key}"><{level}>{html.escape(room.title)}</{level}>'
        f"<p>{text}</p>{more}{action}</li>"
    )


def house(data: Object, page_url: str, *, full: bool = False) -> str:
    """The whole piece: heading, both drawings, and the list of rooms that says it all without a picture."""
    count = facts(data)
    rooms = "".join(words(room, count, page_url, full=full) for room in ROOMS)
    said = "".join(f'<span data-said="{key}">{html.escape(text)}</span>' for key, _, text in ANSWERS)
    level = "" if full else '<h2 id="look-inside">Look inside.</h2>'
    intro = "<p>This is how hz works, cut open. Pick a room. A proposal is waiting at the gate for your answer.</p>"
    return (
        f'<section class="hz-house" data-house aria-label="How hz works"{" data-full" if full else ""} markdown="0">'
        f'{shared()}<div class="hz-house-in"><div class="hz-house-head">{level}{intro}</div>'
        f'<div class="hz-house-plan">{wide(data, count)}{tall(data, count)}</div>'
        f'<div class="hz-house-words"><ol>{rooms}</ol>'
        f'<p class="hz-house-said" role="status" aria-live="polite"></p><template>{said}</template></div>'
        f'<p class="hz-house-honest">{html.escape(NOT_BUILT)}</p></div></section>'
    ).replace("><", ">\n<")
