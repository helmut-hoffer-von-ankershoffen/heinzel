"""A running hz asks for its own version for days: its files are read again when one of them changed, and only then."""

import mmap
import os
import shutil
import threading
from pathlib import Path

import pytest

from heinzel import HeinzelError, Progress
from heinzel.services.install import _installation_continuity, _polled
from heinzel.services.install._installation import Installation
from heinzel.testing import scaled

pytestmark = pytest.mark.unit

SITE = "lib/python3.15/site-packages"
RELEASED, INFO, MODULE = f"{SITE}/heinzel/_released.py", f"{SITE}/heinzel-1.0.0.dist-info", f"{SITE}/other/module.py"
WEEK = 7 * 24 * 60 * 60
WHOLE_READ = {"checked_core_version": "installed_core_version", "polled_fingerprint": "startup_fingerprint"}
"""What reads every file, for each question that does not."""


def metadata(version: str) -> str:
    return f"Metadata-Version: 2.1\nName: heinzel\nVersion: {version}\n"


@pytest.fixture
def tool(tmp_path: Path, monkeypatch) -> Installation:
    """An owned uv tool with hz 1.0.0, another package, and a Python outside of it that is never started."""
    monkeypatch.setattr(_installation_continuity, "_SETTLE_NS", 0)
    prefix, commands = tmp_path / "tools/heinzel", tmp_path / "commands"
    for folder in (
        prefix / "bin",
        commands,
        tmp_path / "python",
        *(prefix / Path(x).parent for x in (RELEASED, MODULE)),
    ):
        folder.mkdir(parents=True)
    (prefix / INFO).mkdir()
    (tmp_path / "python/python3.15").write_text("one interpreter")
    (prefix / "bin/python").symlink_to(tmp_path / "python/python3.15")
    (prefix / "bin/hz").write_text("entry point")
    (commands / "hz").symlink_to(prefix / "bin/hz")
    (prefix / RELEASED).write_text("released")
    (prefix / MODULE).write_text("module")
    (prefix / INFO / "METADATA").write_text(metadata("1.0.0"))
    entry = f'{{ name = "hz", install-path = "{commands / "hz"}" }}'
    (prefix / "uv-receipt.toml").write_text(
        f'[tool]\nrequirements = [{{ name = "heinzel" }}]\nentrypoints = [{entry}]\n'
    )
    return Installation(Progress(), prefix=prefix, uv="unused")


@pytest.fixture
def reads(monkeypatch) -> list[Path]:
    """The tools whose files were all read, once per time."""
    found: list[Path] = []
    whole = _installation_continuity._snapshot

    def counted(prefix, **options):
        found.append(prefix)
        return whole(prefix, **options)

    monkeypatch.setattr(_installation_continuity, "_snapshot", counted)
    return found


@pytest.fixture
def walks(monkeypatch) -> list[Path]:
    """The tools whose entries were all looked at, once per time."""
    found: list[Path] = []
    look = _installation_continuity.metadata

    def counted(prefix):
        found.append(prefix)
        return look(prefix)

    monkeypatch.setattr(_installation_continuity, "metadata", counted)
    return found


def later(monkeypatch, seconds: float, tool: Installation | None = None) -> None:
    """Move the clock on, for `tool` also that of the answers it keeps for views."""
    now = _installation_continuity.time.monotonic_ns
    monkeypatch.setattr(_installation_continuity.time, "monotonic_ns", lambda: now() + int(seconds * 1e9))
    for kept in (tool._polled_fingerprint, tool._polled_version) if tool else ():
        clock = kept._clock
        monkeypatch.setattr(kept, "_clock", lambda clock=clock: clock() + seconds)


def answer(ask) -> str:
    try:
        return ask()
    except HeinzelError as exc:
        return f"refused: {exc}"


def test_the_files_are_read_at_the_first_question_and_not_again_in_a_week(tool, reads, monkeypatch):
    assert tool.checked_core_version() == "1.0.0"
    assert len(reads) == 2  # one fingerprint: two reads that agree
    for _ in range(3):
        later(monkeypatch, WEEK)
        assert tool.checked_core_version() == "1.0.0"
    assert len(reads) == 2


def test_a_status_that_is_shown_for_a_week_reads_the_files_once(tool, reads, monkeypatch):
    shown = tool.polled_fingerprint()
    assert len(reads) == 2
    for _ in range(3):
        later(monkeypatch, WEEK, tool)
        assert tool.polled_fingerprint() == shown
    assert len(reads) == 2


def test_pages_that_ask_every_three_seconds_share_one_look_at_all_files_in_ten(tool, walks, monkeypatch):
    """A chat with check-ins and the daemon settings do: a look at all files at each question costs 70 ms of CPU."""
    pages, questions = 3, 20
    tool.polled_fingerprint()
    walks.clear()
    for _ in range(questions):  # a minute
        later(monkeypatch, 3, tool)
        for _ in range(pages):
            tool.polled_fingerprint()
    assert 0 < len(walks) <= 6


def test_windows_that_look_at_the_same_time_read_the_files_once(tool, reads):
    shown: list[str] = []
    windows = [threading.Thread(target=lambda: shown.append(tool.polled_fingerprint())) for _ in range(4)]
    for window in windows:
        window.start()
    for window in windows:
        window.join(scaled(5))
    assert len(shown) == 4
    assert len(set(shown)) == 1
    assert len(reads) == 2


def test_whoever_changes_or_starts_something_reads_the_files_as_ever(tool, reads, monkeypatch):
    tool.checked_core_version()
    tool.polled_fingerprint()
    for ask in (tool.installed_core_version, tool.startup_fingerprint):
        later(monkeypatch, 61)
        reads.clear()
        ask()
        assert len(reads) == 2


def same_size(path: Path) -> None:
    before = path.stat()
    path.write_bytes(path.read_bytes()[::-1])
    os.utime(path, ns=(before.st_atime_ns, before.st_mtime_ns))


def swapped(path: Path) -> None:
    """The same bytes in another file, as after an install of the same version."""
    path.with_name("new").write_bytes(path.read_bytes())
    path.with_name("new").replace(path)


def recreated(prefix: Path) -> None:
    prefix.rename(prefix.with_name("old"))
    shutil.copytree(prefix.with_name("old"), prefix, symlinks=True)


def elsewhere(prefix: Path) -> None:
    prefix.rename(prefix.with_name("old"))
    prefix.symlink_to(prefix.with_name("old"))


def updated(prefix: Path, version: str = "2.0.0") -> None:
    (prefix / INFO).rename(prefix / SITE / f"heinzel-{version}.dist-info")
    (prefix / SITE / f"heinzel-{version}.dist-info/METADATA").write_text(metadata(version))


def halfway(prefix: Path) -> None:
    """uv was stopped when the new version was recorded and the old one was still there."""
    (prefix / SITE / "heinzel-2.0.0.dist-info").mkdir()
    (prefix / SITE / "heinzel-2.0.0.dist-info/METADATA").write_text(metadata("2.0.0"))


CHANGES = {
    "edited, with its size and time as before": lambda prefix: same_size(prefix / MODULE),
    "the same bytes in a new file": lambda prefix: swapped(prefix / RELEASED),
    "a file is missing": lambda prefix: (prefix / MODULE).unlink(),
    "a file more": lambda prefix: (prefix / SITE / "other/late.py").touch(),
    "a package is missing": lambda prefix: shutil.rmtree(prefix / SITE / "heinzel"),
    "another interpreter": lambda prefix: same_size(prefix.parents[1] / "python/python3.15"),
    "no interpreter": lambda prefix: (prefix.parents[1] / "python/python3.15").unlink(),
    "a file others may write": lambda prefix: (prefix / MODULE).chmod(0o666),
    "a link that leads out": lambda prefix: (prefix / SITE / "other/link").symlink_to("/usr/bin/true"),
    "another command": lambda prefix: (prefix.parents[1] / "commands/hz").unlink(),
    "a tool folder others may write": lambda prefix: prefix.chmod(0o777),
    "another folder, the same files": recreated,
    "a link in place of the folder": elsewhere,
    "an update": updated,
    "an update, halfway": halfway,
    "no metadata": lambda prefix: shutil.rmtree(prefix / INFO),
    "no receipt": lambda prefix: (prefix / "uv-receipt.toml").unlink(),
    "no tool": shutil.rmtree,
}


@pytest.mark.parametrize("change", CHANGES.values(), ids=CHANGES)
@pytest.mark.parametrize("asked", WHOLE_READ)
def test_every_change_is_found_by_the_next_question_as_a_whole_read_finds_it(tool, reads, change, asked, monkeypatch):
    """The same answer or the same refusal as of a process that knows nothing yet, and never from what was kept."""
    whole = getattr(tool, WHOLE_READ[asked])
    before = whole()
    assert getattr(tool, asked)() == before
    reads.clear()
    assert getattr(tool, asked)() == before
    assert reads == []
    change(tool.prefix)
    if asked == "polled_fingerprint":  # shown after ten seconds at most
        later(monkeypatch, 10, tool)
    found = answer(getattr(tool, asked))
    assert reads or found.startswith("refused")
    _installation_continuity.settled.pop(tool.prefix, None)
    _installation_continuity.seen.discard(tool.prefix)
    assert found == answer(whole)


def test_a_refusal_lasts_as_long_as_its_cause(tool):
    tool.checked_core_version()
    module = tool.prefix / MODULE
    module.chmod(0o666)
    for _ in range(2):
        with pytest.raises(HeinzelError, match="unsafe ownership or permissions"):
            tool.checked_core_version()
    module.chmod(0o644)
    assert tool.checked_core_version() == "1.0.0"


def test_a_change_while_the_version_is_read_is_no_answer_from_before(tool, reads, monkeypatch):
    """The metadata was read, then an update replaced it: the old version must not count as checked."""
    tool.checked_core_version()
    reads.clear()
    read, changed = _polled.inspect_core_version, []

    def then_updated(prefix: Path) -> str:
        version = read(prefix)
        updated(prefix)
        changed.append(version)
        return version

    monkeypatch.setattr(_polled, "inspect_core_version", then_updated)
    assert tool.checked_core_version() == "2.0.0"
    assert changed == ["1.0.0"]
    assert reads


def test_a_file_written_a_moment_ago_is_read_again(tool, reads, monkeypatch):
    """Its time alone can't tell a second write in the same moment."""
    monkeypatch.setattr(_installation_continuity, "_SETTLE_NS", 3600 * 10**9)
    for _ in range(3):
        reads.clear()
        assert tool.checked_core_version() == "1.0.0"
        assert reads


def test_a_version_written_through_an_open_mapping_is_found_though_no_time_changed(tool):
    """No entry shows it before the mapping is flushed; the version is therefore read from its file each time."""
    tool.checked_core_version()
    assert tool.checked_core_version() == "1.0.0"
    with (
        (tool.prefix / INFO / "METADATA").open("r+b") as file,
        mmap.mmap(file.fileno(), 0) as mapped,
    ):
        at = mapped.find(b"1.0.0")
        mapped[at : at + 5] = b"3.0.0"
        assert tool.checked_core_version() == "3.0.0"


def test_a_view_that_is_polled_reads_the_files_no_more_when_its_answer_is_old(tool, reads, monkeypatch):
    now = [0.0]
    tool._polled_version = _polled.Polled[str](lifetime=300, clock=lambda: now[0])
    assert tool.polled_core_version() == "1.0.0"
    reads.clear()
    for _ in range(3):
        now[0] += 300
        later(monkeypatch, 300)
        assert tool.polled_core_version() == "1.0.0"
    assert reads == []
    same_size(tool.prefix / MODULE)  # nothing the quick look sees
    now[0] += 299
    tool.polled_core_version()
    assert reads == []
    now[0] += 1
    tool.polled_core_version()
    assert reads
