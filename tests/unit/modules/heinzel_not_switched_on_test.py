"""What is not switched on yet: dreaming at night, and deleting copies in other workspaces (ADR 0219, 0223)."""

import subprocess
import sys

import pytest

from heinzel import HeinzelError
from heinzel.modules.heinzel._between import Between
from heinzel.modules.heinzel._between_erased import Erasing
from heinzel.testing import process_hang

pytestmark = pytest.mark.unit


def test_no_heinzel_dreams_by_itself():
    asked = (
        "import heinzel.modules.heinzel\n"
        "from heinzel.modules.heinzel._own_standing import standing_entry\n"
        "print(standing_entry('own-hz-dream'))"
    )
    said = subprocess.run(
        [sys.executable, "-c", asked], capture_output=True, text=True, check=True, timeout=process_hang()
    )
    assert said.stdout.strip() == "None"


def test_hz_tells_no_other_workspace_what_was_deleted_and_deletes_no_copy(make_kernel):
    erasing = make_kernel(builtins=True).resolve(Between)._erased._erasing
    assert type(erasing) is Erasing
    assert not erasing.erased()
    with pytest.raises(HeinzelError, match="tried again"):
        erasing.erase_copies("Mini", ["n-0123456789"])
