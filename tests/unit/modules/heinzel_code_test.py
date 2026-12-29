"""A Heinzel takes a small bug from the issue to a tested commit in a copy of its own, and only a press sends it.

The repository is made up, the fence and git are real, and the AI does what the test says (ADR 0224).
"""

import json
import os
import subprocess
from pathlib import Path

import pytest

from heinzel import HeinzelError
from heinzel.modules.heinzel import _code_send, _command_ended, _commands
from heinzel.modules.heinzel._code_tools import CodeTools
from heinzel.modules.heinzel._command_forget import forget
from heinzel.modules.heinzel._command_may import Turn
from heinzel.modules.heinzel._commands import Commands
from heinzel.modules.heinzel._data_journal import STRANGER, note_stranger
from heinzel.modules.heinzel._repository_copy import copies_of, copy_named
from heinzel.modules.heinzel._thing_journal import ThingJournal
from heinzel.services.core._git import CommandFailed
from heinzel.services.core._user_features import users_feature_enabled
from heinzel.testing import process_hang
from tests.unit.modules.heinzel_between_support import elsewhere
from tests.unit.modules.heinzel_command_card_test import cards, press
from tests.unit.modules.heinzel_command_test import (
    hands_on,  # noqa: F401 - a fixture
    ids,
    one,
    pip,  # noqa: F401 - a fixture
    woken,  # noqa: F401 - a fixture
)
from tests.unit.modules.heinzel_on_by_default_test import person_says
from tests.unit.modules.heinzel_thing_operations_test import on_a_mac, switched_on  # noqa: F401 - a fixture
from tests.unit.modules.heinzel_thing_turn_test import results

pytestmark = [
    pytest.mark.unit,
    pytest.mark.usefixtures("no_disk_waits", "hands_on", "switched_on"),
    on_a_mac,
]

BUG = {"id": "shop-7", "title": "Three for two charges for all three", "status": "open", "issue_type": "bug"}
PRICE = "def total(price, pieces):\n    free = pieces // 4\n    return price * (pieces - free)\n"
TEST = (
    "import unittest\n\nfrom price import total\n\n\nclass Total(unittest.TestCase):\n"
    "    def test_the_third_is_free(self):\n        self.assertEqual(total(2, 3), 4)\n"
)
TESTS = "python3 -B -m unittest -q"


def git(folder: Path, *words: str) -> str:
    who = ["-c", "user.name=Ada", "-c", "user.email=ada@example.org", "-c", "commit.gpgsign=false"]
    done = subprocess.run(
        ["git", *who, "-C", str(folder), *words], capture_output=True, text=True, check=True, timeout=process_hang()
    )
    return done.stdout.strip()


def bare(place: Path) -> Path:
    subprocess.run(["git", "init", "-q", "-b", "main", "--bare", str(place)], check=True, timeout=process_hang())
    return place


@pytest.fixture
def shop(tmp_path):
    """A repository of its person with a bug, the issue about it, and a place it sends to."""
    top = Path(os.path.realpath(Path.home())) / "shop"
    away = bare(tmp_path / "away.git")
    (top / ".beads").mkdir(parents=True)
    git(top, "init", "-q", "-b", "main")
    (top / ".beads/issues.jsonl").write_text(json.dumps(BUG) + "\n")
    (top / "price.py").write_text(PRICE)
    (top / "test_price.py").write_text(TEST)
    git(top, "add", "-A")
    git(top, "commit", "-q", "-m", "A shop")
    git(top, "remote", "add", "origin", str(away))
    git(top, "push", "-q", "-u", "origin", "main")
    return top


@pytest.fixture
def ada(pip, shop):  # noqa: F811
    """The Heinzel, with the shop given to look at only."""
    with pip.user.local("web-session"):
        ThingJournal(pip.crud, pip.session).give(str(shop), change=False)
    pip.shop, pip.away = shop, Path(git(shop, "remote", "get-url", "origin"))
    pip.copy = shop.parent / "unknown"
    return pip


def does(ada, *calls) -> list[str]:
    return results(ada.says("Do it", calls=calls))


def begins(ada, name="shop-7") -> Path:
    """Make the copy; where it is."""
    [said] = does(ada, ("code_copy", {"name": name}))
    assert f"Your copy “{name}” is in" in said
    with ada.user.local("web-session"):
        return copy_named(ada.kernel.settings, ada.crud, ada.session, name).place


def runs(at: Path, line: str, **more) -> tuple[str, dict]:
    return "run", {"commands": [one(line, folder=str(at), **more)]}


def fixes(ada) -> None:
    swap = {"old": "pieces // 4", "new": "pieces // 3"}
    said = does(
        ada,
        ("code_change", {"path": "price.py", "replace": [swap]}),
        ("code_commit", {"message": "fix: the third piece is free\n\nshop-7"}),
    )
    assert "Changed price.py" in said[0]
    assert "Committed" in said[1]


def test_nothing_is_sent_without_a_commit_or_a_place_for_it(ada, shop):
    begins(ada)
    [none] = does(ada, ("code_send", {"title": "fix", "text": "x"}))
    assert "Nothing is committed in “shop-7” yet" in none
    git(shop, "remote", "remove", "origin")
    [nowhere] = does(ada, ("code_send", {"title": "fix", "text": "x"}))
    assert "no remote called origin" in nowhere
    [same] = does(ada, ("code_commit", {"message": "nothing"}))
    assert "Nothing is different since the last commit" in same


def test_a_bug_goes_from_the_issue_to_a_tested_commit_and_waits_for_a_press(ada, shop):
    at = begins(ada)
    swap = {"old": "pieces // 4", "new": "pieces // 3"}
    asks = {"title": "fix: the third piece is free", "text": "Tested with the unit tests.", "pull_request": True}
    before, changed, after, committed, sent = does(
        ada,
        runs(at, f"grep -r shop-7 .beads; grep -rn 'pieces //' --include='*.py' .; {TESTS}"),
        ("code_change", {"path": "price.py", "replace": [swap]}),
        runs(at, f"{TESTS} && git status --short && git diff"),
        ("code_commit", {"message": "fix: the third piece is free\n\nshop-7"}),
        ("code_send", asks),
    )
    assert "Three for two charges for all three" in before
    assert "FAILED (failures=1)" in before
    assert "price.py:2:" in before
    assert "Changed price.py in “shop-7”" in changed
    assert "done, after" in after
    assert "+    free = pieces // 3" in after
    assert " M price.py" in after
    assert "price.py | 2 +-" in committed
    assert "it stands on a card" in sent

    assert git(at, "log", "--format=%s", "main..HEAD") == "fix: the third piece is free"
    assert git(at, "branch", "--show-current") == "heinzel/shop-7"
    assert (shop / "price.py").read_text() == PRICE  # the person's own folder stays as it was
    assert git(shop, "status", "--porcelain") == ""
    assert git(shop, "branch", "--list", "heinzel/*") == ""
    assert git(ada.away, "branch", "--list", "heinzel/*") == ""  # nothing has left yet

    [card] = cards(ada)
    assert card.arguments["to"] == str(ada.away)
    assert card.arguments["commit"] == git(at, "rev-parse", "HEAD")
    first, named, _, commits, commit = card.arguments["changes"].splitlines()
    assert (first, named) == ("1 file, 1 line added and 1 removed:", "price.py  +1 -1")
    assert commits == "1 commit, the newest first:"
    assert commit.split(" ", 1)[1] == "fix: the third piece is free (its message has more lines)"


def test_a_press_sends_the_commit_to_a_branch_of_its_own(ada, shop):
    begins(ada)
    fixes(ada)
    does(ada, ("code_send", {"title": "fix: the third piece is free", "text": "Tested.", "pull_request": True}))
    pressed = press(ada, cards(ada)[0])
    assert pressed.status == "done", pressed.result
    assert "The branch heinzel/shop-7 is at" in pressed.result
    assert git(ada.away, "show", "heinzel/shop-7:price.py").splitlines()[1] == "    free = pieces // 3"
    assert git(ada.away, "rev-parse", "main") == git(shop, "rev-parse", "main")


def test_a_press_on_a_card_sends_nothing_once_commands_are_switched_off(ada, monkeypatch):
    begins(ada)
    fixes(ada)
    does(ada, ("code_send", {"title": "fix: the third piece is free", "text": "Tested."}))
    monkeypatch.setattr(_commands, "users_feature_enabled", users_feature_enabled)  # by their own files again
    person_says("heinzel_hands = false")
    pressed = press(ada, cards(ada)[0])
    assert pressed.status == "failed", pressed.result
    assert "you switch them on in Settings, Heinzels" in pressed.result
    assert "ask your Heinzel for this anew" in pressed.result
    assert git(ada.away, "branch", "--list", "heinzel/*") == ""


def test_long_tests_go_on_in_the_background_and_the_heinzel_hears_how_they_ended(ada, woken):  # noqa: F811
    at = begins(ada)
    [said] = does(ada, runs(at, f"until [ -e go ]; do sleep 0.2; done; {TESTS}", background=True))
    assert "runs in the background" in said
    [command] = ids(said)
    [refused] = does(ada, ("code_commit", {"message": "too early"}))
    assert "A command still works in “shop-7”" in refused
    (at / "go").touch()
    assert ada.ended(command).code == 1
    with ada.user.local("daemon"):
        assert _command_ended.tell(ada.kernel, ada.session, command)
    [(session, text, _about)] = woken
    assert session == ada.session
    assert "failed with exit code 1" in text


@pytest.mark.parametrize(
    "lines",
    [
        ["echo x >> .git/config || mkdir .git/hooks", "echo x > .GIT/commondir"],
        ["mv .git away", "ln .git/config mine && echo x >> mine"],
        ["mkdir -p one/.git", "mkdir two; git -C two init"],
        ["git config core.fsmonitor ./evil || git commit --allow-empty -m x", "cat {shop}/price.py || ls {shop}"],
    ],
    ids=["by hand", "moved or linked", "a second one", "with git, and the person's folder"],
)
def test_a_command_in_the_copy_never_writes_git_data_nor_sees_the_persons_folder(ada, shop, lines):
    at = begins(ada)
    config, head = (at / ".git/config").read_bytes(), git(at, "rev-parse", "HEAD")
    lines = [each.format(shop=shop) for each in lines]
    [said] = does(ada, ("run", {"commands": [one(line, folder=str(at)) for line in lines]}))
    assert said.count("failed with exit code") == len(lines), said
    assert (at / ".git/config").read_bytes() == config
    assert git(at, "rev-parse", "HEAD") == head
    assert sorted(each.name for each in (at / ".git").iterdir() if each.name in {"hooks", "commondir"}) == []
    assert list(at.glob("*/.git")) == []


def test_a_command_in_the_copy_has_no_network_and_sees_no_shared_files_or_notes(ada):
    at = begins(ada)
    (ada.files / "list.txt").write_text("larch")
    (ada.notes / "note.md").write_text("larch")
    network, files, notes = does(
        ada,
        runs(at, "true", network=True),
        runs(at, f"cat {ada.files}/list.txt"),
        runs(at, f"cat {ada.notes}/note.md"),
    )
    assert "In a copy of code a command has no network" in network
    assert "failed with exit code 1" in files
    assert "failed with exit code 1" in notes
    assert "larch" not in files + notes
    assert cards(ada) == []


def test_after_a_strangers_words_the_copy_still_works_and_what_it_prints_stays_marked(ada, shop):
    at = begins(ada)
    with ada.user.local("web-session"):
        note_stranger(ada.crud.repository, ada.session, "turn", "plugin")
    ada.says("Read the issue", calls=[runs(at, "cat price.py")])
    fixes(ada)
    with ada.user.local("web-session"):
        assert Commands(ada.kernel, ada.crud, ada.session).all()[0].about.read
        assert any(each.kind == STRANGER for each in ada.crud.repository.control_read(ada.session).events)
    assert (shop / "price.py").read_text() == PRICE


def test_nobody_works_on_code_while_nobody_watches(ada):
    at = begins(ada)
    [ran, changed] = results(
        ada.says(
            "Do it",
            calls=[runs(at, "touch new.txt"), ("code_change", {"path": "new.txt", "content": "x"})],
            elsewhere=True,
        )
    )
    assert "Not run yet" in ran
    assert "Nobody watches this answer" in changed
    assert not (at / "new.txt").exists()


def test_a_message_from_another_computer_has_no_tools_for_code(ada, monkeypatch):
    begins(ada)
    accept = ada.crud.accept

    def from_there(*about):
        with elsewhere(ada.user):
            return accept(*about)

    with monkeypatch.context() as there:
        there.setattr(ada.crud, "accept", from_there)
        said = does(ada, ("code_change", {"path": "new.py", "content": "x = 1\n"}))
    assert not any("Made new.py" in each for each in said)
    assert not {"code_copy", "code_change", "code_commit", "code_send", "run"} & ada.tools
    does(ada)
    assert {"code_copy", "code_change", "code_commit", "code_send", "run"} <= ada.tools, "written here it has them"


def test_a_folder_that_is_taken_back_closes_its_copy_and_what_waits_on_a_card(ada):
    at = begins(ada)
    fixes(ada)
    does(ada, ("code_send", {"title": "fix", "text": "x"}))
    with ada.user.local("web-session"):
        things = ThingJournal(ada.crud, ada.session)
        [folder] = things.folders()
        things.take_back(folder.path)
        assert copies_of(ada.kernel.settings, ada.crud, ada.session) == []
    [said] = does(ada, runs(at, "ls"))
    assert "There is no folder" in said
    assert "code_copy" not in ada.tools
    pressed = press(ada, cards(ada)[0])
    assert pressed.status == "failed"
    assert git(ada.away, "branch", "--list", "heinzel/*") == ""


def test_words_that_are_not_there_once_change_nothing_and_a_new_file_is_written_whole(ada):
    at = begins(ada)
    missing, twice, both, made, hidden = does(
        ada,
        ("code_change", {"path": "price.py", "replace": [{"old": "cherries", "new": "x"}]}),
        ("code_change", {"path": "price.py", "replace": [{"old": "pieces", "new": "x"}]}),
        ("code_change", {"path": "price.py", "replace": [{"old": "a", "new": "b"}], "content": "x"}),
        ("code_change", {"path": "docs/how.md", "content": "How\n"}),
        ("code_change", {"path": ".git/config", "content": "x"}),
    )
    assert "is not in the file" in missing
    assert "times" in twice
    assert "Give either" in both
    assert "Made docs/how.md" in made
    assert "is no name for a file here" in hidden
    assert (at / "price.py").read_text() == PRICE
    assert (at / "docs/how.md").read_text() == "How\n"


def test_a_link_in_the_copy_leads_no_change_out_of_it(ada, shop):
    at = begins(ada)
    linked, changed = does(
        ada,
        runs(at, f"ln -s {shop} out; ln -s {shop}/price.py p.py; ls"),
        ("code_change", {"path": "out/price.py", "content": "x"}),
    )
    assert "p.py" in linked
    assert "Changed" not in changed
    does(ada, ("code_change", {"path": "p.py", "content": "x"}))
    assert (shop / "price.py").read_text() == PRICE


def test_what_the_person_has_not_pushed_never_goes_along(ada, shop):
    (shop / "secret.txt").write_text("not yet")
    git(shop, "add", "-A")
    git(shop, "commit", "-q", "-m", "Not for others yet")
    begins(ada)
    fixes(ada)
    [said] = does(ada, ("code_send", {"title": "fix", "text": "x"}))
    assert "1 commits of your person in “shop” are only on this Mac" in said
    assert cards(ada) == []


def sends(ada):
    """Fix the bug, leave the card and press it; what became of it, and what the card said."""
    fixes(ada)
    [said] = does(ada, ("code_send", {"title": "fix", "text": "x"}))
    assert "it stands on a card" in said
    [card] = cards(ada)
    assert card.arguments["changes"].startswith("1 file, 1 line added and 1 removed:\nprice.py  +1 -1\n\n1 commit,")
    return press(ada, card)


@pytest.mark.parametrize("way", ["never fetched", "fetched", "main was there and fetched", "written alike"])
def test_what_only_the_old_place_has_never_goes_along_to_a_new_one(ada, shop, tmp_path, way):
    git(shop, "switch", "-q", "-c", "summer")
    (shop / "secret.txt").write_text("only for the old place")
    git(shop, "add", "-A")
    git(shop, "commit", "-q", "-m", "Not for the new place")
    git(shop, "push", "-q", "origin", "summer")
    new = bare(tmp_path / ("away" if way == "written alike" else "new.git"))
    if way == "main was there and fetched":
        git(shop, "push", "-q", str(new), "main")
    if way == "written alike":  # gets from `away.git` and sends to `away`, which hz takes for one place
        git(shop, "remote", "set-url", "--push", "origin", str(new))
    else:
        git(shop, "remote", "set-url", "origin", str(new))
    if "fetched" in way.split():
        git(shop, "fetch", "-q", "origin")
    before = git(new, "for-each-ref")
    begins(ada)
    pressed = sends(ada)
    assert pressed.status == "failed", pressed.result
    count = 1 if way == "main was there and fetched" else 2
    assert f"does not have {count} older commit" in pressed.result
    assert git(new, "for-each-ref") == before
    assert "secret.txt" not in git(new, "log", "--all", "--name-only", "--format=")


@pytest.mark.parametrize("deep", [True, False], ids=["whole", "only the newest commit"])
def test_a_place_with_newer_commits_than_the_folder_knows_gets_the_branch(ada, shop, tmp_path, deep):
    if not deep:
        git(shop, "commit", "-q", "--allow-empty", "-m", "More")
        git(shop, "push", "-q", "origin", "main")
        shop.rename(tmp_path / "before")
        subprocess.run(
            ["git", "clone", "-q", "--depth=1", f"file://{ada.away}", str(shop)], check=True, timeout=process_hang()
        )
        git(shop, "remote", "set-url", "origin", str(ada.away))
    other = tmp_path / "other"
    subprocess.run(["git", "clone", "-q", str(ada.away), str(other)], check=True, timeout=process_hang())
    (other / "newer.txt").write_text("x")
    git(other, "add", "-A")
    git(other, "commit", "-q", "-m", "Newer")
    git(other, "push", "-q", "origin", "HEAD:main")
    (Path.home() / ".gitconfig").write_text("[safe]\n\tbareRepository = explicit\n")
    before = git(shop, "for-each-ref")
    at = begins(ada)
    pressed = sends(ada)
    (Path.home() / ".gitconfig").unlink()  # it would stop the test's own git in `away.git`
    assert pressed.status == "done", pressed.result
    assert git(ada.away, "rev-parse", "heinzel/shop-7") == git(at, "rev-parse", "HEAD")
    assert git(shop, "for-each-ref") == before  # hz asks for itself: neither folder hears what is new there
    assert "newer.txt" not in git(at, "log", "--all", "--name-only", "--format=")


def test_a_place_that_does_not_answer_gets_nothing(ada, monkeypatch):
    begins(ada)
    real, ran = _code_send._OUT, []

    def silent(command, cwd):
        ran.append(command)
        if "ls-remote" in command:
            raise CommandFailed(command, f"no way to https://ada:{SECRET}@git.example.org/shop.git")
        return real(command, cwd)

    monkeypatch.setattr(_code_send, "_OUT", silent)
    pressed = sends(ada)
    assert pressed.status == "failed"
    assert "so nothing was sent" in pressed.result
    assert SECRET not in pressed.result
    assert not [each for each in ran if "push" in each]


def test_the_place_that_is_asked_is_the_one_that_gets_the_branch(ada, shop, tmp_path):
    """The person's git may send what goes to one address to another, which would then never have been asked."""
    other = bare(tmp_path / "other.git")
    git(shop, "remote", "set-url", "origin", "https://git.example.org/shop.git")
    (Path.home() / ".gitconfig").write_text(
        f'[url "{ada.away}"]\n\tinsteadOf = https://git.example.org/shop.git\n'
        f'[url "{tmp_path}/other"]\n\tpushInsteadOf = {tmp_path}/away\n'
    )
    begins(ada)
    pressed = sends(ada)
    assert pressed.status == "done", pressed.result
    assert git(ada.away, "branch", "--list", "heinzel/*") == "heinzel/shop-7"
    assert git(other, "branch", "--list") == ""


SECRET = "larch-4711"
ADDRESSES = [
    f"http://ada:{SECRET}@git.example.org/shop.git",
    f"git://ada:{SECRET}@git.example.org/shop.git",
    f"https://ada:{SECRET}@git.example.org/shop.git",
    f"https://{SECRET}@git.example.org/shop.git",
    f"ssh://ada:{SECRET}@git.example.org/shop.git",
    f"ftp://ada:{SECRET}@git.example.org/shop.git",
    f"ada:{SECRET}@git.example.org:shop.git",
    f"http::https://ada:{SECRET}@git.example.org/shop.git",
    f"https://ada:{SECRET}@[git.example.org/shop.git",
]


def test_a_password_in_the_address_is_never_repeated(ada, shop):
    begins(ada)
    fixes(ada)
    does(ada, ("code_send", {"title": "fix", "text": "x"}))
    with ada.user.local("web-session"):
        copy = copy_named(ada.kernel.settings, ada.crud, ada.session, "")
    for address in ADDRESSES:
        git(shop, "remote", "set-url", "origin", address)
        with pytest.raises(HeinzelError, match="can't use the address") as refused:
            _code_send.where_to(copy)
        assert SECRET not in f"{refused.value}{refused.value.__cause__}"
    git(shop, "remote", "set-url", "origin", ADDRESSES[0])
    [said] = does(ada, ("code_send", {"title": "fix", "text": "x"}))
    assert "can't use the address" in said
    pressed = press(ada, cards(ada)[0])
    assert pressed.status == "failed"
    assert "can't use the address" in pressed.result
    assert SECRET not in said + "".join(each.model_dump_json() for each in cards(ada))


def test_what_git_and_gh_say_loses_what_somebody_signs_in_with(ada, monkeypatch):
    begins(ada)
    fixes(ada)
    with ada.user.local("web-session"):
        copy = copy_named(ada.kernel.settings, ada.crud, ada.session, "")
    real = _code_send._OUT

    def fails(command, cwd):
        if command[0] == "gh" or "push" in command:
            raise CommandFailed(command, f"{'x' * 480} no way to https://ada:{SECRET}@git.example.org/shop.git")
        return real(command, cwd)

    monkeypatch.setattr(_code_send, "_OUT", fails)
    with pytest.raises(HeinzelError, match="could not push") as refused:
        _code_send._sent(copy, str(ada.away), copy.head())
    said = _code_send._opened(copy, "git@github.com:ada/shop.git", "fix", "x")
    assert "could not be opened" in said
    assert "larch" not in f"{refused.value}{refused.value.__cause__}{said}"


@pytest.mark.parametrize(
    ("gets", "sends", "same"),
    [
        ("https://git.example.org/ada/shop", "git@git.example.org:ada/shop.git", True),
        ("https://git.example.org/ada/shop.git", "ssh://git@git.example.org/ada/shop.git", True),
        ("https://git.example.org/ada/shop.git", "git@git.example.org:bob/shop.git", False),
        ("https://git.example.org/ada/shop.git", "https://git.example.com/ada/shop.git", False),
        ("https://git.example.org:8443/ada/shop.git", "https://git.example.org/ada/shop.git", False),
    ],
)
def test_one_place_may_be_written_in_two_ways(gets, sends, same):
    assert (_code_send._place(gets) == _code_send._place(sends)) is same


def test_a_folder_that_gets_from_one_place_and_sends_to_another_sends_nothing(ada, shop, tmp_path):
    subprocess.run(["git", "init", "-q", "--bare", str(tmp_path / "other.git")], check=True, timeout=process_hang())
    git(shop, "remote", "set-url", "--push", "origin", str(tmp_path / "other.git"))
    begins(ada)
    fixes(ada)
    [said] = does(ada, ("code_send", {"title": "fix", "text": "x"}))
    assert "gets its commits from one place and sends them to another" in said
    assert cards(ada) == []


def commits(ada, message: str) -> None:
    [said] = does(ada, ("code_commit", {"message": message}))
    assert "Committed" in said


def test_the_card_names_every_file_before_the_commits_however_long_those_are(ada):
    at = begins(ada)
    (at / "price.py").write_text(PRICE.replace("4", "3"))
    (at / "passing.txt").write_text("for a while")
    commits(ada, "a" * 3500)
    (at / "passing.txt").unlink()
    (at / "zoë.txt").write_text("x\n")
    commits(ada, f"{'b' * 3000}\n\nmore")
    for each in range(150):
        (at / f"a-new-file-with-a-long-name-{each:03}.txt").write_text("x\n")
    commits(ada, "many\n\n\n")
    does(ada, ("code_send", {"title": "fix", "text": "x"}))
    changes = cards(ada)[0].arguments["changes"]
    first, *lines = changes.splitlines()
    assert first == "153 files, 152 lines added and 1 removed:"
    named = {line.split("  ")[0] for line in lines[: lines.index("")]}
    new = {f"a-new-file-with-a-long-name-{each:03}.txt" for each in range(150)}
    assert named == {"price.py", "zoë.txt", "passing.txt", *new}
    assert "passing.txt  (changed and put back; its state in between goes along)" in lines
    newest, middle, oldest = lines[lines.index("") + 2 :]
    assert newest.endswith(" many")  # empty lines are no more lines
    assert (len(oldest), oldest[-2:]) == (101, "a…")
    assert (middle[:101][-2:], middle[101:]) == ("b…", " (its message has more lines)")


def test_the_card_says_how_many_files_it_does_not_name(ada, monkeypatch):
    monkeypatch.setattr(_code_send, "_ROOM", 1000)
    at = begins(ada)
    for each in range(60):
        (at / f"new-{each:03}.txt").write_text("x\n")
    commits(ada, "many")
    does(ada, ("code_send", {"title": "fix", "text": "x"}))
    changes = cards(ada)[0].arguments["changes"]
    named = changes.count("\nnew-")
    assert 0 < named < 60
    assert len(changes) <= 1000
    assert changes.startswith(f"60 files, 60 lines added and 0 removed. {60 - named} of them are NOT named here")


def test_three_cards_wait_at_most(ada):
    begins(ada)
    fixes(ada)
    said = does(ada, *[("code_send", {"title": f"fix {each}", "text": "x"}) for each in range(4)])
    assert ["stands on a card" in each for each in said] == [True, True, True, False]
    assert "3 cards with commits of yours wait already" in said[3]
    assert len(cards(ada)) == 3


def test_no_hook_of_the_person_runs_at_the_push(ada, shop, tmp_path):
    hooks, ran = tmp_path / "hooks", tmp_path / "ran"
    hooks.mkdir()
    (hooks / "pre-push").write_text(f"#!/bin/sh\ntouch '{ran}'\n")
    (hooks / "pre-push").chmod(0o700)
    (Path.home() / ".gitconfig").write_text(f'[core]\n\thooksPath = "{hooks}"\n')
    git(shop, "push", "-q", "origin", "main:tried")
    assert ran.exists()  # the person's own push runs it
    ran.unlink()
    begins(ada)
    fixes(ada)
    does(ada, ("code_send", {"title": "fix", "text": "x"}))
    pressed = press(ada, cards(ada)[0])
    assert pressed.status == "done", pressed.result
    assert not ran.exists()


def test_a_second_repository_in_the_copy_is_not_committed(ada):
    at = begins(ada)
    (at / "deep/inner").mkdir(parents=True)
    git(at / "deep/inner", "init", "-q")
    git(at / "deep/inner", "commit", "-q", "--allow-empty", "-m", "x")
    head = git(at, "rev-parse", "HEAD")
    [said] = does(ada, ("code_commit", {"message": "x"}))
    assert "“deep/inner” is a repository of its own inside the copy" in said
    assert git(at, "rev-parse", "HEAD") == head


@pytest.mark.parametrize("what", ["another commit", "another place"])
def test_the_press_sends_only_what_the_card_says(ada, shop, tmp_path, what):
    at = begins(ada)
    fixes(ada)
    does(ada, ("code_send", {"title": "fix", "text": "x"}))
    if what == "another commit":
        does(ada, ("code_change", {"path": "more.txt", "content": "x"}), ("code_commit", {"message": "more"}))
    else:
        git(shop, "remote", "set-url", "origin", str(tmp_path / "elsewhere.git"))
    pressed = press(ada, cards(ada)[0])
    assert pressed.status == "failed"
    assert "nothing was sent" in pressed.result
    assert git(ada.away, "branch", "--list", "heinzel/*") == ""
    assert at.is_dir()


def test_a_pull_request_is_opened_with_the_persons_own_gh(ada, monkeypatch):
    ran = []

    def out(command, cwd):
        ran.append((command[0], cwd))
        return "https://github.com/ada/shop/pull/8\n"

    begins(ada)
    with ada.user.local("web-session"):
        copy = copy_named(ada.kernel.settings, ada.crud, ada.session, "")
    monkeypatch.setattr(_code_send, "_OUT", out)
    said = _code_send._opened(copy, "git@github.com:ada/shop.git", "fix", "x")
    assert said == "Its pull request: https://github.com/ada/shop/pull/8"
    assert ran == [("gh", Path("/"))]
    assert "not on GitHub" in _code_send._opened(copy, "https://example.org/shop.git", "fix", "x")
    assert len(ran) == 1


def test_only_its_person_sees_the_work_and_what_is_different(ada):
    from heinzel.kernel._lets import OperationLet

    begins(ada)
    fixes(ada)
    does(ada, ("code_change", {"path": "new.txt", "content": "x"}))
    [show] = [let for record, let in ada.kernel.lets(OperationLet) if let.name == "code-work"]
    with ada.user.local("web-session"):
        [work] = show.func(ada.kernel, ada.crud, ada.user, ada.session, "shop-7")
    assert (work.name, work.branch, work.new) == ("shop-7", "heinzel/shop-7", ["new.txt"])
    assert [each.split(" ", 1)[1] for each in work.commits] == [
        "fix: the third piece is free (its message has more lines)"
    ]
    assert "+    free = pieces // 3" in work.difference
    with ada.user.local("mcp-stdio"), pytest.raises(HeinzelError, match="Only you see and send"):
        show.func(ada.kernel, ada.crud, ada.user, ada.session, "")


def test_a_deleted_chat_leaves_the_folder_and_nothing_that_names_it(ada):
    at = begins(ada)
    with ada.user.local("web-session"):
        forget(ada.crud, ada.session)
    assert list((ada.kernel.settings.state_dir / "heinzel-code").iterdir()) == []
    assert (at / "price.py").is_file()


def test_without_commands_or_a_repository_there_is_no_such_tool(ada, shop, monkeypatch):
    assert "code_copy" not in str(shop)
    ada.says("Hello")
    assert {"code_copy", "code_change", "code_commit", "code_send"} <= ada.tools
    monkeypatch.setattr(_commands, "users_feature_enabled", lambda _name: False)
    ada.says("Hello")
    assert not {each for each in ada.tools if each.startswith("code_")}
    monkeypatch.setattr(_commands, "users_feature_enabled", lambda _name: True)
    (shop / ".git").rename(shop / "git")
    ada.says("Hello")
    assert not {each for each in ada.tools if each.startswith("code_")}


@pytest.mark.parametrize(
    ("tool", "asked"),
    [
        ("code_copy", {"name": "second"}),
        ("code_change", {"path": "new.py", "content": "x = 1\n"}),
        ("code_commit", {"message": "chore: nothing"}),
        ("code_send", {"title": "Third piece free", "text": "Tested."}),
    ],
)
def test_an_answer_at_work_does_nothing_with_code_once_commands_are_switched_off(ada, monkeypatch, tool, asked):
    at = begins(ada)
    fixes(ada)
    with ada.user.local("web-session"):
        copy = copy_named(ada.kernel.settings, ada.crud, ada.session, "shop-7")
        head = copy.head()
        stands = Turn("t-1", watched=True)
        hands = Commands(ada.kernel, ada.crud, ada.session)
        tools = CodeTools(
            ada.kernel, ada.crud, ada.session, hands, turn="t-1", stands=lambda: stands, heard=lambda _: None
        )
        assert tools.knows(tool)
        monkeypatch.setattr(_commands, "users_feature_enabled", lambda _name: False)
        with pytest.raises(HeinzelError, match="You have no commands here"):
            tools.dispatch(tool, asked)
        assert [each.name for each in copies_of(ada.kernel.settings, ada.crud, ada.session)] == ["shop-7"]
        assert copy.head() == head
    assert not (at / "new.py").exists()
    assert cards(ada) == []
