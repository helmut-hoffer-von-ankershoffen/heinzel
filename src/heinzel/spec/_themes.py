"""Themes: how the web app looks, as data a plugin ships (ADR 0044).

A theme is a name, a title, the colours of the web app's tokens for light and dark, two font stacks, its type scale,
density and corner radii, a border width, and optionally font files of its own. Every value ends up as a CSS custom
property, so each is checked against a grammar that can't leave its declaration: hex colours, a CSS length, an integer
weight, and font stacks of family names from a small character set. A font file is a `.woff2` inside the theme's own
directory, checked at import and again when the web head serves it from its own origin: the web head's CSP
(`font-src 'self'`) loads no remote font. A logo is SVG files in the same directory, held to the same path rules and
refused if they could run anything or load anything from outside themselves.
"""

import os
import re
import stat
import sys as _sys
from typing import Annotated, Literal, cast

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    ValidationError,
    model_validator,
)

from heinzel.spec._look_signals import Daypart, Weather

THEME_SUFFIX = ".toml"
DEFAULT = "default"
"""The built-in theme's name: always there, never redeclared by a plugin."""
MAX_NAME = 64
MAX_TITLE = 64
MAX_FONT_STACK = 300
NAME = r"^[a-z](?:-?[a-z0-9])*$"
HEX = r"^#(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{6})$"
_MAGNITUDE = r"(?:[0-9]{1,3}(?:\.[0-9]{1,4})?|\.[0-9]{1,4})(?:px|rem|em)"
LENGTH = rf"^(?:0|{_MAGNITUDE})$"
"""A CSS length: `0`, or a number with `px`, `rem` or `em`, e.g. `0.5rem` or `1px`; no `calc()`, no `var()`."""
SIGNED_LENGTH = rf"^(?:0|-?{_MAGNITUDE})$"
"""A CSS length that may be negative, for letter spacing: `0`, `-0.5px`, `0.01em`."""
_FAMILY = re.compile(r'^(?:-?[A-Za-z][A-Za-z0-9-]*(?: [A-Za-z][A-Za-z0-9-]*)*|"[A-Za-z0-9][A-Za-z0-9 ._-]*")$')
"""One family in a stack: unquoted identifiers (`system-ui`, `-apple-system`) or a double-quoted name (`"SF Mono"`)."""
CSS_WIDE = frozenset({"inherit", "initial", "unset", "revert", "revert-layer", "default"})
"""Keywords CSS reserves; unquoted inside a stack they make the whole declaration invalid."""
FAMILY = r"^[A-Za-z0-9][A-Za-z0-9._-]*(?: [A-Za-z0-9._-]+)*$"
"""The family a theme's font file provides: what a double-quoted name in a stack may hold, e.g. `Acme Sans`."""
MAX_FAMILY = 64
FONT_FILE = r"^(?:[A-Za-z0-9_][A-Za-z0-9._-]*/){0,7}[A-Za-z0-9_][A-Za-z0-9._-]*\.woff2$"
"""A relative path of plain names inside the theme's directory ending in `.woff2`: no `..`, no leading `/` or `.`."""
MAX_FONT_FILE = 200
MAX_FONTS = 16
MAX_FONT_BYTES = 2 * 1024 * 1024
"""The largest font file a theme may ship, 2 MB."""
WOFF2_SIGNATURE = b"wOF2"
WEIGHT_MIN, WEIGHT_MAX = 100, 900
FONT_ROUTE = "/theme-fonts"
"""Where the web head serves themes' font files, outside `/api`: `@font-face` and `FontFace` send no session token."""
LOGO_FILE = r"^(?:[A-Za-z0-9_][A-Za-z0-9._-]*/){0,7}[A-Za-z0-9_][A-Za-z0-9._-]*\.svg$"
"""A relative path of plain names inside the theme's directory ending in `.svg`: no `..`, no leading `/` or `.`."""
MAX_LOGO_BYTES = 200 * 1024
"""The largest logo file a theme may ship, 200 KB."""
MAX_ALT = 64
LOGO_ROUTE = "/theme-assets"
"""Where the web head serves themes' logos, outside `/api`: an `<img>` sends no session token."""
LOGO_NAMES = ("light", "dark", "mark")
"""The logo files a theme can have, by the name the web head serves them under: `<name>.svg`."""
LOGO_CSP = "default-src 'none'; style-src 'unsafe-inline'"
"""The Content Security Policy of a served logo: opened on its own, it loads nothing and runs nothing."""
MAX_STOPS = 4
MAX_BACKDROP_OPACITY = 0.9
"""A backdrop never covers `background` entirely, and the contrast check decides the rest."""
MAX_VARIANTS = 32
MIN_CONTRAST = 4.5
"""The WCAG AA contrast of body text, checked for the base and every variant in both modes."""
_SVG = "{http://www.w3.org/2000/svg}"
_REFERENCES = frozenset({"href", "src"})
_LOGO_PATH_RULE = (
    "a path inside the theme's directory of letters, digits, dots, underscores and dashes, ending in .svg, e.g. "
)
_LENGTH_RULE = "a CSS length: 0, or a number with px, rem or em, e.g. "
_RULES = {
    "string_pattern_mismatch": {
        "name": "lowercase words joined by single dashes, e.g. acme",
        "radius": _LENGTH_RULE + "0.75rem",
        "radius_control": _LENGTH_RULE + "0.5rem",
        "border_width": _LENGTH_RULE + "1px",
        "font_size": _LENGTH_RULE + "15px",
        "font_size_small": _LENGTH_RULE + "13px",
        "icon_size": _LENGTH_RULE + "18px",
        "row_height": _LENGTH_RULE + "36px",
        "spacing": _LENGTH_RULE + "0.25rem",
        "heading_tracking": "a CSS length that may be negative: 0, or a number with px, rem or em, e.g. -0.5px",
        "family": "letters, digits, single spaces, dots, underscores and dashes, e.g. Acme Sans",
        "file": (
            "a path inside the theme's directory of letters, digits, dots, underscores and dashes, ending in .woff2, "
            "e.g. fonts/acme-sans.woff2"
        ),
        "weight": "one weight or a range of two, 100 to 900, e.g. 400 or 100 900",
        "light": _LOGO_PATH_RULE + "logo/wordmark-light.svg",
        "dark": _LOGO_PATH_RULE + "logo/wordmark-dark.svg",
        "mark": _LOGO_PATH_RULE + "logo/mark.svg",
        "height": _LENGTH_RULE + "24px",
    },
}

Colour = Annotated[
    str, StringConstraints(pattern=HEX, to_lower=True), Field(description="A hex colour, `#rgb` or `#rrggbb`.")
]
Length = Annotated[str, Field(pattern=LENGTH, description="A CSS length: `0`, or a number with px, rem or em.")]
SignedLength = Annotated[
    str, Field(pattern=SIGNED_LENGTH, description="A CSS length that may be negative, e.g. `-0.5px` or `0`.")
]


def font_stack_problem(stack: str) -> str | None:
    """Why `stack` isn't a safe font-family stack, or None.

    A stack is printable ASCII: family names separated by commas. A name is unquoted words that start with a letter
    (one leading dash allowed) and hold letters, digits and dashes, or a double-quoted name of letters, digits,
    spaces, dots, underscores and dashes. Nothing else passes: no `;`, `}`, `(` (so no `url(` or `var(`), no
    backslash, no single quote, no quote inside a name, no newline, and no CSS-wide keyword such as `inherit`.
    """
    if not (stack.isascii() and stack.isprintable()):
        return "a font stack is one line of printable ASCII characters"
    if not stack.strip():
        return "a font stack names at least one family, e.g. system-ui, sans-serif"
    if len(stack) > MAX_FONT_STACK:
        return f"a font stack is at most {MAX_FONT_STACK} characters"
    for family in stack.split(","):
        if family.strip().lower() in CSS_WIDE:
            return f"{family.strip()!r} is a CSS keyword, not a font family; quote it if a font has that name"
        if not _FAMILY.fullmatch(family.strip()):
            return (
                f"{family.strip()!r} isn't a font family name: use letters, digits, spaces and dashes, and double "
                'quotes around a name with other characters, e.g. "SF Mono"'
            )
    return None


def _font_stack(value: str) -> str:
    if problem := font_stack_problem(value):
        raise ValueError(problem)
    return ", ".join(family.strip() for family in value.split(","))


def _one_line(value: str) -> str:
    if any(not character.isprintable() for character in value):
        msg = "the title is one line of printable characters"
        raise ValueError(msg)
    return value


def _one_line_alt(value: str) -> str:
    if any(not character.isprintable() for character in value):
        msg = "the alt text is one line of printable characters"
        raise ValueError(msg)
    return value


def _weight_range(value: str) -> str:
    weights = [int(part) for part in value.split(" ")]
    if any(not WEIGHT_MIN <= weight <= WEIGHT_MAX for weight in weights) or weights != sorted(weights):
        msg = f"a weight is {WEIGHT_MIN} to {WEIGHT_MAX}, and a range goes low to high, e.g. 400 or 100 900"
        raise ValueError(msg)
    return value


FontStack = Annotated[str, AfterValidator(_font_stack)]


class ThemeFont(BaseModel):
    """A font file a theme ships, a `.woff2` inside its theme's directory; the web app loads it with `FontFace`."""

    model_config = ConfigDict(extra="forbid", frozen=True, revalidate_instances="always")

    family: str = Field(
        pattern=FAMILY,
        max_length=MAX_FAMILY,
        description="The family name the theme's font stacks use for it, e.g. `Acme Sans`.",
    )
    file: str = Field(
        pattern=FONT_FILE,
        max_length=MAX_FONT_FILE,
        description="The `.woff2` file, relative to the theme file's directory, e.g. `fonts/acme-sans.woff2`.",
    )
    weight: Annotated[str, AfterValidator(_weight_range)] = Field(
        default="400",
        pattern=r"^[0-9]{3}(?: [0-9]{3})?$",
        description="The weight it covers, e.g. `400`, or a variable font's range, e.g. `100 900`.",
    )
    style: Literal["normal", "italic"] = Field(default="normal", description="`normal` or `italic`.")


LogoFile = Annotated[str, Field(pattern=LOGO_FILE, max_length=MAX_FONT_FILE)]


class ThemeLogo(BaseModel):
    """A theme's logo (`[logo]` in its file): SVG files inside its theme's directory, served by the web head."""

    model_config = ConfigDict(extra="forbid", frozen=True, revalidate_instances="always")

    light: LogoFile = Field(
        description="The logo on a light background, relative to the theme file's directory, e.g. `logo/light.svg`."
    )
    dark: LogoFile | None = Field(default=None, description="The logo on a dark background; `light` when not given.")
    mark: LogoFile | None = Field(
        default=None, description="A square logo for narrow places such as a collapsed sidebar; none when not given."
    )
    alt: Annotated[str, AfterValidator(_one_line_alt)] = Field(
        min_length=1, max_length=MAX_ALT, description="What the logo says, for screen readers, e.g. `Acme`."
    )
    height: Length = Field(default="24px", description="How tall the logo is shown, e.g. `24px`.")

    def file(self, name: str) -> str | None:
        """The file of logo `name` (`light`, `dark` or `mark`): `dark` falls back to `light`; None if there is none."""
        match name:
            case "light":
                return self.light
            case "dark":
                return self.dark or self.light
            case "mark":
                return self.mark
            case _:
                return None

    def files(self) -> tuple[str, ...]:
        """Every file the logo names, each once."""
        return tuple(dict.fromkeys(file for file in (self.light, self.dark, self.mark) if file))


def _stop(value: str) -> str:
    if re.fullmatch(HEX, value):
        return value.lower()
    if value in COLOUR_TOKENS:
        return value
    msg = f"a stop is a hex colour, e.g. #fde68a, or a colour token of the theme, e.g. primary; not {value[:40]!r}"
    raise ValueError(msg)


Stop = Annotated[str, AfterValidator(_stop)]


class ThemeBackdrop(BaseModel):
    """A gradient behind the main area (`[light.backdrop]`), of hex colours and the theme's own colour tokens.

    The web app builds the CSS from these typed parts: a kind, an angle in degrees and two to four stops, each a hex
    colour or a token name it turns into `var(--color-<token>)`; no other text reaches CSS, and no `url()` exists.
    """

    model_config = ConfigDict(extra="forbid", frozen=True, revalidate_instances="always")

    gradient: Literal["linear", "radial"] = Field(description="`linear` (along `angle`) or `radial` (from the centre).")
    angle: int = Field(
        default=180, ge=0, le=360, strict=True, description="The direction of a linear gradient in degrees, e.g. `180`."
    )
    stops: tuple[Stop, ...] = Field(
        min_length=2,
        max_length=MAX_STOPS,
        description="Two to four colours: hex, e.g. `#fde68a`, or a token of the theme, e.g. `primary`.",
    )
    opacity: float = Field(
        default=0.6,
        ge=0,
        le=MAX_BACKDROP_OPACITY,
        description=f"How strongly it shows over `background`, 0 to {MAX_BACKDROP_OPACITY}, e.g. `0.6`.",
    )


class ThemeColours(BaseModel):
    """The colours of the web app's tokens in one mode; each becomes `--color-<token>` (underscores as dashes)."""

    model_config = ConfigDict(extra="forbid", frozen=True, revalidate_instances="always")

    background: Colour
    foreground: Colour
    muted: Colour
    muted_foreground: Colour
    card: Colour
    border: Colour
    primary: Colour
    primary_foreground: Colour
    accent: Colour
    ok: Colour
    warn: Colour
    bad: Colour
    ring: Colour
    sidebar: Colour
    input: Colour
    popover: Colour
    accent_foreground: Colour = Field(
        description="Text and icons of the active navigation item and of links; `foreground` when not given."
    )
    icon: Colour = Field(description="Icons that aren't active; `muted_foreground` when not given.")
    main_tint: Colour | None = Field(
        default=None, description="A tint behind the main content area (`--color-main-tint`); none when not given."
    )
    backdrop: ThemeBackdrop | None = Field(
        default=None, description="A gradient behind the main area only; sidebar and cards stay solid."
    )

    @model_validator(mode="before")
    @classmethod
    def _derived(cls, data: object) -> object:
        """Tokens added later default to one every theme has, so a theme written before them stays valid."""
        if isinstance(data, dict):
            given = dict[object, object](cast("dict[object, object]", data))
            for token, source in (("accent_foreground", "foreground"), ("icon", "muted_foreground")):
                if token not in given and source in given:
                    given[token] = given[source]
            return given
        return data


COLOUR_TOKENS = frozenset(name for name in ThemeColours.model_fields if name != "backdrop")
"""The colour tokens of a theme, which a backdrop's stops may name."""


Override = Annotated[Colour | None, Field(description="A hex colour replacing the base's; unset keeps it.")]


class ThemeOverrides(BaseModel):
    """What a variant changes in one mode: any colour token, the main tint and the backdrop; the rest stays."""

    model_config = ConfigDict(extra="forbid", frozen=True, revalidate_instances="always")

    background: Override = None
    foreground: Override = None
    muted: Override = None
    muted_foreground: Override = None
    card: Override = None
    border: Override = None
    primary: Override = None
    primary_foreground: Override = None
    accent: Override = None
    ok: Override = None
    warn: Override = None
    bad: Override = None
    ring: Override = None
    sidebar: Override = None
    input: Override = None
    popover: Override = None
    accent_foreground: Override = None
    icon: Override = None
    main_tint: Override = None
    backdrop: ThemeBackdrop | None = Field(default=None, description="A backdrop that replaces the base's.")


def _words(value: object) -> object:
    """One word or a list of them: `"rain"` is `["rain"]`."""
    return [value] if isinstance(value, str) else value


class ThemeWhen(BaseModel):
    """When a variant applies, e.g. `when = { daypart = "night", weather = ["rain", "drizzle"] }`.

    Every signal it names has one of its values. Signals are a closed vocabulary (ADR 0060), so a misspelt one is
    refused at import.
    """

    model_config = ConfigDict(extra="forbid", frozen=True, revalidate_instances="always")

    daypart: tuple[Daypart, ...] = Field(default=(), max_length=6, description="Any of these dayparts, e.g. `night`.")
    weather: tuple[Weather, ...] = Field(default=(), max_length=10, description="Any of these, e.g. `rain`.")

    @model_validator(mode="before")
    @classmethod
    def _lists(cls, data: object) -> object:
        if isinstance(data, dict):
            given = cast("dict[str, object]", data)
            return {key: _words(value) for key, value in given.items()}
        return data

    @model_validator(mode="after")
    def _some(self) -> "ThemeWhen":
        if not (self.daypart or self.weather):
            msg = 'a variant\'s `when` names at least one signal, e.g. { daypart = "night" }'
            raise ValueError(msg)
        return self

    @property
    def specificity(self) -> int:
        """How many signals it names: the variant naming more of them wins."""
        return bool(self.daypart) + bool(self.weather)

    def matches(self, signals: "Signals") -> bool:
        """Whether every signal it names has one of its values now; an unknown signal matches nothing."""
        return (not self.daypart or signals.get("daypart") in self.daypart) and (
            not self.weather or signals.get("weather") in self.weather
        )


type Signals = dict[str, str | None]
"""Signal values by name, e.g. `{"daypart": "night", "weather": None}`; None when no module provides one."""


class ThemeVariant(BaseModel):
    """A variant of a theme (`[[variant]]`): colours that apply when its signals match (ADR 0060)."""

    model_config = ConfigDict(extra="forbid", frozen=True, revalidate_instances="always")

    when: ThemeWhen = Field(description='The signals it follows, e.g. `{ daypart = "night" }`.')
    light: ThemeOverrides | None = Field(default=None, description="What changes in light mode.")
    dark: ThemeOverrides | None = Field(default=None, description="What changes in dark mode.")

    def overrides(self, mode: Literal["light", "dark"]) -> ThemeOverrides | None:
        """What it changes in `mode`."""
        return self.light if mode == "light" else self.dark


def variant_of(variants: tuple[ThemeVariant, ...], signals: Signals) -> int | None:
    """The index of the variant in effect: of those matching, the one naming most signals, the first on a tie."""
    best: int | None = None
    for index, variant in enumerate(variants):
        if variant.when.matches(signals) and (
            best is None or variant.when.specificity > variants[best].when.specificity
        ):
            best = index
    return best


def apply(colours: ThemeColours, overrides: ThemeOverrides | None) -> ThemeColours:
    """`colours` with what `overrides` sets."""
    if overrides is None:
        return colours
    return ThemeColours.model_validate(colours.model_dump() | overrides.model_dump(exclude_none=True))


def _channel(value: int) -> float:
    unit = value / 255
    return unit / 12.92 if unit <= 0.04045 else ((unit + 0.055) / 1.055) ** 2.4  # noqa: PLR2004 - sRGB constants


def _rgb(colour: str) -> tuple[int, int, int]:
    digits = colour.removeprefix("#")
    if len(digits) == 3:  # noqa: PLR2004 - #rgb
        digits = "".join(digit * 2 for digit in digits)
    return int(digits[0:2], 16), int(digits[2:4], 16), int(digits[4:6], 16)


def _luminance(rgb: tuple[float, float, float]) -> float:
    red, green, blue = (_channel(round(part)) for part in rgb)
    return 0.2126 * red + 0.7152 * green + 0.0722 * blue


def contrast(first: str, second: str) -> float:
    """The WCAG contrast ratio of two hex colours, 1 to 21."""
    lighter, darker = sorted((_luminance(_rgb(first)), _luminance(_rgb(second))), reverse=True)
    return (lighter + 0.05) / (darker + 0.05)


def _blend(top: str, bottom: str, opacity: float) -> str:
    opacity = round(opacity * 100) / 100  # as the web app draws it: `color-mix` at a whole percent
    mixed = (t * opacity + b * (1 - opacity) for t, b in zip(_rgb(top), _rgb(bottom), strict=True))
    return "#" + "".join(f"{round(part):02x}" for part in mixed)


def _surfaces(colours: ThemeColours) -> list[tuple[str, str]]:
    """What the main area's text sits on, by name: the background, the tint, each backdrop stop over the background."""
    surfaces = [("background", colours.background)]
    if colours.main_tint:
        surfaces.append(("main_tint", colours.main_tint))
    if backdrop := colours.backdrop:
        for stop in backdrop.stops:
            value = stop if stop.startswith("#") else getattr(colours, stop) or colours.background
            surfaces.append((f"backdrop stop {stop}", _blend(value, colours.background, backdrop.opacity)))
    return surfaces


def contrast_problems(colours: ThemeColours) -> list[str]:
    """Where text in `colours` falls under 4.5:1, in words.

    `foreground` and `muted_foreground` are checked on cards, the sidebar, popovers and every main surface.
    `primary_foreground` is checked on opaque primary controls.
    """
    pairs = [
        (text, surface, getattr(colours, text), getattr(colours, surface))
        for surface in ("card", "sidebar", "popover")
        for text in ("foreground", "muted_foreground")
    ]
    pairs.append(("primary_foreground", "primary", colours.primary_foreground, colours.primary))
    for surface, value in _surfaces(colours):
        pairs += [
            ("foreground", surface, colours.foreground, value),
            ("muted_foreground", surface, colours.muted_foreground, value),
        ]
    return [
        f"{text} on {surface} is {ratio:.2f}:1, under {MIN_CONTRAST}:1"
        for text, surface, first, second in pairs
        if (ratio := contrast(first, second)) < MIN_CONTRAST
    ]


type AvatarSlot = Literal[
    "hat-young", "hat-grown", "hat-old", "outfit-baby", "outfit-young", "outfit-grown", "outfit-old"
]


class ThemeHeinzel(BaseModel):
    """Checked colours and decorations for the core drawing; personal look choices stay in charge."""

    model_config = ConfigDict(extra="forbid", frozen=True, revalidate_instances="always")

    palette: dict[Literal["hat", "shirt", "scarf"], Colour] = Field(
        default_factory=dict[Literal["hat", "shirt", "scarf"], Colour],
        max_length=3,
        description="Colours for default hat, shirt and scarf parts.",
    )
    assets: dict[AvatarSlot, LogoFile] = Field(
        default_factory=dict[AvatarSlot, LogoFile],
        max_length=7,
        description="Optional original SVG hat/outfit layers per age, relative to the theme file (ADR 0073).",
    )
    decorations: tuple[Literal["snow"], ...] = Field(
        default=(),
        max_length=1,
        description="Optional decoration of every core avatar; snow adds a cap patch and scarf.",
    )


class Theme(BaseModel):
    """A look for the web app: colours, fonts, type scale, density, radii and border width (ADR 0044)."""

    model_config = ConfigDict(extra="forbid", frozen=True, revalidate_instances="always")

    name: str = Field(pattern=NAME, max_length=MAX_NAME, description="Lowercase words joined by dashes, e.g. `acme`.")
    title: Annotated[str, AfterValidator(_one_line)] = Field(
        min_length=1, max_length=MAX_TITLE, description="What people pick it by, e.g. `Acme`."
    )
    default_priority: int | None = Field(
        default=None,
        strict=True,
        ge=0,
        le=1000,
        description="Opt into automatic theme selection; higher wins, ties use module and theme name. None opts out.",
    )
    heinzel: ThemeHeinzel | None = Field(default=None, description="The core avatar palette and decorations.")
    light: ThemeColours = Field(description="The colours in light mode.")
    dark: ThemeColours = Field(description="The colours in dark mode.")
    font_sans: FontStack = Field(
        description="The font-family stack of text, installed or shipped fonts, e.g. `system-ui, sans-serif`."
    )
    font_mono: FontStack = Field(
        description="The font-family stack of code, installed or shipped fonts, e.g. `ui-monospace, monospace`."
    )
    radius: Length = Field(default="0.75rem", description="The corner radius of cards and dialogs, e.g. `0.75rem`.")
    radius_control: Length = Field(
        default="0.5rem", description="The corner radius of buttons, inputs and navigation items, e.g. `0.5rem`."
    )
    border_width: Length = Field(description="The width of borders, e.g. `1px`.")
    font_size: Length = Field(default="15px", description="The size of the app's text, e.g. `15px`.")
    font_size_small: Length = Field(default="13px", description="The size of secondary text, e.g. `13px`.")
    icon_size: Length = Field(default="18px", description="The size of icons, e.g. `18px`.")
    row_height: Length = Field(default="36px", description="The height of navigation and list rows, e.g. `36px`.")
    heading_weight: int = Field(
        default=600, ge=WEIGHT_MIN, le=WEIGHT_MAX, strict=True, description="The weight of headings, e.g. `600`."
    )
    heading_tracking: SignedLength = Field(
        default="0", description="The letter spacing of headings, e.g. `-0.5px` or `0`."
    )
    spacing: Length = Field(default="0.25rem", description="The base step of gaps and padding, e.g. `0.25rem`.")
    fonts: tuple[ThemeFont, ...] = Field(
        default=(),
        max_length=MAX_FONTS,
        description="Font files the theme ships (`[[fonts]]` in its file); its stacks name their families.",
    )
    logo: ThemeLogo | None = Field(
        default=None, description="The logo the theme ships (`[logo]` in its file), SVG files beside it; none if not."
    )
    show_branding_bar: bool | None = Field(
        default=None, description="Show the expanded sidebar branding row. Omit to use the host default."
    )
    mark_beside_team_name: bool = Field(
        default=False,
        strict=True,
        description="Show the logo's square `mark` beside the team name in the sidebar. Nothing without a `mark`.",
    )
    variant: tuple[ThemeVariant, ...] = Field(
        default=(),
        max_length=MAX_VARIANTS,
        description="Colours that follow the time of day and the weather (`[[variant]]` in its file, ADR 0060).",
    )

    @model_validator(mode="after")
    def _readable(self) -> "Theme":
        """Refuse a theme whose text is hard to read, in either mode, as it is or in any variant (ADR 0060).

        Raises:
            ValueError: If text falls under 4.5:1 on a surface it sits on.
        """
        problems: list[str] = []
        for mode in ("light", "dark"):
            base: ThemeColours = getattr(self, mode)
            cases = [(mode, base)] + [
                (f"variant.{index}.{mode}", apply(base, variant.overrides(mode)))
                for index, variant in enumerate(self.variant)
            ]
            problems += [f"{where}: {problem}" for where, colours in cases for problem in contrast_problems(colours)]
        if problems:
            raise ValueError("text must stay readable: " + "; ".join(problems))
        return self

    def colours(self, mode: Literal["light", "dark"], signals: Signals) -> ThemeColours:
        """The colours of `mode` with the variant `signals` select applied."""
        index = variant_of(self.variant, signals)
        base: ThemeColours = getattr(self, mode)
        return base if index is None else apply(base, self.variant[index].overrides(mode))


# Keep published pickle and introspection paths.
font_stack_problem.__module__ = "heinzel.kernel.look._themes"
_font_stack.__module__ = "heinzel.kernel.look._themes"
_one_line.__module__ = "heinzel.kernel.look._themes"
_one_line_alt.__module__ = "heinzel.kernel.look._themes"
_weight_range.__module__ = "heinzel.kernel.look._themes"
ThemeFont.__module__ = "heinzel.kernel.look._themes"
ThemeLogo.__module__ = "heinzel.kernel.look._themes"
_stop.__module__ = "heinzel.kernel.look._themes"
ThemeBackdrop.__module__ = "heinzel.kernel.look._themes"
ThemeColours.__module__ = "heinzel.kernel.look._themes"
ThemeOverrides.__module__ = "heinzel.kernel.look._themes"
_words.__module__ = "heinzel.kernel.look._themes"
ThemeWhen.__module__ = "heinzel.kernel.look._themes"
ThemeVariant.__module__ = "heinzel.kernel.look._themes"
variant_of.__module__ = "heinzel.kernel.look._themes"
apply.__module__ = "heinzel.kernel.look._themes"
_channel.__module__ = "heinzel.kernel.look._themes"
_rgb.__module__ = "heinzel.kernel.look._themes"
_luminance.__module__ = "heinzel.kernel.look._themes"
contrast.__module__ = "heinzel.kernel.look._themes"
_blend.__module__ = "heinzel.kernel.look._themes"
_surfaces.__module__ = "heinzel.kernel.look._themes"
contrast_problems.__module__ = "heinzel.kernel.look._themes"
ThemeHeinzel.__module__ = "heinzel.kernel.look._themes"
Theme.__module__ = "heinzel.kernel.look._themes"


# Explicit internal exports support the historical kernel facades.
__all__ = [
    "COLOUR_TOKENS",
    "CSS_WIDE",
    "DEFAULT",
    "FAMILY",
    "FONT_FILE",
    "FONT_ROUTE",
    "HEX",
    "LENGTH",
    "LOGO_CSP",
    "LOGO_FILE",
    "LOGO_NAMES",
    "LOGO_ROUTE",
    "MAX_ALT",
    "MAX_BACKDROP_OPACITY",
    "MAX_FAMILY",
    "MAX_FONTS",
    "MAX_FONT_BYTES",
    "MAX_FONT_FILE",
    "MAX_FONT_STACK",
    "MAX_LOGO_BYTES",
    "MAX_NAME",
    "MAX_STOPS",
    "MAX_TITLE",
    "MAX_VARIANTS",
    "MIN_CONTRAST",
    "NAME",
    "SIGNED_LENGTH",
    "THEME_SUFFIX",
    "WEIGHT_MAX",
    "WEIGHT_MIN",
    "WOFF2_SIGNATURE",
    "_FAMILY",
    "_LENGTH_RULE",
    "_LOGO_PATH_RULE",
    "_MAGNITUDE",
    "_REFERENCES",
    "_RULES",
    "_SVG",
    "AfterValidator",
    "Annotated",
    "AvatarSlot",
    "BaseModel",
    "Colour",
    "ConfigDict",
    "Daypart",
    "Field",
    "FontStack",
    "Length",
    "Literal",
    "LogoFile",
    "Override",
    "Signals",
    "SignedLength",
    "Stop",
    "StringConstraints",
    "Theme",
    "ThemeBackdrop",
    "ThemeColours",
    "ThemeFont",
    "ThemeHeinzel",
    "ThemeLogo",
    "ThemeOverrides",
    "ThemeVariant",
    "ThemeWhen",
    "ValidationError",
    "Weather",
    "_blend",
    "_channel",
    "_font_stack",
    "_luminance",
    "_one_line",
    "_one_line_alt",
    "_rgb",
    "_stop",
    "_surfaces",
    "_weight_range",
    "_words",
    "apply",
    "cast",
    "contrast",
    "contrast_problems",
    "font_stack_problem",
    "model_validator",
    "os",
    "re",
    "stat",
    "variant_of",
]


# Reuse resident declarations when this owner is loaded during facade handover.

_resident = _sys.modules.get("heinzel.kernel.look._themes")
if _resident is not None:
    for _name in (
        "ThemeFont",
        "ThemeLogo",
        "ThemeBackdrop",
        "ThemeColours",
        "ThemeOverrides",
        "ThemeWhen",
        "ThemeVariant",
        "ThemeHeinzel",
        "Theme",
    ):
        if _name in vars(_resident):
            globals()[_name] = vars(_resident)[_name]
