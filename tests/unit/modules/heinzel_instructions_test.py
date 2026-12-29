"""Which files say how work is done in a given folder, and what hz takes in of them (ADR 0214, point 10)."""

import os

import pytest

from heinzel.modules.heinzel import _instructions, _thing_folder
from heinzel.modules.heinzel._instructions import MOST_BYTES, InstructionFiles, without_code
from heinzel.modules.heinzel._thing_folder import GivenFolder
from heinzel.modules.heinzel._thing_mark import mark_on

pytestmark = pytest.mark.unit

KEY = "ghp_" + "a1B2" * 9


@pytest.fixture
def shop(monkeypatch, tmp_path):
    """A folder that Ada gave, with one of hers above it."""
    home = tmp_path / "home"
    top = home / "work" / "shop"
    (top / "web" / "cart").mkdir(parents=True)
    (home / "work" / "AGENTS.md").write_text("Above: nobody gave this folder.")
    monkeypatch.setattr(_thing_folder, "_home", lambda: home)
    return top


def files(shop) -> InstructionFiles:
    return InstructionFiles(GivenFolder(str(shop)))


def taken(shop, below="") -> list[tuple[str, str]]:
    return [(each.path, each.text) for each in files(shop).on_the_way(below) if not each.why]


def left(shop, below="") -> dict[str, str]:
    return {each.path: each.why for each in files(shop).on_the_way(below) if each.why}


def test_they_count_from_the_top_of_the_given_folder_down_and_the_nearest_comes_last(shop):
    (shop / "AGENTS.md").write_text("Use tabs.\n")
    (shop / "web" / "AGENTS.md").write_text("Use spaces.\n")
    (shop / "web" / "CLAUDE.md").write_text("Run the tests.\n")
    (shop / "web" / "cart" / "AGENTS.md").write_text("Count twice.\n")
    assert taken(shop) == [("AGENTS.md", "Use tabs.")]
    down = [("AGENTS.md", "Use tabs."), ("web/AGENTS.md", "Use spaces."), ("web/CLAUDE.md", "Run the tests.")]
    assert taken(shop, "web") == down
    assert taken(shop, "web/cart/not/there/yet") == [*down, ("web/cart/AGENTS.md", "Count twice.")]
    assert "nobody gave" not in str(taken(shop, ".."))


def test_gemini_counts_only_where_neither_of_the_two_is_and_names_are_exact(shop):
    (shop / "GEMINI.md").write_text("For Gemini.")
    (shop / "web" / "GEMINI.md").write_text("Not needed.")
    (shop / "web" / "CLAUDE.md").write_text("For Claude.")
    (shop / "web" / "cart" / "agents.md").write_text("Written small.")
    (shop / ".github").mkdir()
    (shop / ".github" / "AGENTS.md").write_text("Hidden.")
    assert taken(shop, "web/cart") == [("GEMINI.md", "For Gemini."), ("web/CLAUDE.md", "For Claude.")]
    assert taken(shop, ".github") == [("GEMINI.md", "For Gemini.")]


def test_a_link_an_at_line_and_the_same_text_twice_count_once(shop):
    (shop / "AGENTS.md").write_text("Use tabs.")
    (shop / "CLAUDE.md").symlink_to("AGENTS.md")
    (shop / "web" / "AGENTS.md").write_text("Use spaces.")
    (shop / "web" / "CLAUDE.md").write_text("# For Claude\n\n@AGENTS.md\n")
    (shop / "web" / "cart" / "AGENTS.md").write_text("Use tabs.\n")
    (shop / "web" / "cart" / "CLAUDE.md").write_text("@AGENTS.md\n@../AGENTS.md\n")
    found = {each.path: each for each in files(shop).on_the_way("web/cart")}
    assert (found["CLAUDE.md"].why, found["CLAUDE.md"].same_as) == ("same-as", "AGENTS.md")
    assert found["web/CLAUDE.md"].text == "# For Claude\n\n[web/AGENTS.md: a file of its own, it counts once]"
    assert (found["web/cart/AGENTS.md"].why, found["web/cart/AGENTS.md"].same_as) == ("same-as", "AGENTS.md")
    assert (found["web/cart/CLAUDE.md"].why, found["web/cart/CLAUDE.md"].same_as) == ("same-as", "web/cart/AGENTS.md")


def test_what_claude_md_takes_in_stands_in_its_place_and_a_circle_ends(shop):
    (shop / "docs").mkdir()
    (shop / "CLAUDE.md").write_text(
        "First.\n@docs/build.md\nLast, see @docs/my\\ style.md.\nAsk @ada, or @acme/tool.\n"
    )
    (shop / "docs" / "build.md").write_text("Build with make.\n- @tests.md\n@../CLAUDE.md")
    (shop / "docs" / "tests.md").write_text("Test it.\n@build.md")
    (shop / "docs" / "my style.md").write_text("Short lines.")
    [found] = files(shop).on_the_way()
    assert found.text.split("\n") == [
        "First.",
        "[docs/build.md]",
        "Build with make.",
        "[docs/tests.md]",
        "Test it.",
        "[docs/build.md: a file of its own, it counts once]",
        "[end of docs/tests.md]",
        "[CLAUDE.md: a file of its own, it counts once]",
        "[end of docs/build.md]",
        "Last, see @docs/my\\ style.md.",
        "[docs/my style.md]",
        "Short lines.",
        "[end of docs/my style.md]",
        "Ask @ada, or @acme/tool.",
    ]
    assert found.parts == ("CLAUDE.md", "docs/build.md", "docs/tests.md", "docs/my style.md")


def test_an_at_in_code_takes_nothing_in(shop):
    (shop / "secret.md").write_text("larch")
    code = "`@secret.md` and\n```\n@secret.md\n```\n~~~sh\n@secret.md\n~~~\n\n    @secret.md\n\n``a ` @secret.md``\n"
    (shop / "CLAUDE.md").write_text(code)
    assert taken(shop) == [("CLAUDE.md", code.strip())]
    assert without_code("a `b\n\nc` @d") == "a `b\n\nc` @d"  # a span ends with its paragraph
    assert without_code("- one\n\n    @d") == "- one\n\n    @d"  # it goes on in a list


def test_five_files_deep_and_no_further(shop):
    for number in range(1, 8):
        (shop / f"{number}.md").write_text(f"Step {number}\n@{number + 1}.md")
    (shop / "CLAUDE.md").write_text("@1.md")
    [found] = files(shop).on_the_way()
    assert "Step 5" in found.text
    assert "Step 6" not in found.text
    assert found.named == (("6.md", "too-deep"),)


def test_nothing_outside_and_nothing_hidden_is_opened_only_named(shop, tmp_path, monkeypatch):
    outside = tmp_path / "elsewhere.md"
    outside.write_text("larch")
    (shop / ".rules").mkdir()
    (shop / ".rules" / "a.md").write_text("larch")
    (shop / "AGENTS.md").symlink_to(outside)
    (shop / "way").symlink_to(tmp_path)
    lines = f"@~/.claude/my.md\n@{outside}\n@../AGENTS.md\n@.rules/a.md\n@way/elsewhere.md\n@{shop}/ok.md"
    (shop / "CLAUDE.md").write_text(lines)
    (shop / "ok.md").write_text("Fine.")
    (shop / "web" / "AGENTS.md").symlink_to("../.rules/a.md")
    (shop / "web" / "cart" / "AGENTS.md").symlink_to("AGENTS.md")
    opened, real = [], os.open
    monkeypatch.setattr(os, "open", lambda path, *how, **more: opened.append(str(path)) or real(path, *how, **more))
    found = {each.path: each for each in files(shop).on_the_way("web/cart")}
    assert "larch" not in str([each.text for each in found.values()])
    assert not [each for each in opened if "elsewhere" in each or each in {".rules", "a.md"}]
    assert left(shop, "web/cart") == {
        "AGENTS.md": "link-out",
        "web/AGENTS.md": "hidden",
        "web/cart/AGENTS.md": "closed",
    }
    assert [each.why for each in found["CLAUDE.md"].named] == ["link-out"] * 3 + ["hidden", "closed"]
    assert "[@~/.claude/my.md: not taken, it lies outside of this folder]" in found["CLAUDE.md"].text
    assert "[ok.md]\nFine.\n[end of ok.md]" in found["CLAUDE.md"].text


def test_what_is_only_in_icloud_no_text_or_too_large_says_so(shop, monkeypatch):
    (shop / "AGENTS.md").write_bytes(b"\xe9\xff")
    (shop / "web" / "AGENTS.md").write_text("x" * (MOST_BYTES + 1))
    (shop / "web" / "cart" / "AGENTS.md").write_text("Away.")
    away = (shop / "web" / "cart" / "AGENTS.md").stat().st_ino
    monkeypatch.setattr(_instructions, "is_here", lambda about: about.st_ino != away)
    assert left(shop, "web/cart") == {
        "AGENTS.md": "no-text",
        "web/AGENTS.md": "too-large",
        "web/cart/AGENTS.md": "not-here",
    }


def test_a_file_brings_no_more_than_one_may_hold(shop):
    (shop / "CLAUDE.md").write_text("@one.md\n@two.md")
    (shop / "one.md").write_text("1 " * 90_000)
    (shop / "two.md").write_text("2 " * 90_000)
    [found] = files(shop).on_the_way()
    assert found.named == (("two.md", "too-large"),)


def test_what_looks_like_a_key_is_taken_out(shop):
    (shop / "AGENTS.md").write_text(f"Sign in with {KEY}\npassword: larch-tree")
    [(_, text)] = taken(shop)
    assert KEY not in text
    assert "larch" not in text
    assert text.count("[hidden]") == 2


def test_the_mark_of_a_file_that_is_taken_in_counts_for_the_whole(shop, monkeypatch):
    (shop / "CLAUDE.md").write_text("@one.md")
    (shop / "one.md").write_text("From the web.")
    from heinzel.modules.heinzel import _thing_mark

    web = (shop / "one.md").stat().st_ino
    monkeypatch.setattr(_thing_mark, "mark_on", lambda file: 2 if os.fstat(file).st_ino == web else mark_on(file))
    [found] = files(shop).on_the_way()
    assert found.mark == 2


def test_all_of_a_folder_are_found_with_those_that_are_links(shop):
    (shop / "AGENTS.md").write_text("Use tabs.")
    (shop / "CLAUDE.md").symlink_to("AGENTS.md")
    (shop / "web" / "cart" / "CLAUDE.md").write_text("@../../AGENTS.md\nCount twice.")
    (shop / "node_modules" / "x").mkdir(parents=True)
    (shop / "node_modules" / "x" / "AGENTS.md").write_text("Somebody else's.")
    found, whole = files(shop).everywhere()
    assert whole
    assert [(each.path, each.why) for each in found] == [
        ("AGENTS.md", ""),
        ("CLAUDE.md", "same-as"),
        ("web/cart/CLAUDE.md", ""),
    ]
    [nearest] = [each for each in files(shop).on_the_way("web/cart") if each.above == "web/cart"]
    assert nearest.digest == found[-1].digest  # the same text wherever hz begins


def test_a_file_made_to_hold_hz_up_is_read_in_a_moment(shop):
    from time import process_time

    (shop / "CLAUDE.md").write_text("`" * 60_000 + " ``` ` `` " * 9_000 + "@" * 30_000)
    began = process_time()
    files(shop).on_the_way()
    assert process_time() - began < 5
