"""Compatibility entry for the bounded SVG and static-avatar policy (ADR 0044)."""

from heinzel.services.look._themes import (
    _REFERENCES,
    _SVG,
    _local,
    _svg_css_problem,
    _svg_element_problem,
    _svg_text_problem,
    _svg_tree_problem,
    require_static_avatar,
    svg_problem_with_limit,
)
from heinzel.spec._themes import MAX_LOGO_BYTES


def svg_problem(content: bytes) -> str | None:
    """Return the policy failure, preserving the published module's size-limit lookup."""
    return svg_problem_with_limit(content, MAX_LOGO_BYTES)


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
