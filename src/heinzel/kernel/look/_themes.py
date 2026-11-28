"""Historical theme facade and runtime registration owner (ADR 0044)."""

import hashlib
import sys
from dataclasses import dataclass

from heinzel.kernel._lets import Let
from heinzel.services.look import _themes as _theme_service
from heinzel.services.look._themes import (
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
    DEFAULT_LOGO,
    DEFAULT_THEME,
    ET,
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
    Path,
    SignedLength,
    Stop,
    StringConstraints,
    Theme,
    ThemeBackdrop,
    ThemeColours,
    ThemeFont,
    ThemeFonts,
    ThemeHeinzel,
    ThemeLogo,
    ThemeLogoFiles,
    ThemeOverrides,
    ThemeVariant,
    ThemeWhen,
    ValidationError,
    Weather,
    _blend,
    _channel,
    _font_stack,
    _local,
    _luminance,
    _one_line,
    _one_line_alt,
    _read_avatar,
    _read_regular,
    _rgb,
    _stop,
    _surfaces,
    _svg_css_problem,
    _svg_element_problem,
    _svg_text_problem,
    _svg_tree_problem,
    _weight_range,
    _words,
    apply,
    cast,
    contrast,
    contrast_problems,
    font_file,
    font_stack_problem,
    logo_file,
    model_validator,
    os,
    problems_of,
    re,
    read_font,
    read_logo,
    require_static_avatar,
    sourced_themes,
    stat,
    svg_problem,
    themes_in,
    tomllib,
    variant_of,
)
from heinzel.spec._themes import (
    WEIGHT_MAX,
    WEIGHT_MIN,
    AvatarSlot,
    Signals,
)


@dataclass(frozen=True, kw_only=True, slots=True)
class ThemeLet(Let):
    """A theme a module offers (`module.theme`), named after it; consumed by `system.theme`."""

    theme: Theme
    directory: Path | None = None
    """The directory of the theme's file, which its font files are relative to; None for a theme built in Python."""

    def __post_init__(self) -> None:
        """Check the theme again, so one built with `model_construct` can't skip the grammar, and its font files.

        Raises:
            ValueError: If the theme isn't valid, is called `default`, the let isn't named after it, a font file
                is missing, leaves the theme's directory, isn't a woff2 file or is larger than 2 MB, or a logo file
                doesn't pass the checks of `logo_file`.
        """
        try:
            theme = Theme.model_validate(self.theme.model_dump())
        except ValidationError as exc:
            msg = f"Theme {self.theme.name!r} isn't valid: {problems_of(exc)}"
            raise ValueError(msg) from exc
        if theme.name == DEFAULT:
            msg = f"No plugin can offer a theme named {DEFAULT!r}: that is the built-in one"
            raise ValueError(msg)
        if self.name != theme.name:
            msg = f"A theme let is named after its theme: {theme.name!r}, not {self.name!r}"
            raise ValueError(msg)
        if theme.fonts and self.directory is None:
            msg = f"Theme {theme.name!r} ships fonts, so it comes from a theme file: font files are relative to it"
            raise ValueError(msg)
        if theme.logo and self.directory is None:
            msg = f"Theme {theme.name!r} ships a logo, so it comes from a theme file: logo files are relative to it"
            raise ValueError(msg)
        for font in theme.fonts:
            font_file(self._directory(), font)
        if theme.logo:
            for file in theme.logo.files():
                logo_file(self._directory(), file)
        self._check_avatar_assets(theme)
        object.__setattr__(self, "theme", theme)

    def _check_avatar_assets(self, theme: Theme) -> None:
        if not theme.heinzel or not theme.heinzel.assets:
            return
        if self.directory is None:
            msg = f"Theme {theme.name!r} ships avatar layers, so it must come from a theme file"
            raise ValueError(msg)
        for file in theme.heinzel.assets.values():
            _read_avatar(self._directory(), file)

    def avatar(self, name: str) -> bytes:
        """The checked original SVG layer in a closed avatar slot.

        Raises:
            ValueError: If the slot is missing or its SVG no longer passes the logo-file checks.
        """
        assets = self.theme.heinzel.assets if self.theme.heinzel else {}
        file = next((file for slot, file in assets.items() if slot == name), None)
        if file is None:
            msg = f"Theme {self.theme.name!r} has no avatar layer {name!r}"
            raise ValueError(msg)
        try:
            return _read_avatar(self._directory(), file)
        except OSError as exc:
            msg = f"Theme {self.theme.name!r} avatar layer {name!r} changed while being read"
            raise ValueError(msg) from exc

    def avatar_urls(self) -> dict[str, str]:
        """Safe content-versioned URLs for available avatar layers; absent or changed files use the core drawing."""
        urls: dict[str, str] = {}
        for slot in self.theme.heinzel.assets if self.theme.heinzel else ():
            try:
                version = hashlib.sha256(self.avatar(slot)).hexdigest()[:16]
            except ValueError:
                continue
            urls[slot] = f"{LOGO_ROUTE}/{self.theme.name}/heinzel-{slot}.svg?v={version}"
        return urls

    def logos(self) -> "ThemeLogoFiles | None":
        """The theme's logo files, to read and serve; None if it ships no logo."""
        if self.theme.logo is None or self.directory is None:
            return None
        return ThemeLogoFiles(theme=self.theme.name, logo=self.theme.logo, directory=self.directory)

    def _directory(self) -> Path:
        if self.directory is None:
            msg = f"Theme {self.theme.name!r} ships no fonts"
            raise ValueError(msg)
        return self.directory

    def _font(self, index: int) -> ThemeFont:
        if not 0 <= index < len(self.theme.fonts):
            msg = f"Theme {self.theme.name!r} has no font {index}"
            raise ValueError(msg)
        return self.theme.fonts[index]

    def font(self, index: int) -> bytes:
        """The content of font `index`, checked again as it is read.

        Raises:
            ValueError: If there is no such font, or its file no longer passes the checks of `font_file`.
        """
        return read_font(self._directory(), self._font(index))

    def font_url(self, index: int) -> str:
        """Where the web head serves font `index`, with a version of its content, so a changed font is a new URL.

        Raises:
            ValueError: If there is no such font, or its file no longer passes the checks of `read_font`.
        """
        version = hashlib.sha256(self.font(index)).hexdigest()[:16]
        return f"{FONT_ROUTE}/{self.theme.name}/{index}.woff2?v={version}"


def read_regular_file(path: Path, limit: int, where: str) -> bytes:
    """Read through the historical reader patchpoint."""
    return _read_regular(path, limit, where)


_theme_service.initialize_asset_source(cast(_theme_service.ThemeAssetSource, sys.modules[__name__]))


# Explicit historical re-exports.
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
    "Let",
    "Literal",
    "LogoFile",
    "Override",
    "Path",
    "Signals",
    "SignedLength",
    "Stop",
    "StringConstraints",
    "Theme",
    "ThemeBackdrop",
    "ThemeColours",
    "ThemeFont",
    "ThemeFonts",
    "ThemeHeinzel",
    "ThemeLet",
    "ThemeLogo",
    "ThemeLogoFiles",
    "ThemeOverrides",
    "ThemeVariant",
    "ThemeWhen",
    "ValidationError",
    "Weather",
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
    "read_regular_file",
    "require_static_avatar",
    "sourced_themes",
    "stat",
    "svg_problem",
    "sys",
    "themes_in",
    "tomllib",
    "variant_of",
]
