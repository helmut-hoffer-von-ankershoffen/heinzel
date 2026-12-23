# /// script
# requires-python = ">=3.15"
# dependencies = []
# ///
"""The one answer to "build, candidate or release?" for a Core version (ADR 0114).

A plain number X.Y.Z says nothing about its stage: a candidate is built once under its plain number, and the very same
files become the release. So the stage is read from where the tag was cut and from the GitHub release's record, never
from the text of the version:

  X.Y.Z.devN                                                    build
  X.Y.ZrcN                                                      candidate, for good
  X.Y.Z on `main` (the release pull request)                    release
  X.Y.Z as the stamp on `release/vX.Y.Z`, not public yet, or
        public as a pre-release                                 candidate
  X.Y.Z as that stamp, public without the pre-release flag,
        with the promotion record `promotion.json`              release

Everything else is a contradiction and refused: an rc that is no pre-release, a stamp whose flag somebody cleared by
hand, a release of `main` flagged as pre-release, a plain tag that is neither on `main` nor its release branch's stamp.

  github TAG   print the stage, read from GitHub only (`gh`); for jobs that run on `main`
  commit TAG   print the tag's commit, read by its exact ref: a branch of the same name never counts
  signs TAG    may this tag's own Publish run sign? run in the tag's checkout; prints `candidate`, else refuses

The stage is a description, not a permission: a file called `promotion.json` can be written by whoever may write
releases. What cannot be undone, the upload to PyPI, asks `promoted_by` too: the record must be the one a promotion run
of ours wrote.

Exit 0 answered, 1 refused. Loads on Python 3.9, as `scripts/pypi_release.py`.
"""

from __future__ import annotations

import importlib.util
import io
import json
import os
import re
import sys
import zipfile
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping
    from types import ModuleType

BUILD, CANDIDATE, RELEASE = "build", "candidate", "release"
MAIN, BRANCH, ELSEWHERE = "main", "release branch", "elsewhere"
"""Where a tag's commit is: on `main`, the stamp at the head of `release/TAG`, or neither."""
_PLAIN = r"v(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)"
PLAIN = re.compile(_PLAIN)
RC = re.compile(_PLAIN + r"rc[1-9][0-9]*")
DEV = re.compile(r"(?:edge-)?" + _PLAIN + r"\.dev[1-9][0-9]*")
PROMOTION = "promotion.json"
"""The record a promotion writes on the GitHub release before it clears the pre-release flag."""
PLAIN_CHANNEL = "beta"
"""The value in the repository variable RELEASE_CHANNELS that switches candidates to plain numbers."""
SHA = re.compile(r"[0-9a-f]{40}")
REPOSITORY = "helmut-hoffer-von-ankershoffen/heinzel"
PROMOTE_WORKFLOW = ".github/workflows/promote.yml"
PROMOTE_JOBS = ("Judge the proofs of v{}", "Make v{} Stable")
"""The jobs of a promotion that judge and write; a third one uploads to PyPI, so the run itself is still going then."""
RECORD_ARTIFACT = "promotion-record"
MAX_RECORD, MAX_FILE, MAX_RUNS = 64 * 1024, 8 * 1024 * 1024, 10


class StageError(ValueError):
    """The facts contradict each other or cannot be read: there is no stage to act on."""


def plain_numbers(channels: str) -> bool:
    """Whether RELEASE_CHANNELS names `beta`: candidates then carry a plain number X.Y.Z, no longer X.Y.ZrcN."""
    return PLAIN_CHANNEL in re.split(r"[,\s]+", channels.strip())


def stage(tag: str, origin: str, release: Mapping[str, Any] | None = None) -> str:
    """The stage of `tag`, from where its commit is (`origin`) and its GitHub release (None: there is none).

    Raises:
        StageError: The tag is no version tag, or the facts contradict each other.
    """
    if DEV.fullmatch(tag):
        return BUILD
    if not (PLAIN.fullmatch(tag) or RC.fullmatch(tag)):
        msg = f"{tag!r} is no version tag vX.Y.Z or vX.Y.ZrcN"
        raise StageError(msg)
    flag = None
    if release is not None and release.get("draft") is not True:
        flag = release.get("prerelease")
        if release.get("tag_name") != tag or release.get("draft") is not False or type(flag) is not bool:
            msg = f"the GitHub release of {tag} cannot be read"
            raise StageError(msg)
    if RC.fullmatch(tag):
        found, wrong = CANDIDATE, "is a release candidate published without the pre-release flag" * (flag is False)
    elif origin == MAIN:
        found, wrong = RELEASE, "was released from main but is flagged as a pre-release" * (flag is True)
    elif origin == BRANCH:
        assets = (release or {}).get("assets") or []
        recorded = any(isinstance(asset, dict) and asset.get("name") == PROMOTION for asset in assets)
        found = RELEASE if flag is False else CANDIDATE
        wrong = f"lost its pre-release flag without a promotion ({PROMOTION} is missing)" * (
            flag is False and not recorded
        )
    else:
        found, wrong = "", f"is neither on main nor the stamp at the head of release/{tag}"
    if wrong:
        msg = f"{tag} {wrong}"
        raise StageError(msg)
    return found


def tag_commit(read: Callable[[str], Any], tag: str) -> str:
    """The commit the tag names, by its exact ref `refs/tags/TAG`.

    `commits/TAG` would not do: GitHub answers it with a branch of that name when there is one, and whoever may push
    can make a branch.

    Raises:
        StageError: There is no such tag, or it cannot be read down to a commit.
    """
    ref = read(f"git/ref/tags/{tag}") or {}
    target = (ref.get("object") or {}) if ref.get("ref") == f"refs/tags/{tag}" else {}
    if target.get("type") == "tag":  # annotated: the tag object names the commit
        target = (read(f"git/tags/{target.get('sha')}") or {}).get("object") or {}
    sha = target.get("sha")
    if target.get("type") != "commit" or not isinstance(sha, str) or not SHA.fullmatch(sha):
        msg = f"the commit of {tag} cannot be read"
        raise StageError(msg)
    return sha


def origin_on_github(read: Callable[[str], Any], tag: str) -> str:
    """Where the tag's commit is, read from GitHub."""
    sha = tag_commit(read, tag)
    if (read(f"compare/{sha}...main") or {}).get("status") in ("ahead", "identical"):
        return MAIN
    branch = read(f"branches/release/{tag}") or {}
    if branch.get("name") == f"release/{tag}" and (branch.get("commit") or {}).get("sha") == sha:
        return BRANCH
    return ELSEWHERE


def from_github(read: Callable[[str], Any], tag: str) -> str:
    """The stage of `tag`; `read` returns one REST resource of the Core repository, None when there is none."""
    if not PLAIN.fullmatch(tag):  # the shape already says it; the record may still contradict it
        return stage(tag, ELSEWHERE, read(f"releases/tags/{tag}") if RC.fullmatch(tag) else None)
    return stage(tag, origin_on_github(read, tag), read(f"releases/tags/{tag}"))


def base_on_main(read: Callable[[str], Any], commit: str) -> str:
    """The commit of `main` that `commit` was cut from: itself, or the one parent of a release-branch stamp.

    Raises:
        StageError: Neither is on `main`.
    """
    if _ahead(read, commit, _main(read)):
        return commit
    parents = (read(f"commits/{commit}") or {}).get("parents") or []
    parent = parents[0].get("sha") if len(parents) == 1 else None
    if not isinstance(parent, str) or not SHA.fullmatch(parent) or not _ahead(read, parent, _main(read)):
        msg = f"{commit[:9]} was not cut from a commit of main"
        raise StageError(msg)
    return parent


def _main(read: Callable[[str], Any]) -> str:
    """The head of the protected branch `main`, by its exact ref: a tag called `main` never counts.

    Raises:
        StageError: It cannot be read, or main is not protected.
    """
    ref = read("git/ref/heads/main") or {}
    sha = (ref.get("object") or {}).get("sha") if ref.get("ref") == "refs/heads/main" else None
    if not isinstance(sha, str) or not SHA.fullmatch(sha) or (read("branches/main") or {}).get("protected") is not True:
        msg = "the protected branch main cannot be read"
        raise StageError(msg)
    return sha


def _ahead(read: Callable[[str], Any], old: str, new: str) -> bool:
    """Whether `new` is `old` or descends from it."""
    return old == new or (read(f"compare/{old}...{new}") or {}).get("status") in ("ahead", "identical")


def ran_on_main(read: Callable[[str], Any], run: object, workflow: str, title: str, since: str) -> bool:
    """Whether `run` is a hand-started run of `workflow` with exactly this `title`, by code of the protected `main`.

    GitHub shows a tag's name in the same field as a branch's, so `head_branch` proves nothing: a tag called `main`
    can hold any workflow. What ran is the code at `head_sha`. That commit must be in the history of `main`, which is
    linear by its ruleset, and not older than `since`, the commit of `main` that the judged version was cut from. The
    judge itself comes from that version, so the run then knew every rule that the judge knows.
    """
    if not isinstance(run, dict):
        return False
    head = run.get("head_sha")
    return (
        type(run.get("id")) is int
        and run.get("path") == workflow
        and run.get("event") == "workflow_dispatch"
        and run.get("head_branch") == "main"
        and run.get("display_title") == title
        and all((run.get(key) or {}).get("full_name") == REPOSITORY for key in ("repository", "head_repository"))
        and isinstance(head, str)
        and SHA.fullmatch(head) is not None
        and _ahead(read, head, _main(read))
        and _ahead(read, since, head)
    )


def runs_titled(read: Callable[[str], Any], workflow: str, title: str) -> list[dict[str, Any]]:
    """The newest runs of `workflow` that show this title, newest first; nothing about them is checked yet."""
    name = workflow.rpartition("/")[2]
    data = read(f"actions/workflows/{name}/runs?branch=main&event=workflow_dispatch&per_page=100") or {}
    return [run for run in data.get("workflow_runs", []) if run.get("display_title") == title][:MAX_RUNS]


def by_operator(run: dict[str, Any], operators: str) -> bool:
    """Whether a release operator (RELEASE_OPERATORS) started the run, or started it again."""
    allowed = {name for name in re.split(r"[,\s]+", operators.strip()) if name}
    return all((run.get(key) or {}).get("login") in allowed for key in ("actor", "triggering_actor"))


def jobs_passed(read: Callable[[str], Any], run: int, names: tuple[str, ...]) -> bool:
    """Whether each named job of the run's latest attempt is there once and succeeded."""
    jobs = (read(f"actions/runs/{run}/jobs?filter=latest&per_page=100") or {}).get("jobs", [])
    passed = [job.get("name") for job in jobs if (job.get("status"), job.get("conclusion")) == ("completed", "success")]
    return all(passed.count(name) == 1 for name in names)


def promoted_by(  # noqa: PLR0913 - the readers, and what the record must be about
    read: Callable[[str], Any],
    download: Callable[[int], bytes],
    record: bytes,
    *,
    version: str,
    commit: str,
    wheel: str,
    operators: str,
) -> int:
    """The promotion run that wrote exactly this `record` for exactly this version, commit and wheel.

    The run is `promote.yml` by code of `main` (`ran_on_main`), started by a release operator, not a dry run (its title
    says so); its jobs that judge the proofs and make the version Stable succeeded; and its artifact holds the record
    byte for byte. Only that run can have made the artifact, so no file on the release counts by itself.

    Raises:
        StageError: The record is about something else, or no such run wrote it.
    """
    data = json.loads(record) if len(record) <= MAX_RECORD else None
    wanted = {"schema": 1, "project": "heinzel", "version": version, "commit": commit, "wheel_sha256": wheel}
    if not isinstance(data, dict) or any(data.get(key) != value for key, value in wanted.items()):
        msg = f"{PROMOTION} is not about v{version}, its commit and its wheel"
        raise StageError(msg)
    since, title = base_on_main(read, commit), f"Promote v{version}"
    for run in runs_titled(read, PROMOTE_WORKFLOW, title):
        if (
            ran_on_main(read, run, PROMOTE_WORKFLOW, title, since)
            and by_operator(run, operators)
            and jobs_passed(read, run["id"], tuple(name.format(version) for name in PROMOTE_JOBS))
            and run_file(read, download, run["id"], RECORD_ARTIFACT, PROMOTION) == record
        ):
            return int(run["id"])
    msg = f"no promotion run of v{version} by a release operator wrote this {PROMOTION}"
    raise StageError(msg)


def run_file(
    read: Callable[[str], Any], download: Callable[[int], bytes], run: int, artifact: str, name: str
) -> bytes | None:
    """The one file `name` in the run's one `artifact`, None when there is no such single file.

    Only the run itself can have made its artifact, so this is what a file on a release is compared with.
    """
    data = read(f"actions/runs/{run}/artifacts?name={artifact}&per_page=100") or {}
    rows = [row for row in data.get("artifacts", []) if row.get("name") == artifact]
    if len(rows) != 1 or rows[0].get("expired") is not False or (rows[0].get("workflow_run") or {}).get("id") != run:
        return None
    with zipfile.ZipFile(io.BytesIO(download(rows[0]["id"]))) as archive:
        if archive.namelist() != [name] or archive.getinfo(name).file_size > MAX_FILE:
            return None
        return archive.read(name)


def signs(tag: str, channels: str, origin: Callable[[], str], release: Callable[[], Mapping[str, Any] | None]) -> str:
    """The tag's own Publish run may sign it: it is a candidate, and a plain one is switched on and not public yet.

    An rc needs nothing more than its shape here, as before; the caller then runs the source rule and the signing
    policy for both. `origin` and `release` are read only for a plain number.

    Raises:
        StageError: It may not; a release is never signed at its own tag.
    """
    if RC.fullmatch(tag):
        return CANDIDATE
    if not PLAIN.fullmatch(tag) or not plain_numbers(channels):
        msg = f"{tag}: a final is signed from main, never at its own tag"
        raise StageError(msg)
    record = release()
    if stage(tag, origin(), record) != CANDIDATE:
        msg = f"{tag}: a final is signed from main, never at its own tag"
        raise StageError(msg)
    if record is not None and record.get("draft") is False:
        msg = f"{tag} is published already; its files are built and signed once"
        raise StageError(msg)
    return CANDIDATE


def sibling(name: str) -> ModuleType:
    """A reviewed sibling script of this checkout as a module, loaded by path once.

    Raises:
        StageError: It cannot be loaded.
    """
    key = f"_release_stage_{name}"
    if key not in sys.modules:
        spec = importlib.util.spec_from_file_location(key, Path(__file__).with_name(f"{name}.py"))
        if spec is None or spec.loader is None:  # pragma: no cover - a file path always has a source loader
            msg = f"scripts/{name}.py cannot be loaded"
            raise StageError(msg)
        module = importlib.util.module_from_spec(spec)
        sys.modules[key] = module
        spec.loader.exec_module(module)
    return sys.modules[key]


def origin_in_checkout(root: Path, tag: str) -> str:
    """Where the checked-out tag is, by the release source rule (`scripts/pypi_release.py`); it refuses all else."""
    rule = sibling("pypi_release")
    return BRANCH if rule.verify_source_rule(root, tag, rule.verify_checkout(root, tag)) else MAIN


def main(arguments: list[str]) -> int:
    """The command line."""
    if len(arguments) != 2 or arguments[0] not in ("github", "commit", "signs"):  # noqa: PLR2004 - the command and the tag
        print("Usage: release_stage.py {github,commit,signs} TAG", file=sys.stderr)
        return 2
    command, tag = arguments
    try:
        if command == "github":
            print(from_github(sibling("release_chain").get, tag))
        elif command == "commit":
            print(tag_commit(sibling("release_chain").get, tag))
        else:
            print(
                signs(
                    tag,
                    os.environ.get("RELEASE_CHANNELS", ""),
                    lambda: origin_in_checkout(Path.cwd(), tag),
                    lambda: sibling("release_chain").get(f"releases/tags/{tag}"),
                )
            )
    except (ValueError, RuntimeError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
