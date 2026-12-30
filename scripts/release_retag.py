# /// script
# requires-python = ">=3.15"
# dependencies = []
# ///
"""What Release tag does with an existing release tag: create, nothing, publish again, replace, or refuse (ADR 0172).

  release_retag.py decide TAG SHA --record FILE --message FILE

Release tag runs this on the merged release commit SHA before it pushes anything. It prints `action=ACTION` for
GITHUB_OUTPUT and, for a new or replaced tag, writes the annotated tag message; for a replacement it also writes the
JSON record (original tag object, its commit, the failed run) that the run uploads.

- `create`: no such tag.
- `noop`: the tag points at SHA and its GitHub release is published, or the tag belongs to a published release.
- `republish`: the tag points at SHA, nothing is published (a draft GitHub release, which a failed Publish leaves
  before its commit point, is deleted first), and no other Release tag run of SHA is running and the
  last one did not succeed: Publish runs again on the same tag.
- `replace`: the tag points at an older commit that SHA descends from, every publication surface is absent (no GitHub
  release, draft included; PyPI has no such version; the plugins repository has no `app-vX.Y.Z` where readable, and
  composition needs a published Core wheel), and the last Release tag run of the old commit completed with `failure`
  while none is running. The old tag is deleted and the tag is created on SHA.
- `refuse`: anything else, with the reason; nothing is changed.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import os
import re
import subprocess
import sys
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

REPOSITORY = "helmut-hoffer-von-ankershoffen/heinzel"
PLUGINS = "helmut-hoffer-von-ankershoffen/heinzel-plugins"
TAG = re.compile(r"v(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)(?:rc[1-9][0-9]*)?")
"""A release tag: the final vX.Y.Z or its release candidate vX.Y.ZrcN (N from 1)."""
SHA = re.compile(r"[0-9a-f]{40}")
WORKFLOWS = ("release-tag.yml", "publish.yml")
PAGE, RELEASE_PAGES = 100, 50
MANIFEST = "artifact-manifest.json"


class RetagError(Exception):
    """A fact could not be read; nothing may change."""


@dataclass
class Facts:
    """What GitHub and PyPI say about one release tag."""

    tag_object: str = ""  # the tag ref's object (an annotated tag object, or a commit for a lightweight tag)
    tag_commit: str = ""  # the commit the tag points at; "" when there is no tag
    release: dict[str, Any] | None = None  # the GitHub release of the tag, draft included
    pypi: bool = False  # PyPI has the version
    app: bool = False  # the plugins repository has app-vX.Y.Z
    runs: list[dict[str, Any]] = field(default_factory=list)  # Release tag and Publish runs of the tag's commit
    current: list[dict[str, Any]] = field(default_factory=list)  # other runs of SHA
    descends: bool = False  # SHA has the tag's commit in its history


@dataclass(frozen=True)
class Decision:
    """The action and, for a replacement, its record."""

    action: str
    reason: str
    record: dict[str, Any] | None = None
    delete_draft: bool = False  # republish: a draft left by a failed run of this commit goes first


def _published(facts: Facts) -> list[str]:
    surfaces = []
    if facts.release is not None:
        surfaces.append("GitHub release" + (" (draft)" if facts.release.get("draft") else ""))
    if facts.pypi:
        surfaces.append("PyPI")
    if facts.app:
        surfaces.append("composed app")
    return surfaces


def _latest(runs: list[dict[str, Any]]) -> dict[str, Any] | None:
    return max(runs, key=lambda row: int(row.get("id", 0)), default=None)


def _running(runs: list[dict[str, Any]]) -> bool:
    return any(row.get("status") != "completed" for row in runs)


def _on_this_commit(tag: str, sha: str, facts: Facts, published: list[str]) -> Decision:
    assets = {asset.get("name") for asset in (facts.release or {}).get("assets", [])}
    if facts.release is not None and not facts.release.get("draft") and MANIFEST in assets:
        return Decision("noop", f"{tag} is published with its producer manifest")
    draft = facts.release is not None and bool(facts.release.get("draft"))
    if [surface for surface in published if not surface.startswith("GitHub release (draft)")]:
        return Decision("refuse", f"{tag} is partly published ({', '.join(published)}): a person decides")
    if _running(facts.current):
        return Decision("refuse", f"another Release tag run of {sha[:12]} is running")
    last = _latest(facts.current)
    if last is not None and last.get("conclusion") == "success":
        return Decision("refuse", f"run {last.get('id')} succeeded but {tag} is not published: a person looks")
    reason = f"{tag} on {sha[:12]} is unpublished{' (a draft is deleted first)' if draft else ''}: Publish runs again"
    return Decision("republish", reason, delete_draft=draft)


def _on_an_older_commit(tag: str, sha: str, facts: Facts, published: list[str]) -> Decision:
    old = facts.tag_commit[:12]
    if published:
        return Decision("refuse", f"{tag} on {old} is published ({', '.join(published)}); never replaced")
    if not facts.descends:
        return Decision("refuse", f"{sha[:12]} does not descend from the tagged {old}")
    if _running(facts.runs):
        return Decision("refuse", f"a release run of {old} is still running")
    failed = _latest(facts.runs)
    if failed is None or failed.get("status") != "completed" or failed.get("conclusion") != "failure":
        return Decision("refuse", f"no failed release run of {old} to record")
    record = {
        "schema": 1,
        "tag": tag,
        "replaced_object": facts.tag_object,
        "replaced_commit": facts.tag_commit,
        "failed_run": int(failed["id"]),
        "failed_run_url": failed.get("html_url", ""),
        "commit": sha,
    }
    return Decision("replace", f"{tag} on {old} failed in run {failed['id']} unpublished", record)


def decide(tag: str, sha: str, facts: Facts) -> Decision:
    """The pure decision from the facts."""
    if not TAG.fullmatch(tag) or not SHA.fullmatch(sha):
        return Decision("refuse", "invalid release tag or commit")
    if not facts.tag_commit:
        return Decision("create", f"{tag} does not exist")
    if facts.tag_commit == sha:
        return _on_this_commit(tag, sha, facts, _published(facts))
    return _on_an_older_commit(tag, sha, facts, _published(facts))


def message(tag: str, decision: Decision) -> str:
    """The annotated tag message; a replacement names what it replaces."""
    if decision.record is None:
        return f"{tag}\n"
    record = decision.record
    return (
        f"{tag}\n\nReplaces tag object {record['replaced_object']} (commit {record['replaced_commit']}) after failed "
        f"release run {record['failed_run']}; nothing of it was published.\n"
    )


# ----------------------------------------------------------------------------- reading the facts
def sibling(name: str) -> Any:  # noqa: ANN401 - a reviewed script of this checkout, loaded by path once
    """`scripts/NAME.py`, for its reads that are asked again after an outage."""
    key = f"_release_retag_{name}"
    if key not in sys.modules:
        spec = importlib.util.spec_from_file_location(key, Path(__file__).with_name(f"{name}.py"))
        assert spec  # noqa: S101 - the file is part of this checkout
        assert spec.loader  # noqa: S101
        module = importlib.util.module_from_spec(spec)
        sys.modules[key] = module
        spec.loader.exec_module(module)
    return sys.modules[key]


def gh_api(path: str) -> Any:  # noqa: ANN401 - JSON
    """One GET with the job's token, asked again when GitHub did not answer; None for a 404.

    Raises:
        RetagError: Any other failure.
    """
    candidate = sibling("release_candidate")
    try:
        answer = candidate.command(["gh", "api", path], 120)
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as exc:
        said = candidate.said(exc)
        if "HTTP 404" in said:
            return None
        msg = f"gh api {path} failed. {said}"
        raise RetagError(msg) from exc
    return json.loads(answer) if answer.strip() else {}


def pypi_has(version: str) -> bool:
    """PyPI's answer for the version; anything but 200 or 404 is no answer.

    Raises:
        RetagError: PyPI did not answer.
    """

    def get(url: str) -> bytes:
        with urllib.request.urlopen(url, timeout=30):  # noqa: S310 - the fixed https address below
            return b""

    try:
        sibling("plugin_tooling").retried(get, f"https://pypi.org/pypi/heinzel/{version}/json")
    except urllib.error.HTTPError as exc:
        if exc.code == 404:  # noqa: PLR2004 - HTTP status
            return False
        msg = f"PyPI answered HTTP {exc.code}"
        raise RetagError(msg) from exc
    except OSError as exc:
        msg = f"PyPI did not answer: {exc}"
        raise RetagError(msg) from exc
    return True


def gather(
    tag: str,
    sha: str,
    *,
    run_id: int,
    get: Callable[[str], Any] = gh_api,
    pypi: Callable[[str], bool] = pypi_has,
) -> Facts:
    """Read every fact the decision needs.

    Raises:
        RetagError: A fact could not be read.
    """
    facts = Facts()
    ref = get(f"repos/{REPOSITORY}/git/ref/tags/{tag}")
    if ref is None:
        return facts
    target = ref.get("object") or {}
    facts.tag_object = str(target.get("sha", ""))
    if target.get("type") == "tag":
        facts.tag_commit = str(
            ((get(f"repos/{REPOSITORY}/git/tags/{facts.tag_object}") or {}).get("object") or {}).get("sha", "")
        )
    else:
        facts.tag_commit = facts.tag_object
    if not SHA.fullmatch(facts.tag_commit):
        msg = f"{tag} does not resolve to a commit"
        raise RetagError(msg)
    for page in range(1, RELEASE_PAGES + 1):  # a draft of this tag counts too, and GitHub lists all drafts first
        releases = get(f"repos/{REPOSITORY}/releases?per_page={PAGE}" + (f"&page={page}" if page > 1 else "")) or []
        facts.release = next((row for row in releases if row.get("tag_name") == tag), None)
        if facts.release is not None or len(releases) < PAGE:
            break
    facts.pypi = pypi(tag[1:])
    facts.app = get(f"repos/{PLUGINS}/releases/tags/app-{tag}") is not None

    def runs_of(commit: str) -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = []
        for workflow in WORKFLOWS:
            data = get(f"repos/{REPOSITORY}/actions/workflows/{workflow}/runs?head_sha={commit}&per_page=50") or {}
            rows += data.get("workflow_runs", [])
        return [row for row in rows if row.get("id") != run_id]

    facts.runs = runs_of(facts.tag_commit)
    facts.current = runs_of(sha) if facts.tag_commit == sha else []
    if facts.tag_commit != sha:
        compare = get(f"repos/{REPOSITORY}/compare/{facts.tag_commit}...{sha}") or {}
        facts.descends = compare.get("status") == "ahead" and compare.get("behind_by") == 0
    return facts


def main(argv: Sequence[str] | None = None) -> int:
    """The command line; exit 0 for every decision but a refusal or an unreadable fact."""
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    one = sub.add_parser("decide")
    one.add_argument("tag")
    one.add_argument("sha")
    one.add_argument("--record", type=Path, required=True)
    one.add_argument("--message", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        decision = decide(
            args.tag, args.sha, gather(args.tag, args.sha, run_id=int(os.environ.get("GITHUB_RUN_ID", "0")))
        )
    except (RetagError, ValueError, KeyError, TypeError) as exc:
        print(f"error: release tag facts: {exc}", file=sys.stderr)
        return 1
    print(f"{decision.action}: {decision.reason}", file=sys.stderr)
    if decision.action == "refuse":
        return 1
    if decision.action in {"create", "replace"}:
        args.message.write_text(message(args.tag, decision), encoding="utf-8")
    if decision.record is not None:
        args.record.write_text(json.dumps(decision.record, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(f"action={decision.action}")
    if decision.delete_draft:
        print("delete_draft=true")
    return 0


if __name__ == "__main__":
    sys.exit(main())
