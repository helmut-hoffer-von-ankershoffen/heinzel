"""A folder that is a disk of its own, below the home folder, can be given like any other (ADR 0214).

A mounted disk image or network folder has another number in the list of the folder above than what stands there says.
"""

import subprocess
import sys
from pathlib import Path

import pytest

from heinzel.modules.heinzel._thing_folder import GivenFolder, to_give
from heinzel.testing import process_hang

pytestmark = [
    pytest.mark.unit,
    pytest.mark.macos_specific,
    pytest.mark.skipif(sys.platform != "darwin", reason="mounts a disk image as a Mac does"),
]


@pytest.fixture
def disk(tmp_path):
    """A small disk of its own, mounted in the home folder."""
    place = Path.home().resolve() / "disk"
    place.mkdir()
    image = tmp_path / "small.dmg"
    how = ["-size", "8m", "-fs", "APFS", "-volname", "small"]
    subprocess.run(["/usr/bin/hdiutil", "create", *how, image], check=True, timeout=process_hang())
    mount = ["/usr/bin/hdiutil", "attach", image, "-nobrowse", "-mountpoint", place]
    subprocess.run(mount, check=True, timeout=process_hang())
    try:
        yield place
    finally:
        subprocess.run(["/usr/bin/hdiutil", "detach", place], check=True, timeout=process_hang())


def test_a_folder_on_a_disk_of_its_own_can_be_given(disk):
    (disk / "shop").mkdir()
    (disk / "shop" / "AGENTS.md").write_text("Use tabs.")
    assert to_give(str(disk)).path == str(disk)
    assert to_give(str(disk / "shop")).path == str(disk / "shop")
    home = GivenFolder(str(Path.home().resolve()))
    assert home.written("disk/shop/AGENTS.md") == "disk/shop/AGENTS.md"
    assert home.written("DISK/Shop/agents.md") == "disk/shop/AGENTS.md"  # the names as the disk writes them
