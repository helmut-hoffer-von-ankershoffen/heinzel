# /// script
# requires-python = ">=3.15"
# dependencies = []
# ///
"""Cut one release candidate on its own release branch (ADR 0114): the steps of `candidate.yml`.

A candidate `vX.Y.ZrcN` is one stamp commit `S` on `release/vX.Y.ZrcN` whose only parent `B` is the newest merged
`main` commit with a tested tree; the annotated tag `vX.Y.ZrcN` names `S`. `main` is never frozen and never gets a
commit from a cut, so cuts can follow each other while `main` keeps merging. Finals are not cut here: they keep the
release pull request path.

  plan [--contains SHA] [--wait SECONDS]      the base (scripts/release_base.py) and the next RC by tags and branches
  stamp --version V --section FILE --intro T  write the release files of `V` into this checkout at `B`
  verify --tag TAG --base SHA                 the checked-out stamp passes Publish's release source check
  shape --tag TAG                             the tag is a candidate's, as RELEASE_CHANNELS numbers them
  ready --tag TAG --channels VALUE            may this cut push? the owner settings, read back (`--root`: the stamp)
  cliff                                       git-cliff's locked wheels with their hashes, as a requirements line

`stamp` writes each release file with the release source rule's own `stamp` (`src/heinzel/heads/_release_source.py`),
so the cut cannot write a byte the installed clients, Publish and PyPI would refuse; `verify` then runs Publish's
check (`scripts/pypi_release.py`) on the commit and the local tag. `ready` is the switch: the cut pushes only when
the repository variable RELEASE_CHANNELS names `rc` (or `beta`, below), the rulesets B1, B2, B3', B4a and B4b are
active as the settings note words them (research: release-branch settings, section 2), environment `release` admits
branch `main` only (A1), every tag pattern the signing environment admits has the key-only creation rule and it
admits `v*rc*` (B5'), and the signing policy of the stamped tree (`--root`, the tree Publish runs on the tag) signs the
candidate's tag ref. It also stops rc candidates once PyPI holds 80% of the project's storage limit (`pypi_gap`); finals
and plain candidates, which are not on PyPI, go on. Anything it cannot read keeps the cut a dry run. Signing,
notarization, PyPI and TestFlight are not here: they run on the pushed tag.

Owner check, not read here: when the job token gets no `bypass_actors` for a ruleset, `ready` cannot see them; the
owner verifies `[]` on B2, B4a and B4b and exactly one `DeployKey` on B1 and B3' (settings note, B4). When they are
readable, `ready` requires exactly that.

The next candidate number counts `release/vX.Y.ZrcN` branches as taken as well as tags, so a branch left without its
tag never makes a later cut plan the same version.

**Plain numbers** (`--channels`, the value of RELEASE_CHANNELS, names `beta`): the candidate is cut as `vX.Y.Z`, the
next number no tag or branch used up, and the same files are promoted to Stable later. Then `rc` is not needed, no
rc is cut any more, and the rules asked of `v*rc*` above are asked of every `v*` tag. Without `beta` a plain tag is
refused everywhere here, as before.

Exit 0 done, 1 refused, 70 tool error, 75 wait (EX_TEMPFAIL, as `sm`).
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import time
import tomllib
import urllib.request
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable
    from types import ModuleType

ROOT = Path(__file__).resolve().parents[1]
REPOSITORY = "helmut-hoffer-von-ankershoffen/heinzel"
RULE = ROOT / "src/heinzel/heads/_release_source.py"
RC = re.compile(r"v(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)rc([1-9][0-9]*)")
FINAL = re.compile(r"v(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)")
SHA = re.compile(r"[0-9a-f]{40}")
STAMPED = (
    "pyproject.toml",
    "uv.lock",
    "agent-skills/.claude-plugin/plugin.json",
    "scripts/acceptance/run_acceptance.py",
)
"""The release files a candidate stamps besides the changelog; `copier.yml` keeps the last final (release.sh)."""
CHANGELOG = "CHANGELOG.md"
CHANNEL = "rc"
SIGNING_ENVIRONMENT = "macos-developer-id"
RELEASE_ENVIRONMENT = "release"
KEY, NOBODY = "deploy key only", "no bypass"
"""Who may pass a rule: exactly one `DeployKey` bypass actor (creation), or no bypass actor at all (immutability)."""
BRANCH_RULES = {"creation": KEY, "update": NOBODY, "deletion": NOBODY, "non_fast_forward": NOBODY}
"""B1 and B2 on `release/*`, read as the effective rules of the candidate's exact branch."""
BUILD_TAGS = "refs/tags/v*.dev*"
"""The builds of the channel Dev; no candidate's or release's tag has this shape."""
ALL_TAGS, RC_TAGS = "refs/tags/v*", "refs/tags/v*rc*"
TAG_RULES = {(RC_TAGS, "creation"): KEY, (RC_TAGS, "deletion"): NOBODY, (ALL_TAGS, "update"): NOBODY}
"""B3' (creation by the key, on rc tags), B4b (no deletion, rc tags) and B4a (no update, every `v*` tag).

Finals still come from `release-tag.yml` with the job token and `release_retag.py replace`, so creation and deletion
of a final tag stay open until finals move to the key path; then B3', B4b and B5' widen back to `v*` (a rule on
`refs/tags/v*` also covers `refs/tags/v*rc*`)."""
PYPI = "https://pypi.org/pypi/heinzel/json"
PYPI_LIMIT_MB = 10_000
"""PyPI's default storage limit of a project; the maintainer's PyPI settings show the project's own."""
PYPI_STOP_MB = PYPI_LIMIT_MB * 8 // 10
"""Candidates stop here, so stable releases keep the rest (ADR 0114, PyPI budget). A file name is never free again."""
WAIT, TOOL_ERROR = 75, 70
GIT = shutil.which("git") or "git"
POLL = 60


class CutError(ValueError):
    """The cut must not go on: the reason is in the message."""


def script(name: str) -> ModuleType:
    """A reviewed sibling of this checkout, loaded by path once (`scripts/NAME.py`, or the release source rule).

    Raises:
        CutError: It cannot be loaded.
    """
    key = f"_release_cut_{name}"
    if key not in sys.modules:
        path = RULE if name == "release_source" else ROOT / "scripts" / f"{name}.py"
        spec = importlib.util.spec_from_file_location(key, path)
        if spec is None or spec.loader is None:  # pragma: no cover - a file path always has a source loader
            msg = f"{path.name} cannot be loaded"
            raise CutError(msg)
        module = importlib.util.module_from_spec(spec)
        sys.modules[key] = module
        spec.loader.exec_module(module)
    return sys.modules[key]


def git(root: Path, *args: str) -> str:
    """One git command in `root`, its output stripped.

    Raises:
        CutError: Git failed.
    """
    try:
        done = subprocess.run(  # noqa: S603 - the installed git, no shell; every argument is built here
            [GIT, *args], cwd=root, capture_output=True, text=True, check=True, timeout=60
        )
    except subprocess.CalledProcessError as exc:
        msg = f"git {args[0]} failed: {exc.stderr.strip()}"
        raise CutError(msg) from exc
    return done.stdout.strip()


# ------------------------------------------------------------------------------------------------ the version
def order(tag: str) -> tuple[int, int, int, int, int]:
    """PEP 440 order of a release tag, as `scripts/release_version.py`: vX.Y.ZrcN < vX.Y.Z < vX.Y.(Z+1)rc1."""
    key: tuple[int, int, int, int, int] = script("release_version").order_key(tag.removeprefix("v"))
    return key


def next_version(tags: Iterable[str], current: str, branches: Iterable[str] = ()) -> str:
    """The next candidate: N+1 of the highest RC above the newest final, else rc1 of the next patch.

    `current` is the version in the base's `pyproject.toml`; the candidate must be above it. Tags that are no exact
    release tag are ignored. `branches` are the names of `release/*` branches on origin: an RC-shaped one counts as
    taken even without its tag (a push that stopped after the branch), so no later cut plans that version again.

    Raises:
        CutError: The base already carries this version or a newer one.
    """
    taken = [name.removeprefix("release/") for name in branches]
    names = [tag for tag in tags if RC.fullmatch(tag) or FINAL.fullmatch(tag)]
    names += [name for name in taken if RC.fullmatch(name)]
    finals = [tuple(map(int, FINAL.fullmatch(tag).groups())) for tag in names if FINAL.fullmatch(tag)]  # type: ignore[union-attr]
    latest = max(finals, default=(0, 0, 0))
    above = [tag for tag in names if RC.fullmatch(tag) and order(tag)[:3] > latest]
    if above:
        newest = RC.fullmatch(max(above, key=order))
        assert newest is not None  # noqa: S101 - `above` holds RC tags only
        version = f"{newest[1]}.{newest[2]}.{newest[3]}rc{int(newest[4]) + 1}"
    else:
        version = f"{latest[0]}.{latest[1]}.{latest[2] + 1}rc1"
    if order(f"v{version}") <= order(f"v{current}"):
        msg = f"the base is already at {current}; the tags give {version}, which is not above it"
        raise CutError(msg)
    return version


def next_plain(tags: Iterable[str], current: str, branches: Iterable[str] = ()) -> str:
    """The next candidate under a plain number: `release_version.next_number`, above the base's `current`.

    Raises:
        CutError: The last rc series has no final yet, or the base already carries this version or a newer one.
    """
    try:
        version = str(script("release_version").next_number(tags, branches))
    except ValueError as exc:
        raise CutError(str(exc)) from exc
    if order(f"v{version}") <= order(f"v{current}"):
        msg = f"the base is already at {current}; the tags give {version}, which is not above it"
        raise CutError(msg)
    return version


def newest_base(root: Path, tags: Iterable[str]) -> str | None:
    """The base of the newest release tag: its commit when that is on `origin/main`, else the stamp's parent."""
    names = [tag for tag in tags if RC.fullmatch(tag) or FINAL.fullmatch(tag)]
    if not names:
        return None
    commit = git(root, "rev-parse", f"refs/tags/{max(names, key=order)}^{{commit}}")
    try:
        git(root, "merge-base", "--is-ancestor", commit, "refs/remotes/origin/main")
    except CutError:
        return git(root, "rev-parse", f"{commit}^1")
    return commit


def already_cut(root: Path, base: str, tags: Iterable[str]) -> bool:
    """Whether the newest release already holds every commit of `base`: nothing new to cut."""
    newest = newest_base(root, tags)
    if newest is None:
        return False
    try:
        git(root, "merge-base", "--is-ancestor", base, newest)
    except CutError:
        return False
    return True


# ------------------------------------------------------------------------------------------------ plan
def decide_base(
    decide: Callable[[str], Any],
    head: Callable[[], str],
    waited: float,
    *,
    clock: Callable[[], float],
    sleep: Callable[[float], None],
) -> Any:  # noqa: ANN401 - release_base.Commit
    """`release_base.decide` on `main`'s head, again every POLL seconds while it waits, for at most `waited` seconds."""
    rules = script("release_base")
    deadline = clock() + waited
    while True:
        try:
            return decide(head())
        except rules.Wait:
            if clock() + POLL > deadline:
                raise
            sleep(POLL)


def plan(
    root: Path, base: str, tags: list[str], branches: Iterable[str] = (), *, plain: bool = False
) -> dict[str, str] | None:
    """The cut of `base`: version, tag and branch; None when the newest release already holds `base`."""
    if already_cut(root, base, tags):
        return None
    rule = script("release_source")
    current = rule.project_version(git(root, "show", f"{base}:pyproject.toml").encode())
    version = next_plain(tags, current, branches) if plain else next_version(tags, current, branches)
    return {
        "base": base,
        "current": current,
        "version": version,
        "tag": f"v{version}",
        "branch": f"release/v{version}",
        "intro": introduction(version, base),
    }


# ------------------------------------------------------------------------------------------------ stamp
def introduction(version: str, base: str) -> str:
    """The line under the changelog heading; a plain number's never names its stage, since the file ships unchanged."""
    what = "Release candidate" if RC.fullmatch(f"v{version}") else "Version"
    return f"{what} {version}, cut from main at {base[:9]}."


def section(generated: str, version: str, intro: str) -> str:
    """The changelog section of `version` from git-cliff's unreleased output, with `intro` under its heading.

    Raises:
        CutError: git-cliff's output is not one section of this version, or the intro is not one plain line.
    """
    rule = script("release_source")
    text = generated.strip("\n")
    heading, _, body = text.partition("\n")
    if not heading.startswith(f"## [{version}]({rule.CHANGELOG_URL}{version}) - ") or "\n## " in body:
        msg = f"git-cliff did not write one section of {version}"
        raise CutError(msg)
    if not intro.strip() or "\n" in intro or intro.lstrip().startswith("#"):
        msg = "the introduction must be one plain line"
        raise CutError(msg)
    entries = body.strip("\n")
    return f"{heading}\n\n{intro.strip()}\n\n" + (f"{entries}\n\n" if entries else "")


def stamp(root: Path, version: str, changelog_section: str) -> list[str]:
    """Write the release files of `version` in the checkout `root` (at the base), as the release source rule stamps.

    Every new byte comes from the rule's own `stamp` of the file's bytes at the base, so the cut writes exactly what
    the installed clients, Publish and PyPI admit. Returns the files written.

    Raises:
        CutError: The checkout is not a clean base, or a file is not where the stamp expects it.
    """
    rule = script("release_source")
    if git(root, "status", "--porcelain"):
        msg = "the checkout is not clean"
        raise CutError(msg)
    before = rule.project_version((root / "pyproject.toml").read_bytes())
    written: list[str] = []
    try:
        for name in STAMPED:
            path = root / name
            path.write_bytes(rule.stamp(name, path.read_bytes(), before, version, b""))
            written.append(name)
        path = root / CHANGELOG
        old = path.read_text(encoding="utf-8")
        first = old.find("\n## [")
        at = len(old) if first < 0 else first + 1
        new = f"{old[:at]}{changelog_section}{old[at:]}".encode()
        path.write_bytes(rule.stamp(CHANGELOG, old.encode(), before, version, new))
        written.append(CHANGELOG)
    except rule.ReleaseSourceError as exc:
        raise CutError(str(exc)) from exc
    return written


def verify(root: Path, tag: str, base: str, channels: str = "") -> str:
    """The checked-out stamp under the local tag `tag` passes Publish's release source check, on `base`.

    The caller has pointed `refs/remotes/origin/release/TAG` at the stamp, as the push will. Returns the stamp.

    Raises:
        CutError: Publish would refuse it, or its base is not `base`, or the tag is not a candidate's.
    """
    candidate_only(tag, channels)
    release = script("pypi_release")
    try:
        commit = str(release.verify_checkout(root, tag))
        parent = str(release.verify_source_rule(root, tag, commit))
    except release.ReleaseError as exc:
        raise CutError(str(exc)) from exc
    if parent != base:
        msg = f"the stamp's base is {parent[:9] or 'main itself'}, not {base[:9]}"
        raise CutError(msg)
    return commit


# ------------------------------------------------------------------------------------------------ ready
UNREADABLE = (subprocess.SubprocessError, OSError, ValueError, KeyError, TypeError)


def cause(exc: BaseException) -> str:
    """The kind of a failed read and, when GitHub or gh said something, these words on one line."""
    stated = exc.stderr if isinstance(exc, (subprocess.CalledProcessError, subprocess.TimeoutExpired)) else None
    words = script("release_base").candidate_module().one_line(stated)
    return f"{type(exc).__name__}: {words[:300]}" if words else type(exc).__name__


def candidate_only(tag: str, channels: str = "") -> None:
    """A cut makes release candidates only; a final tag keeps the release pull request path.

    Raises:
        CutError: `tag` is not `vX.Y.ZrcN`; with plain numbers switched on in `channels`, it is not `vX.Y.Z`.
    """
    if script("release_stage").plain_numbers(channels):
        if not FINAL.fullmatch(tag):
            msg = f"{tag!r} is not a candidate's plain tag vX.Y.Z; no rc is cut while RELEASE_CHANNELS names beta"
            raise CutError(msg)
        return
    if not RC.fullmatch(tag):
        msg = f"{tag!r} is not a release candidate tag vX.Y.ZrcN; finals keep the release pull request"
        raise CutError(msg)


def bypass_fits(ruleset: dict[str, Any], who: str) -> bool:
    """The ruleset's bypass actors are what `who` allows; True when the job token cannot see them (owner check)."""
    if "bypass_actors" not in ruleset:
        return True
    actors: list[dict[str, Any]] = ruleset["bypass_actors"]
    if not isinstance(actors, list):
        return False
    if who == NOBODY:
        return not actors
    return [str(actor.get("actor_type")) for actor in actors] == ["DeployKey"]


def covers(pattern: str, wanted: str) -> bool:
    """A ruleset pattern covers the wanted one: equal, or `refs/tags/v*` over any other `v` tag pattern."""
    return pattern == wanted or (pattern == ALL_TAGS and wanted.startswith("refs/tags/v"))


def active_rulesets(read: Callable[[str], Any]) -> dict[int, dict[str, Any]]:
    """Every active ruleset of the repository, in full; disabled and evaluate-only ones do not protect.

    Raises:
        TypeError: The answer is no list; without this an empty object would read as "no ruleset".
    """
    found: dict[int, dict[str, Any]] = {}
    rows = read("rulesets?includes_parents=false&per_page=100")
    if not isinstance(rows, list):
        msg = "GitHub's list of rulesets is no list"
        raise TypeError(msg)
    for row in rows:
        if row.get("enforcement") == "active":
            found[int(row["id"])] = read(f"rulesets/{int(row['id'])}")
    return found


def tag_credits(rulesets: dict[int, dict[str, Any]]) -> set[tuple[str, str]]:
    """(pattern, rule) pairs that an active tag ruleset with the right bypass puts on a pattern.

    A ruleset that excludes anything counts for nothing, but for one case: the deletion rule may leave out BUILD_TAGS.
    """
    granted: set[tuple[str, str]] = set()
    for one in rulesets.values():
        refs = one["conditions"]["ref_name"]
        if one.get("enforcement") != "active" or one.get("target") != "tag":
            continue
        for rule in one.get("rules") or []:
            kind = str(rule["type"])
            # Old builds are deleted (scripts/dev_build.py); nobody but the key creates one, so they stay key-made.
            if refs.get("exclude", []) not in ([], *([[BUILD_TAGS]] if kind == "deletion" else [])):
                continue
            who = KEY if kind == "creation" else NOBODY
            if bypass_fits(one, who):
                granted |= {(str(pattern), kind) for pattern in refs["include"]}
    return granted


def tag_pattern(tag: str) -> str:
    """The tags whose rules protect this candidate: `v*rc*` for an rc, every `v*` tag for a plain number."""
    return RC_TAGS if RC.fullmatch(tag) else ALL_TAGS


def tag_gaps(granted: set[tuple[str, str]], wanted: str = RC_TAGS) -> list[str]:
    """The tag rules of B3', B4a and B4b that no fitting active ruleset gives; `wanted` is `tag_pattern`'s."""
    rules = {(wanted if pattern == RC_TAGS else pattern, kind): who for (pattern, kind), who in TAG_RULES.items()}
    return [
        f"no active tag ruleset without exclude ({who}) gives {pattern} the rule {kind}"
        for (pattern, kind), who in rules.items()
        if not any(covers(have, pattern) and done == kind for have, done in granted)
    ]


def branch_gaps(read: Callable[[str], Any], rulesets: dict[int, dict[str, Any]], tag: str) -> list[str]:
    """B1 and B2 as GitHub applies them to the candidate's exact branch `release/TAG` (its effective rules)."""
    found: set[str] = set()
    for rule in read(f"rules/branches/release%2F{tag}"):
        kind = str(rule["type"])
        one = rulesets.get(int(rule["ruleset_id"]))
        fits = one is not None and one.get("target") == "branch" and bypass_fits(one, BRANCH_RULES.get(kind, ""))
        if kind in BRANCH_RULES and fits:
            found.add(kind)
    return [
        f"no active branch ruleset ({who}) gives release/{tag} the rule {kind}"
        for kind, who in BRANCH_RULES.items()
        if kind not in found
    ]


def ruleset_gaps(read: Callable[[str], Any], tag: str) -> tuple[list[str], set[tuple[str, str]]]:
    """The rules of B1, B2, B3', B4a and B4b that are missing, and the tag granted; one line when unreadable."""
    try:
        rulesets = active_rulesets(read)
        granted = tag_credits(rulesets)
        return branch_gaps(read, rulesets, tag) + tag_gaps(granted, tag_pattern(tag)), granted
    except UNREADABLE as exc:
        return [f"the rulesets cannot be read ({cause(exc)})"], set()


def admitted(read: Callable[[str], Any], environment: str) -> set[tuple[str, str]]:
    """The (name, type) pairs an environment's deployment policies admit."""
    policies = read(f"environments/{environment}/deployment-branch-policies?per_page=100")
    return {(str(row["name"]), str(row.get("type", "branch"))) for row in policies["branch_policies"]}


def environment_gaps(read: Callable[[str], Any], granted: set[tuple[str, str]], wanted: str = RC_TAGS) -> list[str]:
    """A1 and B5': the environments that admit the key and the signing secrets, read back.

    A1: `release` admits branch `main` only. B5': the signing environment admits tag `v*rc*` (or `v*`), and every tag
    pattern it admits has the key-only creation rule (else a hand-pushed tag of that shape reaches signing).
    """
    missing: list[str] = []
    try:
        if admitted(read, RELEASE_ENVIRONMENT) != {("main", "branch")}:
            missing.append(f"environment {RELEASE_ENVIRONMENT} does not admit branch main only")
    except UNREADABLE as exc:
        missing.append(f"environment {RELEASE_ENVIRONMENT} cannot be read ({cause(exc)})")
    try:
        tags = sorted(name for name, kind in admitted(read, SIGNING_ENVIRONMENT) if kind == "tag")
    except UNREADABLE as exc:
        return [*missing, f"environment {SIGNING_ENVIRONMENT} cannot be read ({cause(exc)})"]
    if not any(covers(f"refs/tags/{name}", wanted) for name in tags):
        missing.append(f"environment {SIGNING_ENVIRONMENT} does not admit tag {wanted.removeprefix('refs/tags/')}")
    missing += [
        f"environment {SIGNING_ENVIRONMENT} admits tag {name}, which no key-only creation rule covers"
        for name in tags
        if not any(covers(have, f"refs/tags/{name}") and kind == "creation" for have, kind in granted)
    ]
    return missing


def signing_policy(root: Path) -> ModuleType:
    """`scripts/release_signing_policy.py` of the tree at `root`: the one Publish runs on the tag (the stamp).

    Raises:
        CutError: It cannot be loaded.
    """
    path = (root / "scripts/release_signing_policy.py").resolve()
    key = f"_release_cut_policy_{abs(hash(str(path)))}"
    if key not in sys.modules:
        spec = importlib.util.spec_from_file_location(key, path)
        if spec is None or spec.loader is None:  # pragma: no cover - a file path always has a source loader
            msg = f"{path} cannot be loaded"
            raise CutError(msg)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        sys.modules[key] = module
    return sys.modules[key]


def ready(read: Callable[[str], Any], tag: str, channels: str, root: Path = ROOT) -> list[str]:
    """What still keeps this cut a dry run; empty when it may push. Anything unreadable counts as missing.

    The owner settings are read back, never set: the variable, the rulesets (B1, B2, B3', B4a, B4b), environment
    `release` (A1), the signing environment's tags (B5'), and the signing policy of the tree at `root` (the stamp,
    whose Publish runs on the tag) must admit the candidate's tag ref.

    Raises:
        CutError: `tag` is not a release candidate tag.
    """
    candidate_only(tag, channels)
    missing: list[str] = []
    if RC.fullmatch(tag) and CHANNEL not in re.split(r"[,\s]+", channels.strip()):
        missing.append(f"repository variable RELEASE_CHANNELS does not name {CHANNEL}")
    gaps, granted = ruleset_gaps(read, tag)
    missing += gaps + environment_gaps(read, granted, tag_pattern(tag))
    try:
        policy = signing_policy(root).TAG_REF
    except (*UNREADABLE, ImportError, AttributeError, SyntaxError) as exc:
        missing.append(f"the signing policy at {root} cannot be read ({type(exc).__name__})")
    else:
        if policy.fullmatch(f"refs/tags/{tag}") is None:
            missing.append(f"the stamped tree's signing policy does not sign refs/tags/{tag} in Publish")
    return missing


def pypi_index() -> dict[str, Any]:
    """PyPI's public record of the project: every release with its files; asked again after a server error."""

    def get(url: str) -> bytes:
        with urllib.request.urlopen(url, timeout=30) as answer:  # noqa: S310 - the fixed https address above
            return bytes(answer.read())

    found: dict[str, Any] = json.loads(script("plugin_tooling").retried(get, PYPI))
    return found


def pypi_used(index: Callable[[], dict[str, Any]] = pypi_index) -> int:
    """The bytes PyPI holds of the project: every file of every release, also a yanked one.

    Raises:
        ValueError: The answer names no files, or one of a negative size: it would look like plenty of room.
    """
    sizes = [int(row["size"]) for files in index()["releases"].values() for row in files]
    if not sizes or min(sizes) < 0:
        msg = "PyPI's answer names no files of the project, or one of a negative size"
        raise ValueError(msg)
    return sum(sizes)


def pypi_gap(index: Callable[[], dict[str, Any]] = pypi_index) -> list[str]:
    """Why PyPI's storage stops candidates; empty while the project's files are below 80% of the limit."""
    try:
        used = pypi_used(index) // 1_000_000
    except (*UNREADABLE, AttributeError) as exc:
        return [f"PyPI's use of the project cannot be read ({type(exc).__name__})"]
    if used < PYPI_STOP_MB:
        return []
    return [f"PyPI holds {used} MB of the project, candidates stop at {PYPI_STOP_MB} of {PYPI_LIMIT_MB} MB (ADR 0114)"]


def storage_gap(tag: str) -> list[str]:
    """`pypi_gap` for an rc; a plain candidate is not on PyPI, and Stable releases may use the rest of the limit."""
    return pypi_gap() if RC.fullmatch(tag) else []


def cliff_requirement(lock: str) -> str:
    """git-cliff's locked version and the hashes of its wheels, as one `--require-hashes` requirements line.

    Raises:
        CutError: The lock has no git-cliff with wheel hashes.
    """
    for package in tomllib.loads(lock).get("package", []):
        if package.get("name") == "git-cliff":
            hashes = [str(wheel["hash"]) for wheel in package.get("wheels", [])]
            if hashes and all(value.startswith("sha256:") for value in hashes):
                return f"git-cliff=={package['version']} " + " ".join(f"--hash={value}" for value in hashes)
    msg = "uv.lock has no git-cliff with wheel hashes"
    raise CutError(msg)


# ------------------------------------------------------------------------------------------------ command line
def github() -> tuple[Callable[[str], Any], Callable[[int], bytes]]:
    """The read-only GitHub readers of the release scripts (`gh api`, asked again unless GitHub clearly says no)."""
    command = script("release_base").candidate_module().command

    def read(path: str) -> Any:  # noqa: ANN401 - GitHub JSON that each reader validates
        return json.loads(command(["gh", "api", f"repos/{REPOSITORY}/{path}"]))

    def download(artifact: int) -> bytes:
        return bytes(command(["gh", "api", f"repos/{REPOSITORY}/actions/artifacts/{artifact}/zip"]))

    return read, download


def fetch(root: Path, *refs: str) -> None:
    """Fetch `refs` from origin, no tags; repeated like the other reads of GitHub, a tool error when it fails."""
    command = script("release_base").candidate_module().command
    command(["git", "-C", str(root), "fetch", "--quiet", "--no-tags", "origin", *refs], timeout=60)


def tags(root: Path) -> list[str]:
    """The release tags of this checkout (the caller fetched them from origin)."""
    return git(root, "tag", "--list", "v*").split()


def branches(root: Path) -> list[str]:
    """The `release/*` branches of origin as this checkout last fetched them, without `origin/`."""
    names = git(root, "for-each-ref", "--format=%(refname)", "refs/remotes/origin/release/").split()
    return [name.removeprefix("refs/remotes/origin/") for name in names]


def run_plan(args: argparse.Namespace) -> int:
    """`plan`: wait for a tested base, then print the cut as JSON (or that the newest release holds the base)."""
    rules = script("release_base")
    read, download = github()
    read = rules.remembering(read)  # over the whole wait: a red run that is deleted meanwhile still counts
    try:
        base = decide_base(
            lambda head: rules.decide(read, download, head, args.contains),
            lambda: rules.main_head(read),
            args.wait,
            clock=time.monotonic,
            sleep=time.sleep,
        )
        # main as it is now (the base may be newer than the checkout's main after the wait: Publish's rule needs it on
        # origin/main) and every release branch (a leftover branch counts as a taken number).
        fetch(
            args.root,
            base.sha,
            "+refs/heads/main:refs/remotes/origin/main",
            "+refs/heads/release/*:refs/remotes/origin/release/*",
        )
        plain = script("release_stage").plain_numbers(args.channels)
        found = plan(args.root, base.sha, tags(args.root), branches(args.root), plain=plain)
    except rules.Wait as exc:
        print(f"wait: {exc}", file=sys.stderr)
        return WAIT
    except rules.BaseError as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 1
    print(json.dumps(found or {"base": base.sha, "nothing": "the newest release already holds this base"}))
    return 0


def main(argv: list[str] | None = None) -> int:
    """The command line."""
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--root", type=Path, default=Path.cwd())
    commands = parser.add_subparsers(dest="command", required=True)
    planning = commands.add_parser("plan")
    planning.add_argument("--contains", help="a commit the base must contain (a request may name one)")
    planning.add_argument("--channels", default="", help="RELEASE_CHANNELS; `beta` cuts a plain number")
    planning.add_argument("--wait", type=float, default=0, help="seconds to wait for a tested base")
    stamping = commands.add_parser("stamp")
    stamping.add_argument("--version", required=True)
    stamping.add_argument("--section", type=Path, required=True, help="git-cliff's unreleased section of --version")
    stamping.add_argument("--intro", required=True)
    stamping.add_argument("--channels", default="")
    verifying = commands.add_parser("verify")
    verifying.add_argument("--tag", required=True)
    verifying.add_argument("--base", required=True)
    verifying.add_argument("--channels", default="")
    shaping = commands.add_parser("shape")
    shaping.add_argument("--tag", required=True)
    shaping.add_argument("--channels", default="")
    readying = commands.add_parser("ready")
    readying.add_argument("--tag", required=True)
    readying.add_argument("--channels", default="")
    commands.add_parser("cliff")
    args = parser.parse_args(argv)
    if args.command == "plan" and not (args.contains is None or SHA.fullmatch(args.contains)):
        parser.error("--contains takes a full 40-character SHA")
    try:
        if args.command == "plan":
            return run_plan(args)
        if args.command == "stamp":
            try:
                candidate_only(f"v{args.version}", args.channels)
            except CutError:
                parser.error("a cut stamps a release candidate X.Y.ZrcN only; finals keep the release pull request")
            text = section(args.section.read_text(encoding="utf-8"), args.version, args.intro)
            print("\n".join(stamp(args.root, args.version, text)))
        elif args.command == "verify":
            print(verify(args.root, args.tag, args.base, args.channels))
        elif args.command == "shape":
            candidate_only(args.tag, args.channels)
        elif args.command == "cliff":
            print(cliff_requirement((args.root / "uv.lock").read_text(encoding="utf-8")))
        else:
            missing = ready(github()[0], args.tag, args.channels, args.root) + storage_gap(args.tag)
            print(json.dumps({"push": not missing, "missing": missing}))
    except CutError as exc:
        print(f"refused: {exc}", file=sys.stderr)
        return 1
    except (*UNREADABLE, RuntimeError) as exc:
        print(f"tool error: {type(exc).__name__}: {exc}", file=sys.stderr)
        return TOOL_ERROR
    return 0


if __name__ == "__main__":
    os.environ.setdefault("GIT_TERMINAL_PROMPT", "0")
    sys.exit(main())
