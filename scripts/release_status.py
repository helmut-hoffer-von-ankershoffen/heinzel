# /// script
# requires-python = ">=3.15"
# dependencies = []
# ///
"""The stage table of one Core release from GitHub and PyPI (ADR 0172); `sm release status` and `sm why` render it.

  release_status.py X.Y.Z|X.Y.ZrcN [--json]

Rows: each `release/<stage>` commit status on the tag's commit (newest per stage: state, description, run link),
then the primary facts the irreversible steps read themselves: the tag, the GitHub release with its producer
manifest, Latest, the acceptance marker and PyPI. Read-only; it needs a token with read access (GH_TOKEN).
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from dataclasses import asdict, dataclass
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Callable, Sequence

VERSION = re.compile(r"(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)(?:rc[1-9][0-9]*)?")
"""An exact version: the final X.Y.Z or its release candidate X.Y.ZrcN (N from 1)."""
ORDER = ("tag", "sign-swift", "sign-electron", "github", "tail", "pypi", "compose", "acceptance", "verdict", "ios")


@dataclass(frozen=True)
class Row:
    """One stage or fact."""

    stage: str
    state: str
    detail: str = ""
    url: str = ""


def _order(stage: str) -> int:
    return ORDER.index(stage) if stage in ORDER else len(ORDER)


def stage_rows(statuses: list[dict[str, Any]]) -> list[Row]:
    """The newest status per `release/<stage>` context, in pipeline order (GitHub lists newest first)."""
    newest: dict[str, Row] = {}
    for item in statuses:
        context = str(item.get("context", ""))
        if not context.startswith("release/"):
            continue
        stage = context.removeprefix("release/")
        if stage not in newest:
            newest[stage] = Row(
                stage, str(item.get("state", "")), str(item.get("description") or ""), str(item.get("target_url") or "")
            )
    return sorted(newest.values(), key=lambda row: _order(row.stage))


def fact_rows(release: dict[str, Any] | None, latest_tag: str, tag: str, pypi: bool) -> list[Row]:
    """The primary facts, independent of any status."""
    assets = {asset.get("name") for asset in (release or {}).get("assets", [])}
    published = release is not None and not release.get("draft") and "artifact-manifest.json" in assets
    return [
        Row("fact:github-release", "yes" if published else ("draft" if release else "no")),
        Row("fact:acceptance-marker", "yes" if "acceptance.json" in assets else "no"),
        Row("fact:latest", "yes" if latest_tag == tag else f"no ({latest_tag or '?'})"),
        Row("fact:pypi", "yes" if pypi else "no"),
    ]


def gather(version: str, get: Callable[[str], Any], pypi: Callable[[str], bool]) -> list[Row]:
    """Read the statuses and the facts.

    Raises:
        ValueError: The version is no X.Y.Z or X.Y.ZrcN.
    """
    if not VERSION.fullmatch(version):
        msg = "VERSION must be X.Y.Z or X.Y.ZrcN"
        raise ValueError(msg)
    tag = f"v{version}"
    ref = get(f"git/ref/tags/{tag}")
    if ref is None:
        return [Row("fact:tag", "no")]
    target = ref.get("object") or {}
    commit = str(target.get("sha", ""))
    if target.get("type") == "tag":
        commit = str(((get(f"git/tags/{commit}") or {}).get("object") or {}).get("sha", ""))
    statuses = get(f"commits/{commit}/statuses?per_page=100") or []
    release = get(f"releases/tags/{tag}")
    latest = (get("releases/latest") or {}).get("tag_name", "")
    return [Row("fact:tag", "yes", commit), *stage_rows(statuses), *fact_rows(release, latest, tag, pypi(version))]


def audit_record(version: str, get: Callable[[str], Any], rows: list[Row]) -> dict[str, Any]:
    """The release's audit record (`release-record.json`, uploaded beside `acceptance.json` at the verdict).

    Every `release/*` status with its whole history (GitHub keeps each post per context), the Release control runs
    of this version (actor, act, conclusion), and the stage table at the time of writing. Statuses alone are
    forgeable, so the record also keeps the primary facts; it is evidence of who did what, never a gate.
    """
    commit = next((row.detail for row in rows if row.stage == "fact:tag"), "")
    history = []
    if commit:
        history = [
            {key: item.get(key) for key in ("context", "state", "description", "target_url", "created_at")}
            | {"creator": (item.get("creator") or {}).get("login", "")}
            for item in get(f"commits/{commit}/statuses?per_page=100") or []
            if str(item.get("context", "")).startswith("release/")
        ]
    controls = [
        {key: run.get(key) for key in ("id", "display_title", "conclusion", "created_at", "html_url")}
        | {"actor": (run.get("actor") or {}).get("login", "")}
        for run in (get("actions/workflows/release-control.yml/runs?per_page=100") or {}).get("workflow_runs", [])
        if str(run.get("display_title", "")).startswith(f"Release control v{version}:")
    ]
    return {
        "schema": 1,
        "version": version,
        "commit": commit,
        "statuses": history,
        "control_runs": controls,
        "table": [asdict(row) for row in rows],
    }


def render(rows: list[Row]) -> str:
    """A plain table."""
    width = max(len(row.stage) for row in rows)
    return "\n".join(f"{row.stage:<{width}}  {row.state:<8}  {row.detail}  {row.url}".rstrip() for row in rows)


def main(argv: Sequence[str] | None = None) -> int:
    """The command line."""
    import importlib.util  # noqa: PLC0415 - the readers of the sibling script, only for the command line
    from pathlib import Path  # noqa: PLC0415

    spec = importlib.util.spec_from_file_location("_status_retag", Path(__file__).with_name("release_retag.py"))
    if spec is None or spec.loader is None:
        return 1
    retag = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = retag
    spec.loader.exec_module(retag)
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("version")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--record", type=Path, help="also write the audit record (release-record.json) here")
    args = parser.parse_args(argv)
    try:

        def read(path: str) -> Any:  # noqa: ANN401 - JSON
            return retag.gh_api(f"repos/{retag.REPOSITORY}/{path}")

        rows = gather(args.version, read, retag.pypi_has)
        if args.record:
            args.record.write_text(
                json.dumps(audit_record(args.version, read, rows), indent=2) + "\n", encoding="utf-8"
            )
    except (ValueError, retag.RetagError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    print(json.dumps([asdict(row) for row in rows], indent=2) if args.json else render(rows))
    return 0


if __name__ == "__main__":
    sys.exit(main())
