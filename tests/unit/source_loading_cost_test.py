"""A captured provider is read and parsed once per start, and again only when its files changed."""

import ast
import os
import sys

import pytest

from heinzel.kernel import Origin
from heinzel.kernel._errors import HeinzelError
from heinzel.kernel._source_loading import ReviewedSource, SourceDiscovery
from heinzel.services.core import _source_snapshot as snapshots
from heinzel.services.core._source_snapshot import SourceSnapshot
from tests._source_distribution_fixture import installed_entry

pytestmark = pytest.mark.unit

MODULES = 12


@pytest.fixture
def reads(monkeypatch):
    """The files whose bytes were read, in order."""
    seen = []
    read = snapshots.read_source

    def counted(path):
        seen.append(path.name)
        return read(path)

    monkeypatch.setattr(snapshots, "read_source", counted)
    return seen


@pytest.fixture
def settled(monkeypatch):
    """Treat files as written long ago, as those of an installed plugin are."""
    monkeypatch.setattr(snapshots, "_SETTLED_NS", 0)


def _package(tmp_path, name):
    root = tmp_path / name
    root.mkdir()
    imports = "".join(f"from . import part{number}\n" for number in range(MODULES))
    (root / "__init__.py").write_text(f"from heinzel.kernel import Module\n{imports}module = Module('cost', 'cost')\n")
    for number in range(MODULES):
        (root / f"part{number}.py").write_text(f"import json\nvalue = {number}\n")
    return root


def test_snapshots_a_captured_plugin_reads_and_parses_each_file_once(tmp_path, monkeypatch, reads, settled):
    root = _package(tmp_path, "cost_fixture")
    entry = installed_entry(root, "cost", root.name)
    monkeypatch.syspath_prepend(str(tmp_path))
    parsed = []
    parse = ast.parse
    monkeypatch.setattr(ast, "parse", lambda *args, **kwargs: parsed.append(1) or parse(*args, **kwargs))
    sources = SourceDiscovery({entry.name: ReviewedSource(root.name, root, frozenset({"heinzel"}))})
    origin = Origin(distribution=entry.dist.name, version=entry.dist.version, builtin=False)
    try:
        captured = sources.try_capture(entry, origin)
        assert captured is not None
        assert sys.modules[f"{root.name}.part3"].value == 3
        assert sorted(reads) == sorted(["__init__.py", *(f"part{number}.py" for number in range(MODULES))])
        assert len(parsed) == MODULES + 1
        captured.finder.snapshot.verify()
        assert len(reads) == MODULES + 1
    finally:
        for name in [name for name in sys.modules if name.partition(".")[0] == root.name]:
            loader = sys.modules.pop(name).__spec__.loader
            if loader in sys.meta_path:
                sys.meta_path.remove(loader)


def _same_size_and_time(root):
    path = root / "part1.py"
    before = path.stat()
    path.write_text("import json\nvalue = 9\n")
    os.utime(path, ns=(before.st_atime_ns, before.st_mtime_ns))
    assert (path.stat().st_size, path.stat().st_mtime_ns) == (before.st_size, before.st_mtime_ns)


def _replaced(root):
    path, other = root / "part1.py", root.parent / "other.py"
    before = path.stat()
    other.write_text("import json\nvalue = 9\n")
    os.utime(other, ns=(before.st_atime_ns, before.st_mtime_ns))
    other.replace(path)


@pytest.mark.parametrize(
    "change",
    [
        _same_size_and_time,
        _replaced,
        lambda root: (root / "part1.py").unlink(),
        lambda root: (root / "added.txt").write_text("new"),
        lambda root: (root / "part1.py").rename(root / "part99.py"),
        lambda root: (root / "link.py").symlink_to(root / "part1.py"),
        lambda root: (root / "linked").symlink_to(root.parent, target_is_directory=True),
        lambda root: (root / "native.so").write_bytes(b"x"),
    ],
    ids=["same-size-and-time", "replaced", "removed", "added", "renamed", "link", "linked-folder", "native"],
)
def test_every_change_of_a_settled_package_is_refused(tmp_path, settled, change):
    root = _package(tmp_path, "changed_fixture")
    snapshot = SourceSnapshot.capture(root)
    snapshot.verify()
    change(root)
    with pytest.raises(HeinzelError):
        snapshot.verify()


def test_a_file_written_just_now_is_read_again_until_its_time_is_conclusive(tmp_path, monkeypatch, reads):
    root = _package(tmp_path, "fresh_fixture")
    monkeypatch.setattr(snapshots, "_SETTLED_NS", 3_600 * 10**9)
    snapshot = SourceSnapshot.capture(root)
    reads.clear()
    snapshot.verify()
    assert len(reads) == MODULES + 1
    monkeypatch.setattr(snapshots, "_SETTLED_NS", 0)
    snapshot.verify()  # read once more, and now remembered
    reads.clear()
    snapshot.verify()
    assert reads == []


def test_a_touched_file_with_the_same_bytes_is_read_once_more_and_stays_valid(tmp_path, reads, settled):
    root = _package(tmp_path, "touched_fixture")
    snapshot = SourceSnapshot.capture(root)
    reads.clear()
    os.utime(root / "part1.py")
    snapshot.verify()
    assert reads.count("part1.py") == 1
    reads.clear()
    snapshot.verify()
    assert reads == []
