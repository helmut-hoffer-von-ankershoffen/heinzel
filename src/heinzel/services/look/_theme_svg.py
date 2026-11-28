"""The SVG policy as the 0.9.58 path `heinzel.kernel.look._theme_svg` applies it, with its size limit (ADR 0044).

`svg_problem` keeps that path as its `__module__` and reads `MAX_LOGO_BYTES` here when it runs; the published facade
forwards a patch of its own `MAX_LOGO_BYTES` to it.
"""

from heinzel.services.look._themes import svg_problem_with_limit
from heinzel.spec._themes import MAX_LOGO_BYTES


def svg_problem(content: bytes) -> str | None:
    """Return the policy failure, preserving the published module's size-limit lookup."""
    return svg_problem_with_limit(content, MAX_LOGO_BYTES)


svg_problem.__module__ = "heinzel.kernel.look._theme_svg"

__all__ = ["MAX_LOGO_BYTES", "svg_problem"]
