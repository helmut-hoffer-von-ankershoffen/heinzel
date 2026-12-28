"""What is not switched on yet: deleting copies in other workspaces (ADR 0219)."""

import pytest

from heinzel import HeinzelError
from heinzel.modules.heinzel._between import Between
from heinzel.modules.heinzel._between_erased import Erasing

pytestmark = pytest.mark.unit


def test_hz_tells_no_other_workspace_what_was_deleted_and_deletes_no_copy(make_kernel):
    erasing = make_kernel(builtins=True).resolve(Between)._erased._erasing
    assert type(erasing) is Erasing
    assert not erasing.erased()
    with pytest.raises(HeinzelError, match="tried again"):
        erasing.erase_copies("Mini", ["n-0123456789"])
