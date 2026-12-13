"""Theme parsing and bounded asset validation (ADR 0044)."""

import hashlib
import sys
import tomllib
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from heinzel.services.look._assets import read_regular as _read_regular
from heinzel.spec._themes import (
    _FAMILY,
    _LENGTH_RULE,
    _LOGO_PATH_RULE,
    _MAGNITUDE,
    _REFERENCES,
    _RULES,
    _SVG,
    COLOUR_TOKENS,
    CSS_WIDE,
    DEFAULT,
    FAMILY,
    FONT_FILE,
    FONT_ROUTE,
    HEX,
    LENGTH,
    LOGO_CSP,
    LOGO_FILE,
    LOGO_NAMES,
    LOGO_ROUTE,
    MAX_ALT,
    MAX_BACKDROP_OPACITY,
    MAX_FAMILY,
    MAX_FONT_BYTES,
    MAX_FONT_FILE,
    MAX_FONT_STACK,
    MAX_FONTS,
    MAX_LOGO_BYTES,
    MAX_NAME,
    MAX_STOPS,
    MAX_TITLE,
    MAX_VARIANTS,
    MIN_CONTRAST,
    NAME,
    SIGNED_LENGTH,
    THEME_SUFFIX,
    WOFF2_SIGNATURE,
    AfterValidator,
    Annotated,
    BaseModel,
    Colour,
    ConfigDict,
    Daypart,
    Field,
    FontStack,
    Length,
    Literal,
    LogoFile,
    Override,
    SignedLength,
    Stop,
    StringConstraints,
    Theme,
    ThemeBackdrop,
    ThemeColours,
    ThemeFont,
    ThemeHeinzel,
    ThemeLogo,
    ThemeOverrides,
    ThemeVariant,
    ThemeWhen,
    ValidationError,
    Weather,
    _blend,
    _channel,
    _font_stack,
    _luminance,
    _one_line,
    _one_line_alt,
    _rgb,
    _stop,
    _surfaces,
    _weight_range,
    _words,
    apply,
    cast,
    contrast,
    contrast_problems,
    font_stack_problem,
    model_validator,
    os,
    re,
    stat,
    variant_of,
)


class ThemeAssetSource(Protocol):
    """Dynamic values and patchpoints supplied by the historical theme owner."""

    MAX_FONT_BYTES: int
    MAX_LOGO_BYTES: int

    def font_file(self, directory: Path, font: ThemeFont) -> Path: ...
    def logo_file(self, directory: Path, file: str) -> Path: ...
    def read_regular_file(self, path: Path, limit: int, where: str) -> bytes: ...
    def svg_problem(self, content: bytes) -> str | None: ...
    def read_logo(self, directory: Path, file: str) -> bytes: ...


@dataclass
class _AssetSourceState:
    source: ThemeAssetSource


_asset_source = _AssetSourceState(cast(ThemeAssetSource, sys.modules[__name__]))


def initialize_asset_source(source: ThemeAssetSource) -> None:
    """Bind the historical facade as the owner of mutable limits and reader hooks."""
    _asset_source.source = source


def font_file(directory: Path, font: ThemeFont) -> Path:
    """The resolved path of `font` in `directory`, after checking it is a woff2 file of at most 2 MB inside it.

    Symlinks are resolved before the check, so one pointing out of the theme's directory is refused.

    Raises:
        ValueError: If the file is missing, leads out of the directory, isn't a woff2 file or is too large.
    """
    where = f"Font file {font.file!r} of {directory}"
    try:
        root = directory.resolve(strict=True)
        path = (root / font.file).resolve(strict=True)
    except OSError as exc:
        msg = f"{where} doesn't exist; its path is relative to the theme file's directory"
        raise ValueError(msg) from exc
    if not path.is_relative_to(root):
        msg = f"{where} leads out of the theme's directory; keep font files beside the theme file"
        raise ValueError(msg)
    if not path.is_file():
        msg = f"{where} isn't a file"
        raise ValueError(msg)
    if path.stat().st_size > _asset_source.source.MAX_FONT_BYTES:
        msg = f"{where} is larger than {_asset_source.source.MAX_FONT_BYTES // 1024 // 1024} MB; subset the font"
        raise ValueError(msg)
    with path.open("rb") as handle:
        if handle.read(len(WOFF2_SIGNATURE)) != WOFF2_SIGNATURE:
            msg = f"{where} isn't a woff2 file; convert it, e.g. with woff2_compress"
            raise ValueError(msg)
    return path


def read_font(directory: Path, font: ThemeFont) -> bytes:
    """The content of `font`, checked by `font_file` and again on the bytes read, so a file swapped meanwhile is caught.

    Raises:
        ValueError: If the file doesn't pass the checks of `font_file`, can't be read, or changed meanwhile.
    """
    path = _asset_source.source.font_file(directory, font)
    content = _asset_source.source.read_regular_file(
        path, _asset_source.source.MAX_FONT_BYTES, f"Font file {font.file!r} of {directory}"
    )
    if len(content) > _asset_source.source.MAX_FONT_BYTES or not content.startswith(WOFF2_SIGNATURE):
        msg = f"Font file {font.file!r} of {directory} changed into something that isn't a woff2 file of up to 2 MB"
        raise ValueError(msg)
    return content


def _local(name: str) -> str:
    """An XML name without its `{namespace}`, lowercase."""
    return name.rpartition("}")[2].lower()


def _svg_text_problem(text: str) -> str | None:
    """Why the text of an SVG file could run or load something, or None; checked before it is parsed."""
    lowered = text.lower()
    for marker, problem in (
        ("<!doctype", "declares a DOCTYPE; entities aren't allowed"),
        ("<!entity", "declares an entity; entities aren't allowed"),
        ("<script", "holds a <script>"),
        ("<foreignobject", "holds a <foreignObject>"),
        ("xml-stylesheet", "links a stylesheet"),
        ("@import", "imports a stylesheet"),
        ("image-set(", "loads an image (image-set)"),
    ):
        if marker in lowered:
            return problem
    for match in re.finditer(r"url\(\s*['\"]?\s*(.?)", lowered):
        if match.group(1) != "#":
            return "refers to something outside itself (url(...)); only url(#id) is allowed"
    return None


def _svg_element_problem(element: ET.Element) -> str | None:
    """Why one element of an SVG file could run or load something, or None."""
    tag = _local(element.tag)
    if tag in {"script", "foreignobject"}:
        return f"holds a <{tag}>"
    for name, value in element.attrib.items():
        attribute = _local(name)
        if attribute.startswith("on"):
            return f"has an event handler ({attribute}=)"
        if attribute in _REFERENCES and not value.strip().startswith("#"):
            return f"refers to something outside itself ({attribute}={value[:40]!r}); only #id is allowed"
        if tag in {"set", "animate"} and attribute == "attributename":
            target = value.strip().lower().rpartition(":")[2]
            if target in _REFERENCES or target.startswith("on"):
                return f"animates {target}, which could point outside the file"
    return _svg_css_problem(tag, element)


_CSS_ATTRIBUTES = frozenset(
    [
        "style",
        "fill",
        "stroke",
        "filter",
        "mask",
        "clip-path",
        "marker",
        "marker-start",
        "marker-mid",
        "marker-end",
        "cursor",
        "color-profile",
        "from",
        "to",
        "by",
        "values",
    ]
)
"""Attributes a browser reads as CSS, or animates into one: an escape there could spell a `url(...)`."""


def _svg_css_problem(tag: str, element: ET.Element) -> str | None:
    """Why the decoded text and style of one element could load something, or None."""
    if any("\\" in value for name, value in element.attrib.items() if _local(name) in _CSS_ATTRIBUTES):
        return "escapes characters in a style or presentation attribute (\\), which could hide a url(...)"
    sheets: list[str] = []
    if tag == "style":
        # A child element splits the sheet's text: the browser joins the style's own text nodes, `u<g/>rl(` to `url(`.
        own = (element.text or "") + "".join(child.tail or "" for child in element)
        sheets = [own, "".join(element.itertext())]
    if any("\\" in sheet for sheet in sheets):
        return "escapes characters in a <style> (\\), which could hide a url(...)"
    # Character references are decoded by now: `&#117;rl(` is `url(` here, so the text checks run again.
    decoded = [*sheets, element.text, element.tail, *element.attrib.values()]
    return next((problem for text in decoded if text and (problem := _svg_text_problem(text))), None)


def svg_problem(content: bytes) -> str | None:
    """Why `content` isn't a safe SVG logo, or None.

    A logo is UTF-8 XML of at most 200 KB whose root is `<svg>`, without a DOCTYPE or entities, a `<script>`, a
    `<foreignObject>`, an event-handler attribute (`on...=`), or a reference (`href`, `xlink:href`, `src`, `url(...)`)
    to anything but an element of the same file (`#id`): no external file, no `data:` URI.
    """
    return svg_problem_with_limit(content, _asset_source.source.MAX_LOGO_BYTES)


def svg_problem_with_limit(content: bytes, limit: int) -> str | None:
    """Check bytes against the active facade's size limit and the shared SVG policy."""
    if len(content) > limit:
        return f"is larger than {limit // 1024} KB; simplify it, e.g. with svgo"
    try:
        text = content.decode("utf-8")
    except UnicodeDecodeError:
        return "isn't UTF-8 text"
    if "\0" in text:  # UTF-16 decodes as UTF-8 text full of NULs, which hides every marker the checks look for
        return "holds a NUL byte; save it as UTF-8"
    return _svg_text_problem(text) or _svg_tree_problem(content)


def _svg_tree_problem(content: bytes) -> str | None:
    """Why the parsed elements of an SVG file aren't a safe logo, or None; its text passed `_svg_text_problem`."""
    try:
        root = ET.fromstring(content)  # noqa: S314 - DOCTYPE and entities are refused before: nothing expands
    except (ET.ParseError, LookupError, ValueError) as exc:  # the last two: an encoding the parser doesn't have
        return f"isn't well-formed XML: {exc}"
    if root.tag not in {"svg", f"{_SVG}svg"}:
        return "isn't an SVG image: its root element isn't <svg>"
    return next((problem for element in root.iter() if (problem := _svg_element_problem(element))), None)


def logo_file(directory: Path, file: str) -> Path:
    """The resolved path of logo `file` in `directory`, after checking it is a safe SVG file of at most 200 KB in it.

    Symlinks are resolved before the check, so one pointing out of the theme's directory is refused.

    Raises:
        ValueError: If the file is missing, leads out of the directory, isn't a file, or isn't a safe SVG logo.
    """
    where = f"Logo file {file!r} of {directory}"
    if not re.fullmatch(LOGO_FILE, file):
        msg = f"{where} isn't {_LOGO_PATH_RULE}logo/light.svg"
        raise ValueError(msg)
    try:
        root = directory.resolve(strict=True)
        path = (root / file).resolve(strict=True)
    except OSError as exc:
        msg = f"{where} doesn't exist; its path is relative to the theme file's directory"
        raise ValueError(msg) from exc
    if not path.is_relative_to(root):
        msg = f"{where} leads out of the theme's directory; keep logo files beside the theme file"
        raise ValueError(msg)
    if not path.is_file():
        msg = f"{where} isn't a file"
        raise ValueError(msg)
    if path.stat().st_size > _asset_source.source.MAX_LOGO_BYTES:
        msg = f"{where} is larger than {_asset_source.source.MAX_LOGO_BYTES // 1024} KB; simplify it, e.g. with svgo"
        raise ValueError(msg)
    if problem := _asset_source.source.svg_problem(path.read_bytes()):
        msg = f"{where} {problem}"
        raise ValueError(msg)
    return path


def read_logo(directory: Path, file: str) -> bytes:
    """The content of logo `file`, checked by `logo_file` and again on the bytes read, so a file swapped is caught.

    Raises:
        ValueError: If the file doesn't pass the checks of `logo_file`, can't be read, or changed meanwhile.
    """
    path = _asset_source.source.logo_file(directory, file)
    where = f"Logo file {file!r} of {directory}"
    content = _asset_source.source.read_regular_file(path, _asset_source.source.MAX_LOGO_BYTES, where)
    if problem := _asset_source.source.svg_problem(content):
        msg = f"{where} changed and now {problem}"
        raise ValueError(msg)
    return content


def _read_avatar(directory: Path, file: str) -> bytes:
    """Checked static SVG bytes; CSS and SMIL cannot bypass the host's reduced-motion policy.

    Raises:
        ValueError: If the image fails the logo checks or includes styling/animation instructions.
    """
    content = _asset_source.source.read_logo(directory, file)
    require_static_avatar(content, file)
    return content


def require_static_avatar(content: bytes, file: str) -> None:
    """Reject animation and stylesheet features in a validated avatar.

    Raises:
        ValueError: If the artwork uses animation or stylesheet features.
    """
    root = ET.fromstring(content)  # noqa: S314 - read_logo already refused DOCTYPE/entities and checked XML
    for element in root.iter():
        tag = _local(element.tag)
        if tag.startswith("animate") or tag in {"set", "discard", "style"}:
            msg = f"Avatar file {file!r} must be static SVG without animation or stylesheets"
            raise ValueError(msg)
        if any(_local(name) == "style" for name in element.attrib):
            msg = f"Avatar file {file!r} must use SVG presentation attributes instead of inline styles"
            raise ValueError(msg)


@dataclass(frozen=True, kw_only=True, slots=True)
class ThemeLogoFiles:
    """The logo files of one theme where they are on disk: what the web head serves at `LOGO_ROUTE`."""

    theme: str
    """The theme's name, as in the URL."""
    logo: ThemeLogo
    directory: Path
    """The directory the logo's files are relative to."""

    def content(self, name: str) -> bytes:
        """The content of logo `name` (`light`, `dark` falling back to `light`, or `mark`), checked as it is read.

        Raises:
            ValueError: If the theme has no such logo, or its file doesn't pass the checks of `read_logo`.
        """
        file = self.logo.file(name)
        if file is None:
            msg = f"Theme {self.theme!r} has no {name!r} logo"
            raise ValueError(msg)
        return _asset_source.source.read_logo(self.directory, file)

    def url(self, name: str) -> str:
        """Where the web head serves logo `name`, with a version of its content, so a changed logo is a new URL.

        Raises:
            ValueError: If the theme has no such logo, or its file doesn't pass the checks of `read_logo`.
        """
        version = hashlib.sha256(self.content(name)).hexdigest()[:16]
        return f"{LOGO_ROUTE}/{self.theme}/{name}.svg?v={version}"


class ThemeFonts:
    """The font files and logos of the available themes, by theme name; provided by `system.theme` (ADR 0044).

    The web head serves them at `FONT_ROUTE` and `LOGO_ROUTE`; the kernel declares the interface, so the head needn't
    know the module.
    """

    def font(self, theme: str, index: int) -> bytes | None:
        """The content of font `index` of the available theme `theme`, or None if there is no such font."""
        raise NotImplementedError

    def logo(self, theme: str, name: str) -> bytes | None:
        """Checked logo or `heinzel-<slot>` avatar-layer bytes from an available theme, or None if absent."""
        raise NotImplementedError


def problems_of(exc: ValidationError) -> str:
    """Each problem of a theme as `field: rule`, in words a person editing a theme file reads."""
    problems: list[str] = []
    for error in exc.errors():
        where = ".".join(map(str, error["loc"])) or "theme"
        field = str(error["loc"][-1]) if error["loc"] else ""
        if error["type"] == "string_pattern_mismatch":
            rule = _RULES["string_pattern_mismatch"].get(field, "a hex colour, #rgb or #rrggbb, e.g. #0f766e")
        else:
            rule = error["msg"].removeprefix("Value error, ")
        problems.append(f"{where}: {rule}")
    return "; ".join(problems)


def themes_in(source: Path | Theme) -> tuple[Theme, ...]:
    """The themes of `source`: a `Theme`, a `*.toml` file of one, or a directory of them, read now.

    Raises:
        ValueError: If a file isn't a valid theme, or a directory holds none.
        OSError: If a file can't be read.
    """
    return tuple(theme for theme, _ in sourced_themes(source))


def sourced_themes(source: Path | Theme) -> tuple[tuple[Theme, Path | None], ...]:
    """Each theme of `source` with the directory of its file, which its font files are relative to.

    Raises:
        ValueError: If a file isn't a valid theme, or a directory holds none.
        OSError: If a file can't be read.
    """
    if isinstance(source, Theme):
        return ((source, None),)
    files = sorted(source.glob(f"*{THEME_SUFFIX}")) if source.is_dir() else [source]
    if not files:
        msg = f"{source} holds no theme files (*{THEME_SUFFIX})"
        raise ValueError(msg)
    themes: list[tuple[Theme, Path | None]] = []
    for file in files:
        if file.suffix != THEME_SUFFIX:
            msg = f"Theme file {file} must end in {THEME_SUFFIX}"
            raise ValueError(msg)
        try:
            themes.append((Theme.model_validate(tomllib.loads(file.read_text(encoding="utf-8"))), file.parent))
        except tomllib.TOMLDecodeError as exc:
            msg = f"Theme file {file} isn't valid TOML: {exc}"
            raise ValueError(msg) from exc
        except ValidationError as exc:
            msg = f"Theme file {file} isn't a valid theme: {problems_of(exc)}"
            raise ValueError(msg) from exc
    return tuple(themes)


# Keep already resident service classes during a source-to-facade handover.
_resident = sys.modules.get("heinzel.kernel.look._themes")
if _resident is not None:
    for _name in ("ThemeFonts", "ThemeLogoFiles"):
        if _name in vars(_resident):
            globals()[_name] = vars(_resident)[_name]


DEFAULT_THEME = Theme(
    name=DEFAULT,
    title="Default",
    # The web app's own palette, paper and deep green with a clay primary; design/tokens.json is its source.
    light=ThemeColours(
        background="#faf8f3",
        foreground="#263b32",
        muted="#eee8db",
        muted_foreground="#56675e",
        card="#fffdf8",
        border="#d8ddd3",
        primary="#a64028",
        primary_foreground="#fffdf8",
        accent="#eee8db",
        ok="#1f7444",
        warn="#8a5c00",
        bad="#b4372d",
        ring="#a64028",
        sidebar="#f3efe4",
        input="#fffdf8",
        popover="#fffdf8",
        accent_foreground="#263b32",
        icon="#4a5b52",
    ),
    dark=ThemeColours(
        background="#18231e",
        foreground="#e9ede5",
        muted="#2b3b31",
        muted_foreground="#b4c3b5",
        card="#213128",
        border="#405347",
        primary="#ffb398",
        primary_foreground="#18231e",
        accent="#34463b",
        ok="#7cc39a",
        warn="#e0b45f",
        bad="#e5806f",
        ring="#ffb398",
        sidebar="#1e2b25",
        input="#2b3b31",
        popover="#2b3b31",
        accent_foreground="#e9ede5",
        icon="#b4c3b5",
    ),
    font_sans='ui-sans-serif, system-ui, -apple-system, "Segoe UI", sans-serif',
    font_mono='ui-monospace, "SF Mono", Menlo, monospace',
    radius="0.75rem",
    radius_control="0.5rem",
    border_width="1px",
    font_size="15px",
    font_size_small="13px",
    icon_size="18px",
    row_height="36px",
    heading_weight=600,
    heading_tracking="0",
    spacing="0.25rem",
)
"""The built-in theme: always available, the one in effect until the person picks another.

It names no logo, so a plugin can copy it (`DEFAULT_THEME.model_dump() | {...}`) for a theme of its own; its logo is
`DEFAULT_LOGO`, shipped inside the package.
"""

# Keep published pickle and introspection paths.
ThemeFonts.__module__ = "heinzel.kernel.look._themes"
problems_of.__module__ = "heinzel.kernel.look._themes"
themes_in.__module__ = "heinzel.kernel.look._themes"
sourced_themes.__module__ = "heinzel.kernel.look._themes"

DEFAULT_LOGO = ThemeLogoFiles(
    theme=DEFAULT,
    logo=ThemeLogo(
        light="logo/wordmark-light.svg",
        dark="logo/wordmark-dark.svg",
        mark="logo/mark.svg",
        alt="Heinzelmännchen",
        height="24px",
    ),
    directory=Path(__file__).parents[2] / "kernel" / "assets" / "theme",
)
"""The built-in theme's logo: the Heinzelmännchen mark and wordmark, package data of the kernel."""


font_file.__module__ = "heinzel.kernel.look._themes"
read_font.__module__ = "heinzel.kernel.look._themes"
_local.__module__ = "heinzel.kernel.look._themes"
_svg_text_problem.__module__ = "heinzel.kernel.look._themes"
_svg_element_problem.__module__ = "heinzel.kernel.look._themes"
_svg_css_problem.__module__ = "heinzel.kernel.look._themes"
svg_problem.__module__ = "heinzel.kernel.look._themes"
_svg_tree_problem.__module__ = "heinzel.kernel.look._themes"
logo_file.__module__ = "heinzel.kernel.look._themes"
read_logo.__module__ = "heinzel.kernel.look._themes"
_read_avatar.__module__ = "heinzel.kernel.look._themes"
ThemeLogoFiles.__module__ = "heinzel.kernel.look._themes"


# Explicit internal exports support the historical kernel facades.
__all__ = [
    "COLOUR_TOKENS",
    "CSS_WIDE",
    "DEFAULT",
    "DEFAULT_LOGO",
    "DEFAULT_THEME",
    "ET",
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
    "Path",
    "Protocol",
    "SignedLength",
    "Stop",
    "StringConstraints",
    "Theme",
    "ThemeAssetSource",
    "ThemeBackdrop",
    "ThemeColours",
    "ThemeFont",
    "ThemeFonts",
    "ThemeHeinzel",
    "ThemeLogo",
    "ThemeLogoFiles",
    "ThemeOverrides",
    "ThemeVariant",
    "ThemeWhen",
    "ValidationError",
    "Weather",
    "_asset_source",
    "_blend",
    "_channel",
    "_font_stack",
    "_local",
    "_luminance",
    "_one_line",
    "_one_line_alt",
    "_read_avatar",
    "_read_regular",
    "_rgb",
    "_stop",
    "_surfaces",
    "_svg_css_problem",
    "_svg_element_problem",
    "_svg_text_problem",
    "_svg_tree_problem",
    "_weight_range",
    "_words",
    "apply",
    "cast",
    "contrast",
    "contrast_problems",
    "dataclass",
    "font_file",
    "font_stack_problem",
    "hashlib",
    "logo_file",
    "model_validator",
    "os",
    "problems_of",
    "re",
    "read_font",
    "read_logo",
    "sourced_themes",
    "stat",
    "svg_problem",
    "sys",
    "themes_in",
    "tomllib",
    "variant_of",
]


def read_regular_file(path: Path, limit: int, where: str) -> bytes:
    """Read through the historical reader patchpoint."""
    return _read_regular(path, limit, where)


read_regular_file.__module__ = "heinzel.kernel.look._themes"
