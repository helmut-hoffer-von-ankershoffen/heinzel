# /// script
# requires-python = ">=3.15"
# dependencies = []
# ///
"""The policy that replaces the click on the Apple signing environments (ADR 0172, ADR 0114).

`macos-developer-id` and `app-store-connect` have no required reviewer; GitHub admits only protected `main` to them
(and, once the owner applies the release-branch settings, protected `v*` tags). Each job that names one runs this
check before any step reads a secret:

  release_signing_policy.py publish --reviewed SHA      Developer ID signing and notarization in Publish
  release_signing_policy.py testflight --reviewed SHA   the iOS TestFlight upload in Release iOS

Every run needs the core repository, a GitHub-hosted runner or one of the owner's ephemeral VM runners (one JIT runner
per job in a fresh VM, destroyed after it: RUNNER_NAME `ghr-HOST-SLOT-YYYYmmdd-HHMMSS` and the marker
HEINZEL_VM_RUNNER=ephemeral-jit its image sets; no other self-hosted runner), a run attempt of at most MAX_ATTEMPTS
and an exact admitted commit (`--reviewed`). Then exactly two ref shapes are admitted, and every other ref is refused:

- **`refs/heads/main`, protected** (every release cut on `main`): a push or dispatch event and the official caller
  workflow at `main` (`release-tag.yml` for Publish, `release-ios.yml` for TestFlight). Publish signs the commit it
  runs on; Release iOS uploads the release tag's commit, which its job binds by the release source rule first.
- **`refs/tags/vX.Y.Z` or `refs/tags/vX.Y.ZrcN`, protected, Publish only** (a release-branch release, ADR 0114; a
  candidate cut by `candidate.yml` is one): the push of that tag, the workflow `publish.yml` at that same tag, the
  admitted commit equal to the run's commit, the release source rule (`scripts/pypi_release.py`: this checkout is the
  tag, one stamp commit on `release/<tag>` whose parent is on `main`, release files only) and the base rule on the
  stamp's parent (`scripts/release_base.py`: its tree is tested and `main` is not known red at it). A tag on a `main`
  commit is not signed by its own tag run: Release tag at `main` signs it. A condition that cannot be read refuses.
  While the base rule only waits (a run's first attempt failed and its retry, or a newer run, has not decided yet; or
  `main` moved while it was read), the job asks again for at most BASE_WAIT seconds and then refuses.
  GitHub admits a tag run to the environment only once the owner's settings protect the tag (the settings note,
  B3' and B5'); until then this shape is never reached with the secrets.

Exit 0 admitted, 1 refused with the reason.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import os
import re
import sys
import time
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping, Sequence

ROOT = Path(__file__).resolve().parents[1]
REPOSITORY = "helmut-hoffer-von-ankershoffen/heinzel"
MAIN = "refs/heads/main"
CALLERS = {"publish": "release-tag.yml", "testflight": "release-ios.yml"}
TAG_WORKFLOW = "publish.yml"
"""The workflow of a release tag's own run; only Publish signs there."""
TAG_REF = re.compile(r"refs/tags/(v(?:0|[1-9]\d*)\.(?:0|[1-9]\d*)\.(?:0|[1-9]\d*)(?:rc[1-9]\d*)?)", re.ASCII)
"""A release tag, final or candidate: the shape of `TAG` in scripts/pypi_release.py (a unit test keeps them equal).

ASCII: `\\d` is the digits 0 to 9 only, never another script's digits."""
EVENTS = frozenset({"push", "workflow_dispatch"})
MAX_ATTEMPTS = 3  # as scripts/release_candidate.py: the first attempt and two reruns of failed jobs
BASE_WAIT, BASE_POLL = 1200, 60
"""Seconds to wait for a retry on `main`, as the cut does (`release_cut.py plan --wait 1200` in candidate.yml), and
between two reads. The signing jobs' `timeout-minutes` in publish.yml hold this time on top of the notarization."""
SHA = re.compile(r"[0-9a-f]{40}")
# The VM runners of the Mac mini, the Mac mini Pro and the MacBook Air (owner rule 12-11).
VM_RUNNER = re.compile(r"ghr-(mini|mini-pro|air)-\d+-\d{8}-\d{6}")
VM_MARKER = ("HEINZEL_VM_RUNNER", "ephemeral-jit")  # set in the VM runner's .env by the golden image


def trusted_runner(env: Mapping[str, str]) -> bool:
    """A GitHub-hosted runner, or one of the owner's ephemeral VM runners; never any other self-hosted runner."""
    if env.get("RUNNER_ENVIRONMENT") == "github-hosted":
        return True
    return (
        env.get("RUNNER_ENVIRONMENT") == "self-hosted"
        and bool(VM_RUNNER.fullmatch(env.get("RUNNER_NAME", "")))
        and env.get(VM_MARKER[0]) == VM_MARKER[1]
    )


class PolicyError(Exception):
    """The run may not use the signing environment."""


class MainMoved(PolicyError):  # noqa: N818 - a state, as release_base.Wait
    """`main` moved while the base was read: nothing was judged, a later read decides."""


def script(name: str) -> Any:  # noqa: ANN401 - a reviewed sibling script loaded by path
    """A sibling release script of this checkout as a module.

    Raises:
        PolicyError: It cannot be loaded.
    """
    loaded = sys.modules.get(f"_signing_policy_{name}")
    if loaded is not None:
        return loaded
    spec = importlib.util.spec_from_file_location(f"_signing_policy_{name}", ROOT / "scripts" / f"{name}.py")
    if spec is None or spec.loader is None:  # pragma: no cover - a file path always has a source loader
        msg = f"scripts/{name}.py cannot be loaded"
        raise PolicyError(msg)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def release_source(tag: str, sha: str, root: Path = ROOT) -> str:
    """The parent of the release-branch stamp that `tag` names and this checkout holds (the release source rule).

    Raises:
        PolicyError: The checkout is not the tag at `sha`, the rule refuses it, or the tag is on `main` itself.
    """
    try:
        rule = script("pypi_release")
        commit = rule.verify_checkout(root, tag)
        parent = rule.verify_source_rule(root, tag, commit)
    except PolicyError:
        raise
    except Exception as exc:
        raise PolicyError(str(exc) or type(exc).__name__) from exc
    if commit != sha:
        msg = "the tag's commit differs from this run's commit"
        raise PolicyError(msg)
    if not (isinstance(parent, str) and SHA.fullmatch(parent)):
        msg = "a tag run signs only a release-branch stamp; Release tag at main signs a release cut on main"
        raise PolicyError(msg)
    return parent


def check_base(rules: Any, read: Callable[[str], Any], download: Callable[[int], bytes], parent: str) -> None:  # noqa: ANN401 - scripts/release_base.py
    """The base rule on `parent`, read from GitHub now: its tree is tested and `main` is not known red at it.

    `main`'s first-parent commits after `parent` are read for the runs that cover it; the commits up to `parent` are
    judged as `release_base.py base` judges them.

    Raises:
        PolicyError: `parent` is not within reach of `main`'s head or not tested.
        MainMoved: `main` moved meanwhile.
        BaseError: `main` is known red at `parent` (scripts/release_base.py).
        Wait: A failed first attempt there has no decided retry yet (scripts/release_base.py).
    """
    head = rules.main_head(read)
    later: list[Any] = []
    sha = head
    while sha != parent:
        if not sha or len(later) >= rules.WINDOW:
            msg = f"the base {parent[:9]} is not among main's last {rules.WINDOW} first-parent commits"
            raise PolicyError(msg)
        data = read(f"commits/{sha}")
        if not (isinstance(data, dict) and data.get("sha") == sha):
            msg = f"cannot read commit {sha}"
            raise PolicyError(msg)
        commit = rules.Commit(sha, data["commit"]["tree"]["sha"])
        commit.push, commit.macos = rules.main_runs(read, sha)
        later.append(commit)
        parents = data.get("parents") or []
        sha = parents[0]["sha"] if parents else ""
    try:
        approved = rules.blob_digests(read, head)
    except rules.ToolError:  # no recorder on main: no receipt counts, only the base's own push run
        approved = None
    before = rules.collect(read, download, parent, approved)
    if not (before and before[-1].sha == parent and rules.tested(before)[-1]):
        msg = f"the tree of the base {parent[:9]} is not tested"
        raise PolicyError(msg)
    rules.red([*before, *reversed(later)], len(before) - 1)
    if rules.main_head(read) != head:
        msg = "main moved while the base was read; run the job again"
        raise MainMoved(msg)


def decided_base(
    rules: Any,  # noqa: ANN401 - scripts/release_base.py
    check: Callable[[], None],
    *,
    clock: Callable[[], float],
    sleep: Callable[[float], None],
) -> None:
    """`check` until it admits or refuses, asked again every BASE_POLL seconds for at most BASE_WAIT while it waits.

    Only a base that is not decided yet waits: a red `main`, an untested tree and unreadable evidence refuse at once,
    and a wait that outlives the time refuses too.

    Raises:
        MainMoved: `main` still moved during the last read.
        Wait: The base was still not decided.
    """
    deadline = clock() + BASE_WAIT
    while True:
        try:
            return check()
        except (rules.Wait, MainMoved) as exc:
            if clock() + BASE_POLL > deadline:
                raise
            print(f"wait signing policy: {exc}", file=sys.stderr, flush=True)
            sleep(BASE_POLL)


def tested_base(parent: str) -> None:
    """`check_base` against GitHub, through the reviewed read-only `gh` calls of scripts/release_candidate.py.

    Raises:
        PolicyError: The base rule refuses, still waits after BASE_WAIT seconds, or cannot be read.
    """
    try:
        rules = script("release_base")
        command = rules.candidate_module().command

        def fetch(path: str) -> Any:  # noqa: ANN401 - GitHub JSON that each reader validates
            return json.loads(command(["gh", "api", f"repos/{REPOSITORY}/{path}"]))

        def download(artifact: int) -> bytes:
            return bytes(command(["gh", "api", f"repos/{REPOSITORY}/actions/artifacts/{artifact}/zip"]))

        read = rules.remembering(fetch)  # over the whole wait: a red run that is deleted meanwhile still counts
        decided_base(rules, lambda: check_base(rules, read, download, parent), clock=time.monotonic, sleep=time.sleep)
    except PolicyError:
        raise
    except Exception as exc:
        msg = f"the base rule does not admit {parent[:9]}: {type(exc).__name__}: {exc}"
        raise PolicyError(msg) from exc


def first_broken(rules: Sequence[tuple[bool, str]]) -> None:
    """Refuse with the first broken rule.

    Raises:
        PolicyError: A rule is broken.
    """
    for ok, reason in rules:
        if not ok:
            raise PolicyError(reason)


def admit(
    env: Mapping[str, str],
    surface: str,
    reviewed: str,
    *,
    source: Callable[[str, str], str] = release_source,
    base: Callable[[str], None] = tested_base,
) -> str:
    """Return the admitted commit.

    `source` and `base` are the release source rule and the base rule of a tag run; they raise PolicyError.

    Raises:
        PolicyError: Any rule of the policy is broken; the message names the first.
    """
    caller = CALLERS.get(surface)
    attempt = env.get("GITHUB_RUN_ATTEMPT", "")
    sha = env.get("GITHUB_SHA", "")
    ref = env.get("GITHUB_REF", "")
    tag = TAG_REF.fullmatch(ref) if surface == "publish" else None
    workflow = f"{REPOSITORY}/.github/workflows/"
    first_broken(
        [
            (caller is not None, f"unknown signing surface {surface!r}"),
            (env.get("GITHUB_REPOSITORY") == REPOSITORY, "signing runs only in the core repository"),
            (trusted_runner(env), "signing runs only on a GitHub-hosted runner or the owner's ephemeral VM runners"),
            (ref == MAIN or tag is not None, "signing runs only from main, or in Publish from the release's own tag"),
        ]
    )
    if tag is None:
        first_broken(
            [
                (env.get("GITHUB_REF_PROTECTED") == "true", "main is not protected"),
                (env.get("GITHUB_EVENT_NAME") in EVENTS, "signing runs only on a push or a dispatch"),
                (
                    env.get("GITHUB_WORKFLOW_REF") == f"{workflow}{caller}@{MAIN}",
                    f"signing is called only by {caller} at main",
                ),
            ]
        )
    else:
        first_broken(
            [
                (env.get("GITHUB_REF_TYPE") == "tag", "the release ref is not a tag"),
                (env.get("GITHUB_REF_PROTECTED") == "true", "the release tag is not protected"),
                (env.get("GITHUB_EVENT_NAME") == "push", "a tag run signs only on the push of its tag"),
                (
                    env.get("GITHUB_WORKFLOW_REF") == f"{workflow}{TAG_WORKFLOW}@{ref}",
                    f"a tag run signs only in {TAG_WORKFLOW} at that tag",
                ),
            ]
        )
    first_broken(
        [
            (
                attempt.isdigit() and 1 <= int(attempt) <= MAX_ATTEMPTS,
                f"run attempt {attempt or '?'} is past the limit",
            ),
            (bool(SHA.fullmatch(sha)) and bool(SHA.fullmatch(reviewed)), "no exact commit to admit"),
            # Publish signs the commit it runs on; Release iOS runs on main's tip and uploads the tag's commit, which
            # its job binds by the release source rule before this check.
            (surface != "publish" or reviewed == sha, "the admitted commit differs from this run's commit"),
        ]
    )
    if tag is not None:  # last: only a run that passed every cheap rule reads the checkout and GitHub
        base(source(tag[1], sha))
    return reviewed


def main(argv: Sequence[str] | None = None) -> int:
    """The command line."""
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("surface", choices=sorted(CALLERS))
    parser.add_argument("--reviewed", required=True)
    args = parser.parse_args(argv)
    try:
        sha = admit(os.environ, args.surface, args.reviewed)
    except PolicyError as exc:
        print(f"error: signing policy: {exc}", file=sys.stderr)
        return 1
    print(f"ok   signing policy: {args.surface} of {sha} admitted")
    return 0


if __name__ == "__main__":
    sys.exit(main())
