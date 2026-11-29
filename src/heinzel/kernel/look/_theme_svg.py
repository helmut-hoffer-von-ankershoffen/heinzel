"""Compatibility entry for the bounded SVG and static-avatar policy (ADR 0044)."""

from heinzel.services.look import _theme_svg as _svg
from heinzel.services.look._themes import (
    _REFERENCES,
    _SVG,
    _local,
    _svg_css_problem,
    _svg_element_problem,
    _svg_text_problem,
    _svg_tree_problem,
    require_static_avatar,
)
from heinzel.spec._published import PatchPoints, keep_patch_points
from heinzel.spec._themes import MAX_LOGO_BYTES

svg_problem = _svg.svg_problem

# The size limit `svg_problem` reads when it runs, so a patch here reaches the leaf that reads it.
_PATCH_POINTS: PatchPoints = {"MAX_LOGO_BYTES": ((_svg, "MAX_LOGO_BYTES"),)}

__all__ = [
    "MAX_LOGO_BYTES",
    "_REFERENCES",
    "_SVG",
    "_local",
    "_svg_css_problem",
    "_svg_element_problem",
    "_svg_text_problem",
    "_svg_tree_problem",
    "require_static_avatar",
    "svg_problem",
]

keep_patch_points(__name__)
