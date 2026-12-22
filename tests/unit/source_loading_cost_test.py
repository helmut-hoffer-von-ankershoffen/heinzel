"""A captured provider is read and parsed once per start, and again only when its files changed."""

import ast
import builtins
import os
import shutil
import sys
from importlib.metadata import EntryPoint
from pathlib import Path
from types import ModuleType

import pytest

from heinzel.kernel import Config, ConnectedReadService, Kernel, Origin, Settings, Status, _discovery
from heinzel.kernel._errors import HeinzelError
from heinzel.kernel._source_loading import (
    CaptureCatalog,
    ReviewedSource,
    SealedRuntime,
    SourceBinding,
    SourceDiscovery,
)
from heinzel.modules.system import doctor
from heinzel.services.core import _source_snapshot as snapshots
from heinzel.services.core._host_runtime_origin import HostRuntimeOrigins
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


def _parsed_sources(monkeypatch, root):
    """The files below `root` whose text was parsed, in order; compiling a finished tree parses nothing."""
    seen = []
    real = builtins.compile

    def counted(source, filename, *args, **kwargs):
        if isinstance(source, str | bytes) and str(filename).startswith(str(root)):
            seen.append(os.path.basename(filename))  # noqa: PTH119 - a name, not a file access
        return real(source, filename, *args, **kwargs)

    monkeypatch.setattr(builtins, "compile", counted)
    return seen


EVERY_BLOCK = """
import a
from b import c, d as e
from . import relative
if a: import f
elif c: import g
else: import h
for _ in c: import i
else: import j
while c: import k
else: import l
try: import m
except ValueError: import n
else: import o
finally: import p
try: import q
except* ValueError: import r
with c: import s
match c:
    case 1: import t
    case _:
        from u import *
class C:
    import v
    def method(self):
        import w
        async def inner():
            async for _ in c: import x
            async with c: import y
            return lambda: [z for z in c if z]
"""


def test_the_imports_are_those_of_the_whole_tree_in_its_order(tmp_path):
    root = tmp_path / "blocks_fixture"
    root.mkdir()
    sources = [EVERY_BLOCK, *(path.read_text() for path in sorted(Path(_discovery.__file__).parent.glob("*.py")))]
    for source in sources:
        (root / "__init__.py").write_text(source)
        expected = []
        for node in ast.walk(ast.parse(source)):
            if isinstance(node, ast.Import):
                expected += [(alias.name, None) for alias in node.names]
            elif isinstance(node, ast.ImportFrom) and node.level == 0:
                expected.append((node.module, tuple(alias.name for alias in node.names)))
        assert list(SourceSnapshot.capture(root).imports) == expected


def test_a_file_runs_the_captured_bytes_whether_or_not_its_code_is_still_kept(tmp_path):
    root = _package(tmp_path, "code_fixture")
    snapshot = SourceSnapshot.capture(root)
    assert snapshot.imports
    _other_content(root)
    for _ in range(2):  # the kept code first, then the bytes compiled again
        found = {}
        code = snapshot.code("part1.py")
        exec(code, found)  # noqa: S102 - the fixture's own source
        assert found["value"] == 1
        assert code.co_filename == str(root / "part1.py")
    assert snapshot.imports
    snapshot.forget_code()
    assert not snapshot._compiled


def test_a_file_that_parses_but_cannot_be_compiled_fails_only_when_it_is_run(tmp_path):
    root = _package(tmp_path, "uncompiled_fixture")
    (root / "never_imported.py").write_text("import json\nreturn 1\n")
    snapshot = SourceSnapshot.capture(root)
    assert ("json", None) in snapshot.imports
    with pytest.raises(SyntaxError, match="outside function"):
        snapshot.code("never_imported.py")


def test_loading_a_captured_plugin_reads_and_parses_each_file_once(tmp_path, monkeypatch, reads, settled):
    root = _package(tmp_path, "cost_fixture")
    entry = installed_entry(root, "cost", root.name)
    monkeypatch.syspath_prepend(str(tmp_path))
    parsed = _parsed_sources(monkeypatch, root)
    sources = SourceDiscovery({entry.name: ReviewedSource(root.name, root, frozenset({"heinzel"}))})
    origin = Origin(distribution=entry.dist.name, version=entry.dist.version, builtin=False)
    try:
        captured = sources.try_capture(entry, origin)
        assert captured is not None
        assert sys.modules[f"{root.name}.part3"].value == 3
        assert sorted(reads) == sorted(["__init__.py", *(f"part{number}.py" for number in range(MODULES))])
        assert sorted(parsed) == sorted(reads)  # for its imports and to run it: one parse
        captured.finder.snapshot.verify()
        assert len(reads) == MODULES + 1
    finally:
        _unload(root.name)


def test_the_host_runtime_is_sealed_once_per_start_and_each_module_once(tmp_path, monkeypatch, settled):
    root = _package(tmp_path, "sealed_once_fixture")
    entry = installed_entry(root, "cost", root.name)
    monkeypatch.syspath_prepend(str(tmp_path))
    checked = []
    trusted = HostRuntimeOrigins.trusted

    def counted(self, spec, file):
        checked.append(spec.name)
        return trusted(self, spec, file)

    monkeypatch.setattr(HostRuntimeOrigins, "trusted", counted)
    sources = SourceDiscovery({entry.name: ReviewedSource(root.name, root, frozenset({"heinzel"}))})
    origin = Origin(distribution=entry.dist.name, version=entry.dist.version, builtin=False)
    try:
        assert sources.try_capture(entry, origin) is not None
        assert sorted(checked) == ["heinzel", "heinzel.kernel", "json"]
    finally:
        _unload(root.name)


@pytest.mark.parametrize("other", ["root", "package", "approved"])
def test_a_seal_made_for_something_else_is_never_used(tmp_path, other):
    root = _package(tmp_path, "other_seal_fixture")
    sealed = SealedRuntime(SourceSnapshot.capture(root), root.name, frozenset({"heinzel"}))
    asked = {"root": root, "package": root.name, "approved": frozenset({"heinzel"})}
    assert sealed.seals(**asked)
    asked[other] = {"root": tmp_path, "package": "another", "approved": frozenset({"heinzel", "pydantic"})}[other]
    assert not sealed.seals(**asked)


def test_a_host_module_replaced_after_the_seal_is_refused_before_the_plugin_runs(tmp_path, monkeypatch):
    root = _package(tmp_path, "replaced_seal_fixture")
    monkeypatch.syspath_prepend(str(tmp_path))
    sealed = SealedRuntime(SourceSnapshot.capture(root), root.name, frozenset({"heinzel"}))
    monkeypatch.setitem(sys.modules, "json", ModuleType("json"))
    entry = EntryPoint(name="cost", value=root.name, group="heinzel.modules")
    origin = Origin(distribution="fixture", version="1", builtin=False)
    with pytest.raises(HeinzelError, match="module changed"):
        CaptureCatalog().capture(entry, root, origin, frozenset({"heinzel"}), sealed)
    assert root.name not in sys.modules


def _unload(package):
    for name in [name for name in sys.modules if name.partition(".")[0] == package]:
        loader = sys.modules.pop(name).__spec__.loader
        if loader in sys.meta_path:
            sys.meta_path.remove(loader)


def _refused(snapshot, times=3):
    """Every check in a row refuses, not only the first one that sees the change."""
    for _ in range(times):
        with pytest.raises(HeinzelError):
            snapshot.verify()


def _other_content(root):
    (root / "part1.py").write_text("import json\nvalue = 'longer than before'\n")


def _file_became_a_link(root):
    path = root / "part1.py"
    path.rename(root.parent / "moved.py")
    path.symlink_to(root.parent / "moved.py")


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


CHANGES = {
    "content": _other_content,
    "same-size-and-time": _same_size_and_time,
    "replaced": _replaced,
    "removed": lambda root: (root / "part1.py").unlink(),
    "added": lambda root: (root / "added.txt").write_text("new"),
    "renamed": lambda root: (root / "part1.py").rename(root / "part99.py"),
    "link": lambda root: (root / "link.py").symlink_to(root / "part1.py"),
    "became-a-link": _file_became_a_link,
    "linked-folder": lambda root: (root / "linked").symlink_to(root.parent, target_is_directory=True),
    "native": lambda root: (root / "native.so").write_bytes(b"x"),
    "package-removed": lambda root: root.rename(root.parent / "gone"),
}


@pytest.mark.parametrize("change", CHANGES.values(), ids=CHANGES)
def test_every_change_of_a_settled_package_is_refused_on_every_check(tmp_path, settled, change):
    root = _package(tmp_path, "changed_fixture")
    snapshot = SourceSnapshot.capture(root)
    snapshot.verify()
    change(root)
    _refused(snapshot)


@pytest.mark.parametrize("change", CHANGES.values(), ids=CHANGES)
def test_a_changed_package_is_accepted_again_only_with_its_original_bytes(tmp_path, reads, settled, change):
    root = _package(tmp_path, "restored_fixture")
    backup = tmp_path / "backup"
    shutil.copytree(root, backup)
    snapshot = SourceSnapshot.capture(root)
    change(root)
    _refused(snapshot)
    shutil.rmtree(root, ignore_errors=True)
    shutil.copytree(backup, root)
    reads.clear()
    snapshot.verify()
    assert len(reads) == MODULES + 1  # the bytes were compared, no identity was trusted
    snapshot.verify()
    assert len(reads) == MODULES + 1
    _same_size_and_time(root)
    _refused(snapshot)


def test_a_file_moved_away_and_back_is_read_again(tmp_path, reads, settled):
    root = _package(tmp_path, "moved_fixture")
    snapshot = SourceSnapshot.capture(root)
    (root / "part1.py").rename(tmp_path / "away.py")
    _refused(snapshot)
    (tmp_path / "away.py").rename(root / "part1.py")
    reads.clear()
    snapshot.verify()
    assert reads.count("part1.py") == 1


def test_a_guarded_call_is_refused_on_every_retry_while_the_source_differs(tmp_path, settled):
    root = tmp_path / "guarded_fixture"
    root.mkdir()
    path = root / "__init__.py"
    original = (
        "from heinzel.kernel import ConnectedReadService, Module\n"
        'module = Module("fixture", "fixture")\n'
        "class Reader(ConnectedReadService):\n"
        '    def read(self): return "one"\n'
        "module.service(Reader)\n"
        "class Calendar:\n"
        "    def events(self, window): return []\n"
        "    def free_busy(self, people, window): return []\n"
        'module.provides("calendar", modes={"read"}, name="fixture", hosts=["fixture.invalid"])(Calendar)\n'
    )
    path.write_text(original)
    catalog = CaptureCatalog()
    entry = EntryPoint(name="fixture", value=root.name, group="heinzel.modules")
    origin = Origin(distribution="fixture", version="1", builtin=False)
    captured = catalog.capture(entry, root, origin, frozenset({"heinzel"}))
    try:
        config = Config(files=(), data={"capabilities": {"calendar": "fixture"}})
        kernel = Kernel(Settings(), captured.records, config=config)
        record, _ = kernel.selected_capability_service(ConnectedReadService, "calendar")
        binding = SourceBinding(captured, kernel, record, ConnectedReadService, "calendar")
        calls = []
        path.write_text(original.replace("one", "two"))
        for _ in range(3):
            with pytest.raises(HeinzelError, match="changed"):
                catalog.guarded_call(binding, calls.append)
        assert calls == []
        path.write_text(original)
        assert catalog.guarded_call(binding, lambda service: service.read()) == "one"
    finally:
        sys.meta_path.remove(captured.finder)
        sys.modules.pop(root.name, None)


def test_a_change_seen_while_young_stays_refused_once_its_time_is_conclusive(tmp_path, monkeypatch):
    root = _package(tmp_path, "young_fixture")
    snapshot = SourceSnapshot.capture(root)
    monkeypatch.setattr(snapshots, "_SETTLED_NS", 3_600 * 10**9)
    _same_size_and_time(root)
    _refused(snapshot, times=1)
    monkeypatch.setattr(snapshots, "_SETTLED_NS", 0)
    _refused(snapshot)


def test_the_identity_of_different_bytes_is_never_remembered(tmp_path, settled):
    root = _package(tmp_path, "identity_fixture")
    snapshot = SourceSnapshot.capture(root)
    _same_size_and_time(root)
    _refused(snapshot, times=1)
    assert "part1.py" not in snapshot._known


def test_a_check_that_could_not_read_refuses_only_that_time(tmp_path, monkeypatch, settled):
    root = _package(tmp_path, "unreadable_fixture")
    snapshot = SourceSnapshot.capture(root)
    os.utime(root / "part1.py")
    with monkeypatch.context() as patch:
        patch.setattr(snapshots, "read_source", lambda _path: (_ for _ in ()).throw(OSError("busy")))
        for _ in range(2):
            with pytest.raises(OSError, match="busy"):
                snapshot.verify()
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


@pytest.fixture
def unreadable(tmp_path):
    """Take the permissions of a path below `tmp_path` away; they come back for the cleanup."""
    if os.geteuid() == 0:
        pytest.skip("root reads everything")
    changed = []

    def lock(path):
        changed.append((path, path.stat().st_mode))
        path.chmod(0)

    yield lock
    for path, mode in changed:
        path.chmod(mode)


@pytest.mark.parametrize("part", ["data", "part1.py"], ids=["folder", "file"])
def test_a_plugin_whose_source_cannot_be_read_says_so_at_start_and_in_the_doctor(
    tmp_path, monkeypatch, caplog, unreadable, part
):
    root = _package(tmp_path, f"unreadable_{part.partition('.')[0]}_fixture")
    (root / "__init__.py").write_text("from heinzel.kernel import Module\nmodule = Module('cost', 'cost')\n")
    (root / "data").mkdir()
    (root / "data" / "names.txt").write_text("x")
    entry = installed_entry(root, "cost", root.name, declared=True)
    monkeypatch.syspath_prepend(str(tmp_path))
    monkeypatch.setattr(_discovery, "entry_points", lambda **_kwargs: [entry])
    sources = SourceDiscovery(installed=True)
    blocked = root / part
    unreadable(blocked)
    try:
        records, errors = _discovery.discover(source_discovery=sources)
        assert "cost" in {record.qualname for record in records}  # the ordinary import still loads it
        assert errors == {}
        problem = f"{blocked} can't be read (Permission denied)"
        assert dict(sources.unreadable) == {"cost": problem}
        [event] = [r for r in caplog.records if getattr(r, "event", "") == "kernel.source.unreadable"]
        assert (event.levelname, event.plugin, event.problem) == ("WARNING", "cost", problem)
        kernel = Kernel(Settings(), records, errors, Config(files=(), data={}), source_discovery=sources)
        [check] = [check for check in doctor.core(kernel) if check.name == "plugin source cost"]
        assert (check.status, check.detail) == (Status.DEGRADED, f"{problem}, so its connected reads are off")
    finally:
        sys.modules.pop(root.name, None)


def test_a_folder_that_became_unreadable_is_refused_by_name_until_it_can_be_read(tmp_path, settled, unreadable):
    root = _package(tmp_path, "locked_fixture")
    (root / "data").mkdir()
    snapshot = SourceSnapshot.capture(root)
    unreadable(root / "data")
    for _ in range(2):
        with pytest.raises(HeinzelError, match=r"data can't be read \(Permission denied\)"):
            snapshot.verify()
    (root / "data").chmod(0o755)
    snapshot.verify()
