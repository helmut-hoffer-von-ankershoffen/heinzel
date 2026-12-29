"""What is not switched on yet: dreaming at night (ADR 0223)."""

import subprocess
import sys

import pytest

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
