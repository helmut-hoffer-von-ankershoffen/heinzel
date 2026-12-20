"""One byte range of a plugin view's film (`heinzel.heads.web._ranges`)."""

import pytest

from heinzel.heads.web import _ranges
from heinzel.kernel.look._views import VIEW_FILMS

pytestmark = pytest.mark.unit


def test_the_head_serves_as_films_exactly_what_the_kernel_bounds_as_films():
    assert _ranges.FILMS == VIEW_FILMS


@pytest.mark.parametrize(
    ("header", "size", "expected"),
    [
        (None, 10, None),
        ("bytes=0-0", 10, (0, 0)),
        ("bytes=9-", 10, (9, 9)),
        ("bytes=10-", 10, False),
        ("bytes=-10", 10, (0, 9)),
        ("bytes=-0", 10, False),
        ("bytes=0-", 0, False),
        ("bytes=2-1", 10, None),
        ("bytes=0-1, 3-4", 10, None),
        ("BYTES=0-1", 10, None),
    ],
)
def test_the_range_parser(header, size, expected):
    assert _ranges.requested_range(header, size) == expected
