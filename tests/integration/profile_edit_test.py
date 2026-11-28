"""Profile settings survive a new web app and kernel reading the isolated user's files."""

import pytest

from heinzel import Config
from heinzel.testing.heads import operate

pytestmark = pytest.mark.integration


@pytest.mark.parametrize("initial", [None, "mira"])
def test_edit_profile_and_read_from_new_backend(make_kernel, tmp_path, initial):
    def backend():
        return make_kernel(builtins=True, config=Config.load(tmp_path))

    if initial is not None:
        seeded = operate("web", backend(), "system.config.set", key="org.handle", value=initial, scope="user")
        assert seeded.status == 200, seeded.detail
    kernel = backend()
    shown = operate("web", kernel, "org.show")
    assert isinstance(shown.payload, dict), shown.detail
    assert shown.payload["handle"] == initial
    saved = operate("web", kernel, "system.config.set", key="org.handle", value="mira-two", scope="user")
    assert saved.status == 200, saved.detail
    shown = operate("web", backend(), "org.show")
    assert shown.status == 200, shown.detail
    assert isinstance(shown.payload, dict), shown.detail
    assert shown.payload["handle"] == "mira-two"
