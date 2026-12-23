"""The release-branch cut of a candidate (ADR 0114): base, version, stamp, Publish's check, and the push switch."""

import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml

from heinzel.testing import process_hang, scaled

pytestmark = pytest.mark.unit
ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location("release_cut", ROOT / "scripts/release_cut.py")
assert SPEC
assert SPEC.loader
cut = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = cut
SPEC.loader.exec_module(cut)
WORKFLOW = ROOT / ".github/workflows/candidate.yml"
FLOOR = cut.script("pypi_release").FLOOR
SECTION = (
    "\n## [{v}](https://github.com/helmut-hoffer-von-ankershoffen/heinzel/releases/tag/v{v}) - 2026-12-20 12:00 UTC\n"
    "\n\n### ✨ Features\n\n- **release:** Cut a candidate on its branch ([abc1234](https://example.invalid/c))\n"
)


# ------------------------------------------------------------------------------------------------ the version
@pytest.mark.parametrize(
    ("tags", "current", "expected"),
    [
        ([], "0.0.0", "0.0.1rc1"),
        (["v0.9.98", "v0.9.99rc15", "v0.9.99rc16"], "0.9.99rc16", "0.9.99rc17"),
        (["v0.9.98", "v0.9.99rc9", "v0.9.99rc10"], "0.9.99rc9", "0.9.99rc11"),  # numeric, never by text
        (["v0.9.98", "v0.9.99rc3", "v0.9.99"], "0.9.99", "0.9.100rc1"),  # a final ends its candidates
        (["v0.9.98", "nightly-v0.9.99.dev4", "v0.9.99rc1-probe", "v0.9.99rc1"], "0.9.99rc1", "0.9.99rc2"),
    ],
)
def test_the_next_candidate_counts_from_the_release_tags(tags, current, expected):
    assert cut.next_version(tags, current) == expected


@pytest.mark.parametrize(
    ("branches", "expected"),
    [
        (["release/v0.9.99rc17"], "0.9.99rc18"),  # pushed without its tag: the number is taken all the same
        (["release/v0.9.99rc17", "release/v0.9.99rc16"], "0.9.99rc18"),
        (["release/v0.9.100"], "0.9.99rc17"),  # a final's release pull request branch is no candidate number
        (["release/v0.7.3", "release/topic"], "0.9.99rc17"),
    ],
)
def test_a_release_branch_without_its_tag_counts_as_a_taken_number(branches, expected):
    assert cut.next_version(["v0.9.98", "v0.9.99rc16"], "0.9.99rc16", branches) == expected


def test_a_base_at_or_past_the_next_candidate_is_refused():
    with pytest.raises(cut.CutError, match="not above it"):
        cut.next_version(["v0.9.98", "v0.9.99rc2"], "0.9.99rc3")
    with pytest.raises(cut.CutError, match="not above it"):
        cut.next_version(["v0.9.98", "v0.9.99rc2"], "0.9.99")


# ------------------------------------------------------------------------------------------------ a Core-shaped repo
RELEASE_FILES = (
    *cut.STAMPED,
    cut.CHANGELOG,
    "copier.yml",
    "src/heinzel/heads/_release_source.py",
    "scripts/pypi_release.py",
)
PIN = "0.9.99rc16"
ROW = re.compile(r'^    "([^"]+)": \("ui", "serve"\),\n', re.MULTILINE)
HEADING = re.compile(r"^## \[([^\]]+)\]\(", re.MULTILINE)


def newer(version: str) -> bool:
    try:
        return cut.order(f"v{version}") > cut.order(f"v{PIN}")
    except ValueError:
        return False


def unstamped(name: str, data: bytes) -> bytes:
    """Core's real release file as main held it at PIN: whatever the checkout is (main, a stamped release tree)."""
    if name == cut.CHANGELOG:  # drop every section above PIN
        text = data.decode()
        starts = [(found.start(), found[1]) for found in HEADING.finditer(text)]
        ends = [start for start, _ in starts[1:]] + [len(text)]
        for (start, version), end in reversed(list(zip(starts, ends, strict=True))):
            if newer(version):
                text = text[:start] + text[end:]
        return text.encode()
    if name == "scripts/acceptance/run_acceptance.py":  # drop the acceptance rows above PIN
        return ROW.sub(lambda row: "" if newer(row[1]) else row[0], data.decode()).encode()
    if name in cut.STAMPED:  # pin the version
        now = cut.script("release_source").project_version((ROOT / "pyproject.toml").read_bytes())
        return data.replace(f'"{now}"'.encode(), f'"{PIN}"'.encode())
    return data


def test_the_fixture_is_unstamped_at_the_pin_on_a_stamped_tree():
    """A release pull request's tree (stamped past PIN) gives the same fixture shape as main."""
    table = 'FOREGROUND_UI = {\n    "0.9.99rc16": ("ui", "serve"),\n    "0.9.99rc17": ("ui", "serve"),\n}\n'
    acceptance = unstamped("scripts/acceptance/run_acceptance.py", table.encode()).decode()
    assert acceptance == 'FOREGROUND_UI = {\n    "0.9.99rc16": ("ui", "serve"),\n}\n'
    log = "# Changelog\n\n" + "".join(SECTION.format(v=v).lstrip("\n") for v in ("0.9.99rc18", "0.9.99rc17", PIN))
    assert [found[1] for found in HEADING.finditer(unstamped(cut.CHANGELOG, log.encode()).decode())] == [PIN]


def git_in(root):
    git_path = shutil.which("git")
    assert git_path

    def git(*args):
        return subprocess.run(
            [git_path, *args], cwd=root, check=True, capture_output=True, text=True, timeout=scaled(15)
        ).stdout.strip()

    return git


@pytest.fixture(scope="module")
def main_at_pin(tmp_path_factory):
    """main with Core's real release files at 0.9.99rc16 and one reviewed change after the floor; and that floor."""
    root = tmp_path_factory.mktemp("main")
    git = git_in(root)
    git("init", "--initial-branch=main")
    git("config", "user.name", "Fixture")
    git("config", "user.email", "fixture@example.invalid")
    git("config", "tag.gpgSign", "false")
    git("config", "commit.gpgSign", "false")
    rule = cut.script("release_source")
    for name in RELEASE_FILES:
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_bytes(unstamped(name, (ROOT / name).read_bytes()))
    assert rule.project_version((root / "pyproject.toml").read_bytes()) == PIN
    git("add", ".")
    git("commit", "-m", "chore(release): v0.9.99rc16 (#1401)")
    git("tag", "-a", "v0.9.99rc16", "-m", "v0.9.99rc16")
    floor = git("rev-parse", "HEAD")
    checker = root / "scripts/pypi_release.py"  # Publish's own copy at the tag names this main's floor too
    checker.write_text(checker.read_text(encoding="utf-8").replace(FLOOR, floor))
    (root / "feature.py").write_text("code = 1\n")
    git("add", ".")
    git("commit", "-m", "feat(web): a reviewed change (#1402)")
    git("update-ref", "refs/remotes/origin/main", "HEAD")
    return root, floor


@pytest.fixture
def repo(main_at_pin, tmp_path, monkeypatch):
    """A test's own copy of `main_at_pin`: making it with git each time was most of what these tests cost."""
    source, floor = main_at_pin
    shutil.copytree(source, tmp_path, dirs_exist_ok=True)
    monkeypatch.setattr(cut.script("pypi_release"), "FLOOR", floor)
    return tmp_path, git_in(tmp_path)


def stamp_and_tag(root, git, version="0.9.99rc17", generated=None):
    base = git("rev-parse", "HEAD")
    text = cut.section(generated or SECTION.format(v=version), version, f"Release candidate {version}.")
    written = cut.stamp(root, version, text)
    git("commit", "--all", "-m", f"chore(release): v{version}")
    git("tag", "-a", f"v{version}", "-m", f"v{version}")
    git("update-ref", f"refs/remotes/origin/release/v{version}", "HEAD")
    return base, written


def test_a_stamp_on_the_base_passes_the_publish_release_source_check(repo):
    root, git = repo
    base, written = stamp_and_tag(root, git)
    assert written == [*cut.STAMPED, cut.CHANGELOG]
    assert cut.verify(root, "v0.9.99rc17", base) == git("rev-parse", "HEAD")
    assert git("diff", "--name-only", base, "HEAD").split() == sorted(written)  # copier.yml keeps the last final
    changelog = (root / cut.CHANGELOG).read_text(encoding="utf-8")
    assert changelog.index("## [0.9.99rc17]") < changelog.index("## [0.9.99rc16]")
    assert "\n\nRelease candidate 0.9.99rc17.\n\n### ✨ Features\n" in changelog
    done = subprocess.run(
        [sys.executable, "-I", "scripts/pypi_release.py", "checkout", "v0.9.99rc17"],  # as Publish runs it, in the tag
        cwd=root,
        capture_output=True,
        text=True,
        timeout=scaled(30),
        check=False,
    )
    assert done.returncode == 0, done.stderr  # Publish's own command, from the tagged tree, admits the stamp
    assert done.stdout.strip() == f"commit={git('rev-parse', 'HEAD')}"


def test_the_tail_and_the_next_cut_read_a_tagged_candidate_from_main_without_its_stamp(repo):
    """The stamp stays on its release branch: what reads the candidate later has main's tree, which never names it."""
    root, git = repo
    first = (
        SECTION.format(v="0.9.99rc17").rstrip()
        + "\n- *(web)* A reviewed change ([#1402](https://example.invalid/1402))\n"
    )
    stamp_and_tag(root, git, "0.9.99rc17", first)
    harness = root / "scripts/acceptance/run_acceptance.py"

    def isolated(code):
        return subprocess.run(
            [sys.executable, "-I", "-c", code, str(harness)],
            capture_output=True,
            text=True,
            timeout=scaled(30),
            check=False,
        )

    judge = "import runpy, sys; print(runpy.run_path(sys.argv[1])['foreground_ui_command']('0.9.99rc17'))"
    listed = "import runpy, sys; print(runpy.run_path(sys.argv[1])['check_release_ui'](['0.9.99rc17']))"
    assert isolated(listed).returncode == 0  # the tag's own tree lists it: publication requires that
    git("checkout", "--quiet", "--detach", "refs/remotes/origin/main")
    for name in (*cut.STAMPED, cut.CHANGELOG):
        assert "0.9.99rc17" not in (root / name).read_text(encoding="utf-8")
    judged = isolated(judge)
    assert judged.stdout.strip() == "('ui', 'serve')", judged.stderr  # acceptance, on main
    assert isolated(listed).returncode == 1  # main's tree still cannot publish it

    (root / "feature.py").write_text("code = 2\n")
    git("commit", "--all", "-m", "fix(web): the next change (#1403)")
    git("update-ref", "refs/remotes/origin/main", "HEAD")
    planned = cut.plan(root, git("rev-parse", "HEAD"), git("tag", "--list").split())
    assert planned is not None
    assert (planned["version"], planned["current"]) == ("0.9.99rc18", PIN)
    both = first.replace("rc17", "rc18") + "- *(web)* The next change ([#1403](https://example.invalid/1403))\n"
    stamp_and_tag(root, git, "0.9.99rc18", both)
    notes = subprocess.run(
        [sys.executable, "-I", str(ROOT / "scripts/release_notes.py"), "v0.9.99rc18"],
        cwd=root,
        capture_output=True,
        text=True,
        timeout=scaled(30),
        check=False,
    )
    assert notes.returncode == 0, notes.stderr
    assert "new since v0.9.99rc17" in notes.stdout  # read from the tag, not the older section main has
    assert "#1403" in notes.stdout
    assert "#1402" not in notes.stdout


def test_a_stamp_that_changes_code_is_refused(repo):
    root, git = repo
    base = git("rev-parse", "HEAD")
    cut.stamp(root, "0.9.99rc17", cut.section(SECTION.format(v="0.9.99rc17"), "0.9.99rc17", "Candidate."))
    (root / "feature.py").write_text("code = 2\n")
    git("commit", "--all", "-m", "chore(release): v0.9.99rc17")
    git("tag", "-a", "v0.9.99rc17", "-m", "v0.9.99rc17")
    git("update-ref", "refs/remotes/origin/release/v0.9.99rc17", "HEAD")
    with pytest.raises(cut.CutError, match=r"feature\.py, which is not a release file"):
        cut.verify(root, "v0.9.99rc17", base)


def test_a_stamp_on_another_base_is_refused(repo):
    root, git = repo
    stamp_and_tag(root, git)
    with pytest.raises(cut.CutError, match="not 000000000"):
        cut.verify(root, "v0.9.99rc17", "0" * 40)


def test_a_stamp_without_its_release_branch_is_refused(repo):
    root, git = repo
    base, _ = stamp_and_tag(root, git)
    git("update-ref", "-d", "refs/remotes/origin/release/v0.9.99rc17")
    with pytest.raises(cut.CutError, match="does not point at the tagged commit"):
        cut.verify(root, "v0.9.99rc17", base)


@pytest.mark.parametrize("tag", ["v0.9.99", "v0.9.99rc0", "0.9.99rc17", "v0.9.99rc17-x"])
def test_verify_refuses_a_tag_that_is_no_candidate(repo, tag):
    root, git = repo
    head = git("rev-parse", "HEAD")
    with pytest.raises(cut.CutError, match="not a release candidate tag"):
        cut.verify(root, tag, head)


def test_the_stamp_needs_a_clean_base(repo):
    root, _ = repo
    (root / "feature.py").write_text("code = 3\n")
    with pytest.raises(cut.CutError, match="not clean"):
        cut.stamp(root, "0.9.99rc17", cut.section(SECTION.format(v="0.9.99rc17"), "0.9.99rc17", "Candidate."))


@pytest.mark.parametrize(
    ("generated", "intro", "match"),
    [
        (SECTION.format(v="0.9.99rc18"), "Candidate.", "did not write one section"),
        (SECTION.format(v="0.9.99rc17") + "\n## [0.9.98](x) - y\n", "Candidate.", "did not write one section"),
        (SECTION.format(v="0.9.99rc17"), "two\nlines", "one plain line"),
        (SECTION.format(v="0.9.99rc17"), "## a heading", "one plain line"),
        (SECTION.format(v="0.9.99rc17"), " ", "one plain line"),
    ],
)
def test_the_changelog_section_is_one_section_of_this_version(generated, intro, match):
    with pytest.raises(cut.CutError, match=match):
        cut.section(generated, "0.9.99rc17", intro)


def test_a_control_character_in_the_section_is_refused_by_the_rule(repo):
    root, _ = repo
    text = cut.section(SECTION.format(v="0.9.99rc17").replace("Cut a", "Cut\u202ea"), "0.9.99rc17", "Candidate.")
    with pytest.raises(cut.CutError, match="plain text"):
        cut.stamp(root, "0.9.99rc17", text)


def test_nothing_is_cut_when_the_newest_release_holds_the_base(repo):
    root, git = repo
    tags = ["v0.9.99rc16"]
    head = git("rev-parse", "HEAD")
    assert cut.plan(root, head, tags) == {
        "base": head,
        "current": "0.9.99rc16",
        "version": "0.9.99rc17",
        "tag": "v0.9.99rc17",
        "branch": "release/v0.9.99rc17",
        "intro": f"Release candidate 0.9.99rc17, cut from main at {head[:9]}.",
    }
    assert cut.plan(root, git("rev-parse", "HEAD^"), tags) is None  # the rc16 commit on main itself
    stamp_and_tag(root, git)  # rc17 on its branch: its base is the stamp's parent, not the stamp
    assert cut.newest_base(root, [*tags, "v0.9.99rc17"]) == head
    assert cut.plan(root, head, [*tags, "v0.9.99rc17"]) is None


# ------------------------------------------------------------------------------------------------ plain numbers
def test_a_plain_candidate_is_planned_stamped_and_verified_only_while_beta_is_named(repo):
    root, git = repo
    git("tag", "-a", "v0.9.99", "-m", "v0.9.99", "HEAD^")
    head = git("rev-parse", "HEAD")
    found = cut.plan(root, head, ["v0.9.99rc16", "v0.9.99"], ["release/v0.9.100"], plain=True)
    assert (
        found
        == {
            "base": head,
            "current": "0.9.99rc16",
            "version": "0.9.101",  # release/v0.9.100 used its number up
            "tag": "v0.9.101",
            "branch": "release/v0.9.101",
            "intro": f"Version 0.9.101, cut from main at {head[:9]}.",  # the file ships unchanged: it names no stage
        }
    )
    base, _ = stamp_and_tag(root, git, "0.9.101")
    assert cut.verify(root, "v0.9.101", base, "beta") == git("rev-parse", "HEAD")
    with pytest.raises(cut.CutError, match="not a release candidate tag"):
        cut.verify(root, "v0.9.101", base, "rc")


def test_a_plain_candidate_waits_for_the_last_rc_series_and_a_lower_base(repo):
    root, git = repo
    with pytest.raises(cut.CutError, match=r"0\.9\.99 is still a release candidate"):
        cut.plan(root, git("rev-parse", "HEAD"), ["v0.9.98", "v0.9.99rc16"], plain=True)
    with pytest.raises(cut.CutError, match="not above it"):
        cut.next_plain(["v0.9.99"], "0.9.100")


def plain_settings(rulesets, signing_tags):
    read = settings(rulesets, signing_tags=signing_tags)
    return lambda path: read(path.replace("v0.9.100", TAG))


def test_a_plain_tag_needs_every_rule_on_every_v_tag(signs_rc):
    """The rc rules of today do not cover vX.Y.Z: the cut stays a dry run until the owner widens them (step 14)."""
    assert cut.ready(plain_settings(owner_settings(), ("v*rc*",)), "v0.9.100", "beta", signs_rc) == [
        "no active tag ruleset without exclude (deploy key only) gives refs/tags/v* the rule creation",
        "no active tag ruleset without exclude (no bypass) gives refs/tags/v* the rule deletion",
        "environment macos-developer-id does not admit tag v*",
    ]
    wide = owner_settings()
    wide[3]["conditions"]["ref_name"]["include"] = ["refs/tags/v*"]
    wide[5]["conditions"]["ref_name"]["include"] = ["refs/tags/v*"]
    assert cut.ready(plain_settings(wide, ("v*",)), "v0.9.100", "beta", signs_rc) == []
    with pytest.raises(cut.CutError, match="not a release candidate tag"):
        cut.ready(plain_settings(wide, ("v*",)), "v0.9.100", "rc", signs_rc)


@pytest.mark.parametrize(
    ("number", "exclude", "fits"),
    [
        (5, ["refs/tags/v*.dev*"], True),  # old builds may be deleted
        (5, ["refs/tags/v0*"], False),
        (5, ["refs/tags/v*.dev*", "refs/tags/v1*"], False),
        (3, ["refs/tags/v*.dev*"], False),  # but only the key ever creates one: signing admits every v* tag
        (4, ["refs/tags/v*.dev*"], False),
    ],
)
def test_only_the_deletion_rule_may_leave_out_builds(signs_rc, number, exclude, fits):
    wide = owner_settings()
    for rule in (3, 5):
        wide[rule]["conditions"]["ref_name"]["include"] = ["refs/tags/v*"]
    wide[number]["conditions"]["ref_name"]["exclude"] = exclude
    assert (cut.ready(plain_settings(wide, ("v*",)), "v0.9.100", "beta", signs_rc) == []) is fits


# ------------------------------------------------------------------------------------------------ waiting for a base
def test_the_base_is_read_again_while_it_waits_up_to_the_ceiling():
    rules = cut.script("release_base")
    now = [0.0]
    answers = iter([rules.Wait("no base yet"), "base"])
    heads = []

    def decide(head):
        heads.append(head)
        answer = next(answers)
        if isinstance(answer, Exception):
            raise answer
        return answer

    def sleep(seconds):
        now[0] += seconds

    assert cut.decide_base(decide, lambda: f"head{len(heads)}", 120, clock=lambda: now[0], sleep=sleep) == "base"
    assert heads == ["head0", "head1"]  # main's head is read again on every try
    answers = iter([rules.Wait("still none")])
    with pytest.raises(rules.Wait, match="still none"):  # a ceiling of 0 tries once and gives the wait back
        cut.decide_base(decide, lambda: "h", 0, clock=lambda: now[0], sleep=sleep)


# ------------------------------------------------------------------------------------------------ the push switch
TAG = "v0.9.99rc17"
KEY = [{"actor_id": None, "actor_type": "DeployKey", "bypass_mode": "always"}]


def ruleset(target, include, rules, bypass, **extra):
    refs = {"include": include, "exclude": extra.pop("exclude", [])}
    one = {"target": target, "enforcement": "active", "conditions": {"ref_name": refs}, "rules": rules}
    if bypass is not None:
        one["bypass_actors"] = bypass
    return one | extra


def owner_settings():
    """The settings of the review's conclusion: B1, B2, B3' and B4b on rc tags, B4a on every v* tag, A1, B5'."""
    return {
        1: ruleset("branch", ["refs/heads/release/*", "refs/heads/release/**/*"], [{"type": "creation"}], KEY),
        2: ruleset(
            "branch",
            ["refs/heads/release/*", "refs/heads/release/**/*"],
            [{"type": "update"}, {"type": "deletion"}, {"type": "non_fast_forward"}],
            [],
        ),
        3: ruleset("tag", ["refs/tags/v*rc*", "refs/tags/v*rc*/**"], [{"type": "creation"}], KEY),
        4: ruleset("tag", ["refs/tags/v*", "refs/tags/v*/**"], [{"type": "update"}], []),
        5: ruleset("tag", ["refs/tags/v*rc*", "refs/tags/v*rc*/**"], [{"type": "deletion"}], []),
        6: ruleset("tag", ["refs/tags/v*"], [{"type": "creation"}], []) | {"enforcement": "disabled"},
    }


def settings(rulesets=None, *, effective=None, release_env=None, signing_tags=("v*rc*",)):
    """A GitHub reader over `rulesets`; the branch's effective rules are the active branch rulesets' rules."""
    rulesets = owner_settings() if rulesets is None else rulesets
    if effective is None:
        effective = [
            {"type": rule["type"], "ruleset_id": number}
            for number, one in rulesets.items()
            if one["target"] == "branch" and one["enforcement"] == "active"
            for rule in one["rules"]
        ]
    data = {
        "rulesets?includes_parents=false&per_page=100": [
            {"id": number, "enforcement": one["enforcement"]} for number, one in rulesets.items()
        ],
        **{f"rulesets/{number}": one for number, one in rulesets.items()},
        f"rules/branches/release%2F{TAG}": effective,
        "environments/release/deployment-branch-policies?per_page=100": {
            "branch_policies": release_env if release_env is not None else [{"name": "main", "type": "branch"}]
        },
        "environments/macos-developer-id/deployment-branch-policies?per_page=100": {
            "branch_policies": [{"name": "main", "type": "branch"}, *({"name": n, "type": "tag"} for n in signing_tags)]
        },
    }
    return data.__getitem__


def policy_tree(tmp_path, *, rc):
    """A tree whose `scripts/release_signing_policy.py` signs finals only, or candidates too (as after Core C3)."""
    root = tmp_path / ("rc" if rc else "finals")
    (root / "scripts").mkdir(parents=True)
    shape = r"v\d+\.\d+\.\d+(?:rc\d+)?" if rc else r"v\d+\.\d+\.\d+"
    (root / "scripts/release_signing_policy.py").write_text(
        f'import re\nTAG_REF = re.compile(r"refs/tags/({shape})")\n'
    )
    return root


@pytest.fixture
def signs_rc(tmp_path):
    return policy_tree(tmp_path, rc=True)


def test_the_cut_pushes_only_when_every_owner_setting_is_read_back(signs_rc):
    assert cut.ready(settings(), TAG, "rc", signs_rc) == []
    assert cut.ready(settings(), TAG, "stable, rc", signs_rc) == []


def test_rules_widened_back_to_every_v_tag_still_pass(signs_rc):
    wide = owner_settings()
    wide[3]["conditions"]["ref_name"]["include"] = ["refs/tags/v*"]
    wide[5]["conditions"]["ref_name"]["include"] = ["refs/tags/v*"]
    assert cut.ready(settings(wide, signing_tags=("v*",)), TAG, "rc", signs_rc) == []


def test_the_signing_policy_is_read_from_the_stamped_tree_not_from_main(monkeypatch, tmp_path):
    """Publish on the tag runs the base's policy: main may sign rc tags while the base does not yet (Core C3)."""
    main = cut.script("release_signing_policy")
    monkeypatch.setattr(main, "TAG_REF", re.compile(r"refs/tags/(v\d+\.\d+\.\d+(?:rc\d+)?)"))
    assert cut.ready(settings(), TAG, "rc", policy_tree(tmp_path, rc=False)) == [
        f"the stamped tree's signing policy does not sign refs/tags/{TAG} in Publish"
    ]


def test_todays_signing_policy_signs_the_candidate_tag_so_only_the_settings_gate_the_cut():
    """Core C3: Publish signs at an rc tag; only the owner's settings, each on its own, keep the cut a dry run."""
    assert cut.ready(settings(), TAG, "rc", ROOT) == []
    assert cut.ready(settings(), TAG, "", ROOT) == ["repository variable RELEASE_CHANNELS does not name rc"]


def test_a_tree_without_a_signing_policy_keeps_the_cut_a_dry_run(tmp_path):
    assert cut.ready(settings(), TAG, "rc", tmp_path) == [
        f"the signing policy at {tmp_path} cannot be read (FileNotFoundError)"
    ]


def without(number, **change):
    found = owner_settings()
    if change:
        found[number] = found[number] | change
    else:
        del found[number]
    return found


def excluded(number):
    found = owner_settings()
    found[number]["conditions"]["ref_name"]["exclude"] = ["refs/tags/v9*"]
    return found


TAG_GAP = "no active tag ruleset without exclude ({who}) gives {pattern} the rule {kind}"
CREATE_RC = TAG_GAP.format(who="deploy key only", pattern="refs/tags/v*rc*", kind="creation")
DELETE_RC = TAG_GAP.format(who="no bypass", pattern="refs/tags/v*rc*", kind="deletion")
UPDATE_ALL = TAG_GAP.format(who="no bypass", pattern="refs/tags/v*", kind="update")


def branch_gap(who, kind):
    return f"no active branch ruleset ({who}) gives release/{TAG} the rule {kind}"


@pytest.mark.parametrize(
    ("read", "channels", "missing"),
    [
        (settings(), "", ["repository variable RELEASE_CHANNELS does not name rc"]),
        (settings(), "stable", ["repository variable RELEASE_CHANNELS does not name rc"]),
        # B1 and B2 on the exact branch, as GitHub applies them
        (settings(without(1)), "rc", [branch_gap("deploy key only", "creation")]),
        (
            settings(without(2)),
            "rc",
            [branch_gap("no bypass", kind) for kind in ("update", "deletion", "non_fast_forward")],
        ),
        (
            settings(effective=[]),
            "rc",
            [branch_gap("deploy key only", "creation")]
            + [branch_gap("no bypass", kind) for kind in ("update", "deletion", "non_fast_forward")],
        ),  # an exclude that spares this branch: the effective rules say so
        (settings(without(1, target="tag")), "rc", [branch_gap("deploy key only", "creation")]),
        (
            settings(without(2, bypass_actors=KEY)),
            "rc",
            [branch_gap("no bypass", kind) for kind in ("update", "deletion", "non_fast_forward")],
        ),
        (
            settings(without(1, bypass_actors=[*KEY, {"actor_id": 5, "actor_type": "RepositoryRole"}])),
            "rc",
            [branch_gap("deploy key only", "creation")],
        ),
        # B3', B4a, B4b on the tags
        (
            settings(without(3)),
            "rc",
            [CREATE_RC, "environment macos-developer-id admits tag v*rc*, which no key-only creation rule covers"],
        ),
        (settings(without(4)), "rc", [UPDATE_ALL]),
        (settings(without(5)), "rc", [DELETE_RC]),
        (settings(excluded(5)), "rc", [DELETE_RC]),
        (settings(without(4, target="branch")), "rc", [UPDATE_ALL]),
        (settings(without(4, bypass_actors=[{"actor_id": 5, "actor_type": "RepositoryRole"}])), "rc", [UPDATE_ALL]),
        (settings(without(5, enforcement="evaluate")), "rc", [DELETE_RC]),
        # A1 and B5'
        (
            settings(release_env=[{"name": "main", "type": "branch"}, {"name": "*", "type": "branch"}]),
            "rc",
            ["environment release does not admit branch main only"],
        ),
        (settings(signing_tags=()), "rc", ["environment macos-developer-id does not admit tag v*rc*"]),
        (
            settings(signing_tags=("v*rc*", "v*")),
            "rc",
            ["environment macos-developer-id admits tag v*, which no key-only creation rule covers"],
        ),
    ],
)
def test_a_missing_setting_keeps_the_cut_a_dry_run(signs_rc, read, channels, missing):
    assert cut.ready(read, TAG, channels, signs_rc) == missing


def test_bypass_actors_the_token_cannot_read_are_left_to_the_owner_check(signs_rc):
    hidden = owner_settings()
    for one in hidden.values():
        one.pop("bypass_actors", None)
    assert cut.ready(settings(hidden), TAG, "rc", signs_rc) == []


def test_settings_that_cannot_be_read_keep_the_cut_a_dry_run(signs_rc):
    def broken(path):
        raise subprocess.CalledProcessError(1, ["gh", "api", path])

    assert cut.ready(broken, TAG, "rc", signs_rc) == [
        "the rulesets cannot be read (CalledProcessError)",
        "environment release cannot be read (CalledProcessError)",
        "environment macos-developer-id cannot be read (CalledProcessError)",
    ]


@pytest.mark.parametrize("tag", ["v0.9.99", "v1.0.0", "nightly-v0.9.99"])
def test_ready_refuses_a_tag_that_is_no_candidate(signs_rc, tag):
    config = settings()
    with pytest.raises(cut.CutError, match="not a release candidate tag"):
        cut.ready(config, tag, "rc", signs_rc)


def pypi(*megabytes):
    return {"releases": {f"0.0.{n}": [{"size": size * 1_000_000}] for n, size in enumerate(megabytes)} | {"0.1.0": []}}


@pytest.mark.parametrize(
    ("index", "gap"),
    [
        (lambda: pypi(2469), None),  # 22 December 2026
        (lambda: pypi(4000, 3999), None),
        (lambda: pypi(4000, 4000), "PyPI holds 8000 MB of the project, candidates stop at 8000 of 10000 MB"),
        (dict, "cannot be read (KeyError)"),
        (lambda: {"releases": None}, "cannot be read (AttributeError)"),
        (lambda: {"releases": {"1": [{"size": None}]}}, "cannot be read (TypeError)"),
        (lambda: (_ for _ in ()).throw(OSError("offline")), "cannot be read (OSError)"),
    ],
    ids=["today", "just-below", "full", "no-releases", "null-releases", "no-size", "offline"],
)
def test_candidates_stop_at_eighty_percent_of_pypis_storage(index, gap):
    found = cut.pypi_gap(index)
    assert found == [] if gap is None else (len(found) == 1 and gap in found[0])


def test_the_ready_command_keeps_the_cut_a_dry_run_when_pypi_is_full(monkeypatch, capsys):
    monkeypatch.setattr(cut, "github", lambda: (None, None))
    monkeypatch.setattr(cut, "ready", lambda *_: [])
    for gap in ([], ["PyPI holds 8000 MB"]):
        monkeypatch.setattr(cut, "pypi_gap", lambda gap=gap: gap)
        assert cut.main(["ready", "--tag", TAG]) == 0
        assert json.loads(capsys.readouterr().out) == {"push": not gap, "missing": gap}


def test_git_cliff_comes_from_the_lock_with_its_wheel_hashes():
    line = cut.cliff_requirement((ROOT / "uv.lock").read_text(encoding="utf-8"))
    name, *hashes = line.split()
    assert name.startswith("git-cliff==")
    assert hashes
    assert all(item.startswith("--hash=sha256:") for item in hashes)
    with pytest.raises(cut.CutError, match="no git-cliff"):
        cut.cliff_requirement('[[package]]\nname = "git-cliff"\nversion = "1"\n')


# ------------------------------------------------------------------------------------------------ plan, command line
def plan_with(monkeypatch, decide, head="h"):
    rules = cut.script("release_base")
    monkeypatch.setattr(rules, "decide", lambda read, download, sha, contains: decide(sha))
    monkeypatch.setattr(rules, "main_head", lambda read: head)
    monkeypatch.setattr(cut, "github", lambda: (None, None))


def test_plan_exits_75_while_there_is_no_tested_base(monkeypatch, capsys):
    rules = cut.script("release_base")
    plan_with(monkeypatch, lambda sha: (_ for _ in ()).throw(rules.Wait("no tested base yet")))
    assert cut.main(["plan"]) == cut.WAIT
    assert "wait: no tested base yet" in capsys.readouterr().err


def test_plan_exits_1_when_the_base_rule_refuses(monkeypatch, capsys):
    rules = cut.script("release_base")
    plan_with(monkeypatch, lambda sha: (_ for _ in ()).throw(rules.BaseError("main is red")))
    assert cut.main(["plan"]) == 1
    assert "refused: main is red" in capsys.readouterr().err


@pytest.mark.parametrize(
    ("retry", "said"),
    [
        ({"run_attempt": 2, "conclusion": "cancelled"}, "refused: main is red"),
        ({"run_attempt": 2, "conclusion": "skipped"}, "refused: main is red"),
        (None, "wait: the push run covering"),  # the red run is deleted: remembered over the whole wait
    ],
    ids=["cancelled", "skipped", "deleted"],
)
def test_the_cut_takes_no_base_whose_red_run_only_vanished(monkeypatch, capsys, retry, said):
    """rc31's case for `plan --wait`: a base tested by its receipt, main's own push run red at its first attempt."""
    rules = cut.script("release_base")
    old, head = "1" * 40, "2" * 40
    common = {"head_branch": "main", "path": rules.WORKFLOW, "head_repository": {"full_name": rules.REPOSITORY}}
    common |= {"event": "push", "display_title": "CI", "status": "completed", "run_attempt": 1}
    runs = {
        old: [common | {"id": 1, "head_sha": old, "conclusion": "success"}],
        head: [common | {"id": 2, "head_sha": head, "conclusion": "failure"}],
    }

    def read(path):
        if path == "branches/main":
            return {"commit": {"sha": head}}
        if path.startswith("actions/workflows/ci.yml/runs?head_sha="):
            rows = runs[path.partition("head_sha=")[2][:40]]
            return {"total_count": len(rows), "workflow_runs": rows}
        if "/attempts/" in path:
            return {"total_count": 1, "jobs": [{"id": 1, "name": "CI OK", "conclusion": "success"}]}
        sha = path.removeprefix("commits/")
        return {"sha": sha, "commit": {"tree": {"sha": "3" * 40}}, "parents": [{"sha": old}] if sha == head else []}

    now = [0.0]

    def sleep(seconds):
        now[0] += seconds
        runs[head] = [runs[head][0] | retry] if retry else []

    monkeypatch.setattr(rules, "blob_digests", lambda *_: {})
    monkeypatch.setattr(rules, "has_receipt", lambda *_: True)
    monkeypatch.setattr(cut, "github", lambda: (read, None))
    monkeypatch.setattr(cut, "time", __import__("types").SimpleNamespace(monotonic=lambda: now[0], sleep=sleep))
    assert cut.main(["plan", "--wait", "1200"]) == (1 if retry else cut.WAIT)
    assert said in capsys.readouterr().err
    assert now[0] == (cut.POLL if retry else 1200)


def test_plan_fetches_main_and_the_release_branches_after_the_wait(repo, tmp_path, monkeypatch, capsys):
    """main moved during the wait and a branch was left without its tag: the plan sees both."""
    root, git = repo
    head = git("rev-parse", "HEAD")
    origin = tmp_path / "origin" / "core.git"
    git("init", "--bare", "--quiet", str(origin))
    git("push", "--quiet", str(origin), f"{head}:refs/heads/main", f"{head}:refs/heads/release/v0.9.99rc17")
    git("remote", "add", "origin", str(origin))
    git("update-ref", "refs/remotes/origin/main", "HEAD^")  # the checkout's main from before the wait
    plan_with(monkeypatch, lambda sha: __import__("types").SimpleNamespace(sha=head), head=head)
    assert cut.main(["--root", str(root), "plan"]) == 0
    assert json.loads(capsys.readouterr().out)["version"] == "0.9.99rc18"
    assert git("rev-parse", "refs/remotes/origin/main") == head


def reader_sleeps(monkeypatch, sleep):
    """One reader of GitHub for every call, which pauses with `sleep`."""
    rules = cut.script("release_base")
    reader = rules.candidate_module()
    reader.time = SimpleNamespace(sleep=sleep, monotonic=lambda: 0.0)
    monkeypatch.setattr(rules, "candidate_module", lambda: reader)


@pytest.fixture
def gh(monkeypatch, tmp_path):
    """A `gh` that fails with the given words the first `times` times, and the pauses before it was asked again."""

    def failing(words, times):
        stub = tmp_path / "bin" / "gh"
        stub.parent.mkdir()
        calls = tmp_path / "gh-calls"
        stub.write_text(
            f'#!/bin/sh\necho "$*" >> {calls}\n'
            f'if [ "$(($(wc -l < {calls})))" -le {times} ]; then echo "{words}" >&2; exit 1; fi\nprintf "[]"\n'
        )
        stub.chmod(0o755)
        monkeypatch.setenv("PATH", str(stub.parent), prepend=os.pathsep)

    pauses = []
    reader_sleeps(monkeypatch, pauses.append)
    return SimpleNamespace(failing=failing, pauses=pauses)


@pytest.mark.parametrize(
    ("words", "times", "code", "pauses"),
    [
        ("gh: Server Error (HTTP 502)", 1, 0, [5]),  # rc42 was lost to one failure
        ("unexpected EOF", 9, cut.TOOL_ERROR, [5, 20, 60]),
        ("gh: Not Found (HTTP 404)", 1, cut.TOOL_ERROR, []),
    ],
    ids=["once", "lasting", "clear-no"],
)
def test_plan_asks_github_again_for_a_commits_pull_requests(  # noqa: PLR0913, PLR0917 - one row per ending
    repo, gh, monkeypatch, capsys, words, times, code, pauses
):
    root, git = repo
    head = git("rev-parse", "HEAD")
    rules = cut.script("release_base")

    def decide(read, _download, sha, _contains):
        assert read(f"commits/{sha}/pulls") == []
        return SimpleNamespace(sha=sha)

    monkeypatch.setattr(rules, "decide", decide)
    monkeypatch.setattr(rules, "main_head", lambda _read: head)
    monkeypatch.setattr(cut, "fetch", lambda *_: None)
    gh.failing(words, times)
    assert cut.main(["--root", str(root), "plan"]) == code
    out, err = capsys.readouterr()
    assert gh.pauses == pauses
    assert words in err
    assert ("tool error: " in err) is bool(code)
    assert not code or f"commits/{head}/pulls" in err.splitlines()[-1]
    assert code or json.loads(out)["base"] == head


@pytest.mark.parametrize("comes_back", [True, False])
def test_the_fetch_after_the_wait_is_repeated_too(repo, tmp_path, monkeypatch, capsys, comes_back):
    root, git = repo
    head = git("rev-parse", "HEAD")
    away, origin = tmp_path / "away.git", tmp_path / "core.git"
    git("init", "--bare", "--quiet", str(away))
    git("push", "--quiet", str(away), f"{head}:refs/heads/main")
    git("remote", "add", "origin", str(origin))
    pauses = []

    def sleep(seconds):
        pauses.append(seconds)
        if comes_back:
            away.rename(origin)

    reader_sleeps(monkeypatch, sleep)
    plan_with(monkeypatch, lambda sha: SimpleNamespace(sha=head), head=head)
    assert cut.main(["--root", str(root), "plan"]) == (0 if comes_back else cut.TOOL_ERROR)
    assert pauses == ([5] if comes_back else [5, 20, 60])
    assert "does not appear to be a git repository" in capsys.readouterr().err


def test_a_setting_that_github_refuses_to_show_is_named_with_its_words(signs_rc, gh):
    gh.failing("gh: Resource not accessible by integration (HTTP 403)", 99)
    missing = cut.ready(cut.github()[0], TAG, "rc", signs_rc)
    assert len(missing) == 3
    assert all("Resource not accessible by integration (HTTP 403)" in line for line in missing)
    assert gh.pauses == []


def test_a_signed_address_never_reaches_the_reason_a_setting_is_missing(signs_rc, gh):
    link = "https://storage.example/artifact.zip?sv=1&sig=" + "x" * 600
    gh.failing(f"Get {link} : Service Unavailable (HTTP 503)", 99)
    missing = cut.ready(cut.github()[0], TAG, "rc", signs_rc)
    assert "sig=" not in "".join(missing)
    assert "https://storage.example/artifact.zip?... : Service Unavailable (HTTP 503)" in missing[0]


def test_the_command_line_stamps_release_candidates_only(tmp_path, capsys):
    (tmp_path / "s.md").write_text(SECTION.format(v="0.9.99"))
    with pytest.raises(SystemExit) as exit_info:
        cut.main(["stamp", "--version", "0.9.99", "--section", str(tmp_path / "s.md"), "--intro", "x"])
    assert exit_info.value.code == 2
    assert "finals keep the release pull request" in capsys.readouterr().err


def test_the_command_line_takes_full_shas_only(capsys):
    with pytest.raises(SystemExit):
        cut.main(["plan", "--contains", "abc"])
    assert "full 40-character SHA" in capsys.readouterr().err


def test_the_command_line_reports_a_refusal_and_a_tool_error(repo, capsys, monkeypatch):
    root, git = repo
    assert cut.main(["--root", str(root), "verify", "--tag", "v0.9.99rc17", "--base", git("rev-parse", "HEAD")]) == 1
    assert "refused:" in capsys.readouterr().err
    monkeypatch.setattr(cut, "github", lambda: (lambda path: (_ for _ in ()).throw(OSError("offline")), None))
    assert cut.main(["ready", "--tag", "v0.9.99rc17", "--channels", "rc"]) == 0
    assert json.loads(capsys.readouterr().out)["push"] is False


# ------------------------------------------------------------------------------------------------ the workflow
def jobs():
    return yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))["jobs"]


def test_only_the_push_job_holds_the_deploy_key_and_only_after_ready():
    found = jobs()
    assert {name for name, job in found.items() if "environment" in job} == {"push"}
    assert found["push"]["environment"] == "release"
    assert found["push"]["if"] == "needs.cut.outputs.push == 'true'"
    assert found["push"]["runs-on"] == "ubuntu-24.04"  # GitHub-hosted: the key never reaches a self-hosted runner
    assert found["cut"]["outputs"]["push"] == "${{ steps.ready.outputs.push }}"
    text = WORKFLOW.read_text(encoding="utf-8")
    assert text.count("secrets.RELEASE_DEPLOY_KEY") == 1
    assert "secrets." not in yaml.safe_dump(found["cut"])
    assert all(job["permissions"]["contents"] == "read" for job in found.values())  # no job token writes a ref


def test_the_cut_runs_only_on_main_by_dispatch_and_never_cancels_a_running_cut():
    data = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
    assert set(data[True]) == {"workflow_dispatch"}  # yaml reads `on` as True
    assert set(data[True]["workflow_dispatch"]["inputs"]) == {"commit"}  # the input `sm release rc` sends
    assert data["concurrency"] == {"group": "release-cut", "cancel-in-progress": False}
    assert data["jobs"]["cut"]["if"].startswith("github.ref == 'refs/heads/main'")


def test_the_push_checks_the_stamp_and_readiness_again_before_the_key():
    steps = jobs()["push"]["steps"]
    check = steps[-2]
    assert "DEPLOY_KEY" not in check["env"]  # the stamp's own scripts never run with the key in the environment
    assert jobs()["push"]["permissions"] == {"contents": "read", "actions": "read"}
    run = check["run"]
    order = [run.index(step) for step in ("release_cut.py --root", "pypi_release.py checkout", " ready --tag")]
    assert order == sorted(order)
    assert 'test "$(jq -r .push "$RUNNER_TEMP/ready.json")" = true' in run  # the cut job's answer is not trusted
    assert 'release_cut.py shape --tag "$TAG" --channels "$CHANNELS"' in run.splitlines()[0]  # refused by shape first
    assert run.splitlines()[-1] == 'echo "tag=$TAG" >> "$GITHUB_OUTPUT"'  # only after every check passed
    assert check["env"]["CHANNELS"] == "${{ vars.RELEASE_CHANNELS }}"


@pytest.mark.parametrize(
    ("tag", "channels", "admitted"),
    [
        ("v0.9.99rc28", "rc", True),
        ("v0.9.99rc28", "", True),  # the shape alone; `ready` keeps it a dry run
        ("v0.9.99", "rc", False),
        ("v0.9.100", "", False),
        ("v0.9.100", "rc, beta", True),
        ("v0.9.100rc1", "beta", False),  # one numbering at a time
        ("v0.9.100.dev3", "beta", False),
        ("v0.9.100 x", "beta", False),
    ],
)
def test_only_a_candidate_tag_of_the_numbering_switched_on_passes_the_shape_check(tag, channels, admitted, capsys):
    assert cut.main(["shape", "--tag", tag, "--channels", channels]) == (0 if admitted else 1)
    assert ("refused" in capsys.readouterr().err) is not admitted


def test_the_push_takes_only_the_tag_the_check_admitted(tmp_path):
    lines = jobs()["push"]["steps"][-1]["run"].splitlines()[:2]
    for tag, checked, code in (("v1", "v1", 0), ("v1", "", 1), ("", "", 1), ("v1", "v2", 1)):
        env = {"PATH": "/usr/bin:/bin", "TAG": tag, "CHECKED": checked}
        done = subprocess.run(
            ["bash", "-e", "-c", "\n".join(lines)], env=env, cwd=tmp_path, check=False, timeout=process_hang()
        )
        assert done.returncode == code, (tag, checked)


def test_ls_remote_errors_are_not_read_as_absent():
    run = jobs()["push"]["steps"][-2]["run"]
    assert 'git ls-remote --exit-code origin "refs/tags/$TAG" "refs/heads/release/$TAG" > /dev/null || code=$?' in run
    assert '[ "$code" -ne 2 ]' in run


def test_the_branch_and_the_tag_go_in_one_atomic_push_with_only_the_key():
    push = jobs()["push"]["steps"][-1]
    assert set(push["env"]) == {"TAG", "CHECKED", "STAMP", "DEPLOY_KEY"}
    assert push["env"]["CHECKED"] == "${{ steps.check.outputs.tag }}"
    run = push["run"]
    pushes = [line.strip() for line in run.splitlines() if line.strip().startswith("git push")]
    assert pushes == [
        (
            'git push --atomic --quiet "$remote" "$STAMP:refs/heads/release/$TAG" "refs/tags/$TAG"'
            " # both or neither; the tag starts Publish"
        )
    ]
    assert "trap 'rm -rf \"$ssh\"' EXIT" in run
    assert "-F /dev/null -o IdentityAgent=none" in run
    assert "StrictHostKeyChecking=yes" in run
    assert "uv " not in run  # only ssh and git push hold the key
    assert "python" not in run
    assert "--force" not in run


def test_git_cliff_runs_with_the_locked_hashes_and_ready_reads_the_stamp():
    steps = {step.get("id"): step for step in jobs()["cut"]["steps"]}
    assert "uvx" not in steps["stamp"]["run"]
    assert "--require-hashes" in steps["stamp"]["run"]
    assert 'release_cut.py --root "$RUNNER_TEMP/stamp" ready' in steps["ready"]["run"]
