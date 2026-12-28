"""The release cut writes "What is new" from the pull requests, and refuses a text without a sentence for a person."""

import importlib.util
import os
import subprocess
from pathlib import Path
from types import ModuleType

import pytest

from heinzel.modules.system._plain_notes import plain_notes
from tests._git import TEMPLATE
from tests._git import git as run

pytestmark = pytest.mark.unit

REPO = Path(__file__).resolve().parents[2]
URL = "https://github.com/o/r"


def _load(name: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, REPO / "scripts" / f"{name}.py")
    assert spec
    assert spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


news = _load("changelog_news")
combines = _load("changelog_combines")


def entry(title: str, number: int, scope: str = "web", via: int | None = None) -> str:
    carried = f", via [#{via}]({URL}/pull/{via})" if via else ""
    commit = f"{via or number:07x}"  # what lands together shares its commit
    return f"- **{scope}:** {title} ([#{number}]({URL}/pull/{number}){carried}) ([{commit}]({URL}/commit/{commit}))"


def release(version: str, *groups: tuple[str, list[str]], intro: str = "") -> str:
    text = "".join(f"### {name}\n\n" + "\n".join(lines) + "\n\n" for name, lines in groups)
    first = intro or f"Release candidate {version}, cut from main at 1c0a1d107."
    return f"## [{version}]({URL}/releases/tag/v{version}) - 2026-12-25 12:00 UTC\n\n{first}\n\n{text}"


def reader(texts: dict[int, str]):
    return lambda number: ("feat(web): title", texts.get(number, ""))


def own(changelog: str, version: str) -> list[str]:
    return next(notes.sentences for notes in plain_notes(changelog, version) if notes.version == version)


def test_only_what_an_author_wrote_for_people_counts():
    entries = [entry(f"The title number {n} of a change", n) for n in range(1, 6)]
    texts = {
        1: "## What\n\nWhat is new: You can point at anything and ask for a change.\n\nLong text now.",
        2: "On a phone every page now has the full width.",
        3: "What is new: Too short a\nWhat is new: The clock is back.",
        4: "What is new: nothing",
        5: "What is new: The kernel starts sooner now.",
    }
    changelog = news.write(release("0.9.99rc2", ("✨ Features", entries)), "v0.9.99rc2", iter(()), reader(texts))
    assert own(changelog, "0.9.99rc2") == ["The clock is back.", "You can point at anything and ask for a change."]
    assert "cut from main at 1c0a1d107.\n\n### What is new\n\n- The clock" in changelog
    assert "\n\n### ✨ Features\n\n- **web:** The title number 1" in changelog


def test_a_line_counts_in_every_part_of_a_joined_text_however_it_is_marked():
    body = (
        "Integrates feat(web): one\r\n\r\n# Integrated: one\r\n\r\nWhat is new: You see one.\r\n\r\n"
        "# Integrated: two\n\n- What is new: You can hear two.\n**What is new:** You can feel three.\n"
        "> What is new: You can taste four.\n\nNobody asks what is new: here it is no line of its own.\n"
    )
    assert news.rule().said(body) == [
        "You see one.",
        "You can hear two.",
        "You can feel three.",
        "You can taste four.",
    ]
    assert news.check("feat: some finished changes", body) == []


def test_a_sentence_written_by_hand_counts_instead_of_the_text(monkeypatch):
    monkeypatch.setattr(news, "by_hand", lambda: {1: ["The clock is back."], 2: []})
    entries = [entry("One", 1), entry("Two", 2), entry("Three", 3, via=1)]
    texts = dict.fromkeys((1, 2, 3), "What is new: You see it all.")
    changelog = news.write(release("0.9.99rc2", ("✨ Features", entries)), "0.9.99rc2", iter(()), reader(texts))
    assert own(changelog, "0.9.99rc2") == ["You see it all.", "The clock is back."]


def test_every_sentence_written_by_hand_is_one_for_a_person():
    lines = [(number, line) for number, given in news.by_hand().items() for line in given]
    assert [found for number, line in lines if (found := (number, line, news.rule().problem(line)))[2]] == []


def test_a_joined_pull_requests_sentences_count_once_and_its_members_own_first():
    entries = [entry("One of three", 1, via=9), entry("Two of three", 2, via=9), entry("Three of three", 3, via=9)]
    texts = {
        3: "What is new: The third thing works again.",
        9: "What is new: The first thing works again.\nWhat is new: The second thing works again.",
    }
    changelog = news.write(release("0.9.99rc2", ("🐛 Bug fixes", entries)), "0.9.99rc2", iter(()), reader(texts))
    assert own(changelog, "0.9.99rc2") == [
        "The third thing works again.",
        "The first thing works again.",
        "The second thing works again.",
    ]


def test_a_release_without_a_sentence_says_its_titles_and_never_small_repairs(monkeypatch):
    """0.9.99rc90 again: one fix, whose text had no line."""
    lost = entry("Replies, cards and uploads that stuck or were lost", 1596, "chat")
    quiet = entry("Nobody notices this one", 1597)
    changelog = release("0.9.99rc90", ("🐛 Bug fixes", [lost, quiet, entry("Bound a step", 1598, "ci")]))
    texts = {1596: "A text without the line.", 1597: "What is new: nothing."}
    monkeypatch.setattr(news, "by_hand", dict)
    written = news.write(changelog, "0.9.99rc90", iter(()), reader(texts))
    assert "\n### What is new\n\n- Replies, cards and uploads that stuck or were lost.\n\nChanges: 000063c, " in written
    assert "Small repairs" not in written
    # Said on purpose: no title instead, but the change itself is still named.
    written = news.write(changelog, "0.9.99rc90", iter(()), reader(dict.fromkeys(texts, "What is new: nothing")))
    assert "\n### What is new\n\nChanges: 000063c, 000063d, 000063e\n\n### 🐛 Bug fixes\n" in written
    [notes] = plain_notes(written, "0.9.99rc90")
    assert [change.number for change in notes.changes] == [1596, 1597, 1598]


def test_only_a_release_without_any_entry_is_small_repairs():
    written = news.write(release("0.9.99rc2"), "0.9.99rc2", iter(()), reader({}))
    assert "\n### What is new\n\nSmall repairs, nothing you need to know.\n" in written


def test_the_sentences_of_1596_written_by_hand_reach_the_next_versions_list():
    entries = [entry("Replies, cards and uploads that stuck or were lost", 1596, "chat")]
    # As it was published, with the words this must not say again.
    small = f"### What is new\n\n{news.rule().NONE}"
    published = release("0.9.99rc90", ("🐛 Bug fixes", entries), intro=small)
    changelog = release("0.9.99rc91", ("🐛 Bug fixes", [*entries, entry("The clock is back", 1600)]))
    written = news.write(
        changelog, "0.9.99rc91", iter([("0.9.99rc90", news.section(published, "0.9.99rc90"))]), reader({})
    )
    before = plain_notes(written, "0.9.99rc91")[1]
    assert before.version == "0.9.99rc90"
    assert before.sentences == news.by_hand()[1596]
    assert [change.number for change in before.changes] == [1596]


@pytest.fixture
def repo(tmp_path, monkeypatch):
    """Three published candidates, each with the changelog of its own tag, and a final version before them."""
    for name in [n for n in os.environ if n.startswith("GIT_") and n not in TEMPLATE]:  # a hook's own repository
        monkeypatch.delenv(name)
    path = tmp_path / "repo"
    path.mkdir()
    run(path, "init", "-q")

    lines: list[str] = []
    final = release("0.9.98", intro="The clock is back.")
    for number, version in enumerate(("0.9.98", "0.9.99rc1", "0.9.99rc2", "0.9.99rc10")):
        if number:
            lines.append(entry(f"Thing number {number} is there", number))
        text = final if not number else release(version, ("✨ Features", lines)) + final
        (path / "CHANGELOG.md").write_text(f"# Changelog\n\n{text}", encoding="utf-8")
        run(path, "add", "CHANGELOG.md")
        run(path, "commit", "-qm", version)
        run(path, "tag", f"v{version}")
    run(path, "tag", "app-v1")
    return path


def test_every_version_since_the_last_final_one_is_carried_with_its_own_news(repo, monkeypatch):
    lines = [entry(f"Thing number {n} is there", n) for n in range(1, 5)]
    changelog = "# Changelog\n\n" + release("0.9.99rc11", ("✨ Features", lines))
    changelog += release("0.9.98", intro="The clock is back.")
    written = news.write(
        changelog, "0.9.99rc11", news.published(repo, "0.9.99rc11"), reader({4: "What is new: The sun is out."})
    )
    assert [(notes.version, notes.sentences) for notes in plain_notes(written, "0.9.99rc11")] == [
        ("0.9.99rc11", ["The sun is out."]),
        ("0.9.99rc10", []),
        ("0.9.99rc2", []),
        ("0.9.99rc1", []),
        ("0.9.98", ["The clock is back."]),
    ]
    assert [[change.number for change in notes.changes] for notes in plain_notes(written, "0.9.99rc11")] == [
        [4],
        [3],
        [2],
        [1],
        [],
    ]
    assert "#### 0.9.99rc10 - 2026-12-25\n\n- Thing number 3 is there.\n\nChanges: 0000003\n" in written
    assert news.write(written, "0.9.99rc11", iter(()), reader({})) == written, "a second run changes nothing"
    monkeypatch.setattr(news, "by_hand", lambda: {2: [], 3: ["The third thing works."]})
    written = news.write(changelog, "0.9.99rc11", news.published(repo, "0.9.99rc11"), reader({}))
    assert "#### 0.9.99rc2 - 2026-12-25\n\nChanges: 0000002\n\n#### 0.9.99rc1" in written
    assert [notes.sentences for notes in plain_notes(written, "0.9.99rc11")][:4] == [
        [],
        ["The third thing works."],
        [],
        [],
    ]


def test_a_final_version_tells_everything_since_the_final_one_before_it(repo):
    lines = [entry(f"Thing number {n} is there", n) for n in range(1, 4)]
    changelog = release("0.9.99", ("✨ Features", lines), intro="Version 0.9.99, cut from main at 1c0a1d107.")
    changelog += release("0.9.98", intro="The clock is back.")
    texts = {n: f"What is new: You can see thing number {n}." for n in range(1, 4)}
    written = news.write(changelog, "0.9.99", news.published(repo, "0.9.99"), reader(texts))
    assert "#### " not in written
    assert own(written, "0.9.99") == [f"You can see thing number {n}." for n in (3, 2, 1)]


def test_a_run_on_github_only_says_what_is_missing(monkeypatch, capsys):
    monkeypatch.setenv("BODY", "What is new: 100% faster `code`.")
    assert news.main(["--warn", "--check", "feat(web): a thing"]) == 0
    said = capsys.readouterr().out
    assert said.startswith('::notice title=What is new::"100%25 faster `code`."')
    assert said.count("\n") == 1
    assert news.main(["--check", "feat(web): a thing"]) == 1


def test_the_cut_writes_the_list_and_never_stops_because_of_it(repo, monkeypatch, capsys):
    changelog = repo / "CHANGELOG.md"
    monkeypatch.setattr(combines, "git_body", lambda _repo: lambda _commit: "")  # the entries' commits are made up
    monkeypatch.setattr(combines, "gh_pull", lambda: lambda _repository, _number: ("", "What is new: You see it all."))
    assert combines.main([str(changelog), "--version", "0.9.99rc10", "--repo", str(repo)]) == 0
    assert own(changelog.read_text(encoding="utf-8"), "0.9.99rc10") == ["You see it all."]

    def offline(_repository: str, number: int) -> tuple[str, str]:
        raise subprocess.CalledProcessError(1, f"gh {number}")

    plain = release("0.9.99rc10", ("✨ Features", [entry("Thing number 3 is there", 3)]))
    changelog.write_text(plain, encoding="utf-8")
    monkeypatch.setattr(combines, "gh_pull", lambda: offline)
    assert combines.main([str(changelog), "--version", "0.9.99rc10", "--repo", str(repo)]) == 0
    assert own(changelog.read_text(encoding="utf-8"), "0.9.99rc10") == []
    assert "no sentence of it counts" in capsys.readouterr().err
    assert (
        "Thing number 3 is there" not in changelog.read_text(encoding="utf-8").partition("### ✨")[0]
    )  # maybe "nothing"

    changelog.write_text(plain, encoding="utf-8")
    assert combines.main([str(changelog), "--version", "0.9.99rc10", "--repo", str(repo / "missing")]) == 0
    assert changelog.read_text(encoding="utf-8") == plain
    assert '"What is new" is left out' in capsys.readouterr().err


@pytest.mark.parametrize(
    ("title", "body", "wrong"),
    [
        ("feat(web): a new thing", "What is new: You can ask for a change.", ""),
        ("fix: a thing", "Text.\n\nWhat is new: nothing", ""),
        ("feat(web): a new thing", "Text without the line.", "a line of its own"),
        ("feat(web): a new thing", "<!-- What is new: You can ask for a change. -->", "a line of its own"),
        ("fix(web)!: a thing", "What is new:", "a line of its own"),
        ("perf: a thing", "What is new: The kernel starts sooner now.", "'kernel'"),
        ("docs: a page", "Text without the line.", ""),
        ("feat(web): a combine of 2", "Combines #1 feat(web): one\nCombines #2 fix(web): two", ""),
        ("feat(web): several", "Integrates feat(web): one", "a line of its own"),
    ],
)
def test_a_pull_request_with_something_to_notice_says_it_in_one_sentence(title, body, wrong, monkeypatch, capsys):
    monkeypatch.setenv("BODY", body)
    assert news.main(["--check", title]) == (1 if wrong else 0)
    said = capsys.readouterr().err
    assert (wrong in said and "docs/dev/WHAT_IS_NEW.md" in said) if wrong else not said


def test_the_list_passes_the_rule_installed_versions_check_a_release_by(repo):
    """`_release_source` of every installed hz refuses a section with anything but plain text."""
    from heinzel.heads import _release_source as rule

    lines = [entry(f"Thing number {n} is there", n) for n in range(1, 5)]
    written = news.write(
        release("0.9.99rc11", ("✨ Features", lines)), "0.9.99rc11", news.published(repo, "0.9.99rc11"), reader({})
    )
    assert "\n#### 0.9.99rc10 - 2026-12-25\n" in written
    assert "\n## " not in written
    assert "\n# " not in written
    assert not [char for char in written if rule._is_control(char)]
