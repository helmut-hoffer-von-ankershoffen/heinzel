"""The address in a requirement, however it is spelled and wherever the releases are served."""

import pytest

from heinzel.services.install import _chosen_wheel, _receipt_pins

pytestmark = pytest.mark.unit
WHEEL = "v2.0.0/heinzel-2.0.0-py3-none-any.whl"


@pytest.mark.parametrize("spelling", ["{}", "heinzel @ {}", "heinzel@{}", "heinzel[all] @{}", "heinzel @ {}#sha256=ab"])
@pytest.mark.parametrize("server", [None, "http://127.0.0.1:62649/"])
def test_a_release_wheel_is_recognised(monkeypatch, spelling, server):
    """The tests with a real uv serve releases over plain http; a pattern for https alone found none of them there."""
    if server is not None:
        monkeypatch.setattr(_receipt_pins, "RELEASE_WHEEL_PREFIX", f"{server}v")
    url = (server or _receipt_pins.RELEASE_WHEEL_PREFIX.removesuffix("v")) + WHEEL
    assert _chosen_wheel.release_wheel(spelling.format(url)) == url


@pytest.mark.parametrize(
    "source",
    ["heinzel", "heinzel==2.0.0", "heinzel @ file:///tmp/heinzel.whl", "heinzel @ git+https://github.com/o/r@v1"],
)
def test_any_other_source_is_no_release_wheel(source):
    assert _chosen_wheel.release_wheel(source) is None
