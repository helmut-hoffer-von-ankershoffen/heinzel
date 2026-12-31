"""Generate the separate, exact-source schedule workload contract; never authorize recovery.

Run with the repository's locked environment: uv run --no-sync python scripts/main_schedule_policy.py [--check].
The expression reader supports only the subset this workflow uses for a successful canonical schedule.
An unknown expression or matrix refuses generation rather than guessing a smaller workload.
"""

# Project-bound: runs in the project environment (`uv run python`), not as an inline-metadata script, because it
# imports PyYAML (no upstream wheel for this Python; the project has the reviewed build) and the release candidate's
# constants from scripts/release_candidate.py.

from __future__ import annotations

import ast
import hashlib
import itertools
import json
import re
import sys
from pathlib import Path
from string import Formatter
from typing import Any

import yaml

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts.release_candidate import CONSUMERS, REPOSITORY, WORKFLOW

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = "scripts/main_schedule_policy.json"
# Keys only some matrix rows carry: GitHub reads an absent one as empty (the two macOS integration cells).
OPTIONAL_MATRIX = {"matrix.shard": "", "matrix.sessions": ""}
REFERENCE = re.compile(r"\b(?:github|needs|matrix|inputs|runner|env|steps)\.[A-Za-z0-9_.-]+")
EXPRESSION = re.compile(r"\$\{\{\s*(.*?)\s*\}\}")
FAMILY_IDS = {"local-plugin-check", "quarantine-plan", "quarantine"}


class SchedulePolicyError(ValueError):
    """The workflow cannot be represented by this reviewed schedule contract."""


def require(condition: object, message: str) -> None:
    """Refuse missing, ambiguous or unsupported source facts.

    Raises:
        SchedulePolicyError: The condition does not hold.
    """
    if not condition:
        raise SchedulePolicyError(message)


def _boolean(node: ast.BoolOp, functions: dict[str, Any]) -> Any:  # noqa: ANN401 - JSON expression values
    result = _evaluate(node.values[0], functions)
    for child in node.values[1:]:
        require(not isinstance(result, (list, dict)), "collection used as a schedule predicate")
        if (isinstance(node.op, ast.And) and not result) or (isinstance(node.op, ast.Or) and result):
            return result
        result = _evaluate(child, functions)
    return result


def _comparison(node: ast.Compare, functions: dict[str, Any]) -> bool:
    require(len(node.ops) == 1, "chained schedule comparison")
    left, right = _evaluate(node.left, functions), _evaluate(node.comparators[0], functions)
    if isinstance(left, str) and isinstance(right, str):
        left, right = left.casefold(), right.casefold()
    require(isinstance(node.ops[0], (ast.Eq, ast.NotEq)), "unsupported schedule comparison")
    return bool(left == right) if isinstance(node.ops[0], ast.Eq) else bool(left != right)


def _evaluate(node: ast.AST, functions: dict[str, Any]) -> Any:  # noqa: ANN401 - JSON expression values
    if isinstance(node, ast.Constant) and isinstance(node.value, (str, int, bool)):
        return node.value
    if isinstance(node, ast.Name) and node.id in {"true", "false", "null"}:
        return {"true": True, "false": False, "null": None}[node.id]
    if isinstance(node, ast.BoolOp):
        return _boolean(node, functions)
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not):
        return not _evaluate(node.operand, functions)
    if isinstance(node, ast.Compare):
        return _comparison(node, functions)
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and not node.keywords:
        require(node.func.id in functions, f"unknown schedule function: {node.func.id}")
        return functions[node.func.id](*(_evaluate(arg, functions) for arg in node.args))
    message = "unsupported schedule expression node"
    raise SchedulePolicyError(message)


def _same(left: Any, right: Any) -> bool:  # noqa: ANN401 - JSON workflow values
    """GitHub's equality: strings compare without case."""
    if isinstance(left, str) and isinstance(right, str):
        return left.casefold() == right.casefold()
    return bool(left == right)


def _contains(search: Any, item: Any) -> bool:  # noqa: ANN401 - JSON workflow values
    """GitHub's `contains`: a case-insensitive substring of a string, or an element of an array.

    Raises:
        SchedulePolicyError: If it searches anything else.
    """
    if isinstance(search, list):
        return any(
            element.casefold() == item.casefold()
            if isinstance(element, str) and isinstance(item, str)
            else element == item
            for element in search
        )
    require(isinstance(search, str) and isinstance(item, str), "unsupported schedule contains operands")
    return item.casefold() in search.casefold()


def _validate(tree: ast.AST, functions: dict[str, Any], context: dict[str, Any]) -> None:
    allowed = (
        ast.Expression,
        ast.Constant,
        ast.Name,
        ast.Load,
        ast.BoolOp,
        ast.And,
        ast.Or,
        ast.UnaryOp,
        ast.Not,
        ast.Compare,
        ast.Eq,
        ast.NotEq,
        ast.Call,
    )
    for node in ast.walk(tree):
        require(isinstance(node, allowed), "unsupported schedule expression syntax")
        if isinstance(node, ast.Name):
            require(node.id in functions or node.id in {"true", "false", "null"}, "unknown schedule name")
        if isinstance(node, ast.Call):
            require(
                isinstance(node.func, ast.Name) and node.func.id in functions and not node.keywords,
                "unsupported schedule call",
            )
            if isinstance(node.func, ast.Name) and node.func.id == "ref":
                require(
                    len(node.args) == 1 and isinstance(node.args[0], ast.Constant) and node.args[0].value in context,
                    "unknown schedule reference",
                )


def _format(pattern: str, *args: object) -> str:
    """Expand numbered placeholders and escaped braces without attribute or index lookup.

    Raises:
        SchedulePolicyError: A placeholder is not an available numbered argument or escaped brace.
    """
    try:
        fields = list(Formatter().parse(pattern))
    except ValueError as error:
        message = "invalid schedule format pattern"
        raise SchedulePolicyError(message) from error
    result = []
    for literal, field, spec, conversion in fields:
        result.append(literal)
        if field is not None:
            require(
                re.fullmatch(r"[0-9]+", field) and not spec and conversion is None,
                "schedule format supports only numbered placeholders",
            )
            index = int(field)
            require(index < len(args), "schedule format argument is missing")
            result.append(str(args[index]))
    return "".join(result)


def expression(source: str, context: dict[str, Any]) -> Any:  # noqa: ANN401 - JSON workflow values
    """Evaluate the pure selection subset, never Python attributes or arbitrary calls.

    Raises:
        SchedulePolicyError: The source refers to unknown values or unsupported expression syntax.
    """
    source = source.strip()
    if source.startswith("${{"):
        require(source.endswith("}}"), "unterminated workflow expression")
        source = source[3:-2].strip()
    tokens = re.compile(r"'(?:[^']|'')*'|&&|\|\||!(?!=)|" + REFERENCE.pattern)

    def replace(match: re.Match[str]) -> str:
        token = match[0]
        if token.startswith("'"):
            return token
        return {"&&": " and ", "||": " or ", "!": " not "}.get(token, f"ref({token!r})")

    source = tokens.sub(replace, source).strip()

    def reference(name: str) -> Any:  # noqa: ANN401 - JSON workflow values
        require(name in context, f"unknown schedule reference: {name}")
        return context[name]

    def coverage_file(path: str) -> str:
        require(path == "coverage-total.txt", "unknown schedule file predicate")
        return "measured-total"  # the successful producing/measurement steps are required in the contract

    functions = {
        "ref": reference,
        "fromJSON": json.loads,
        "format": _format,
        "startsWith": lambda value, prefix: value.casefold().startswith(prefix.casefold()),
        "contains": _contains,
        "always": lambda: True,
        "cancelled": lambda: False,
        "failure": lambda: False,
        "hashFiles": coverage_file,
    }
    try:
        tree = ast.parse(source, mode="eval")
        _validate(tree, functions, context)
        return _evaluate(tree.body, functions)
    except (SyntaxError, TypeError, KeyError, AttributeError) as error:
        message = f"invalid schedule expression: {source}"
        raise SchedulePolicyError(message) from error


def value(raw: Any, context: dict[str, Any]) -> Any:  # noqa: ANN401 - JSON workflow values
    """Resolve a complete expression, retaining JSON lists and mappings."""
    return expression(raw, context) if isinstance(raw, str) and raw.startswith("${{") else raw


def name(raw: str, context: dict[str, Any]) -> str:
    """Render a job or step display name from the closed schedule context."""
    return EXPRESSION.sub(lambda match: str(expression(match[1], context)), raw)


def schedule_context(jobs: dict[str, Any]) -> dict[str, Any]:
    """The successful full canonical schedule, with inactive optional matrix placeholders."""
    context: dict[str, Any] = {
        "github.event_name": "schedule",
        "github.repository": REPOSITORY,
        "github.ref": "refs/heads/main",
        "github.head_ref": "",
        "github.base_ref": "",
        "github.event.pull_request.head.repo.fork": False,
        "github.event.pull_request.head.repo.full_name": REPOSITORY,
        "github.event.pull_request.user.login": "",
        "inputs.lane": "",
        "needs.admission.outputs.full": "true",
        "needs.admission.outputs.base": "",
        "needs.admission.outputs.run": "",
        "steps.release.outputs.full_release": "",  # the release step is skipped on a schedule
        "steps.release.outputs.full_matrix": "",
        "steps.release.outputs.focused_release": "",
        # A warm browser package cache: its save is optional work, never a required schedule workload.
        "steps.apt-restore.outputs.cache-hit": "true",
        # The browser lanes' job container (bead 08jv0) changes where they run, never what: the runner install here.
        "needs.browser-image.outputs.image": "",
        "needs.local-plugin-plan.outputs.selected": "False",
        "needs.quarantine-plan.outputs.selected": "false",
        "needs.consumer-plan.outputs.selected": "True",
        "needs.consumer-plan.outputs.matrix": json.dumps({"include": [{"name": f"heinzel-{n}"} for n in CONSUMERS]}),
    }
    for key in jobs:
        context[f"needs.{key}.result"] = "success"
    context["needs.macos-smoke.result"] = "skipped"
    context["needs.macos-apps.outputs.notifier"] = "success"
    for key, result in {
        "lane": "all",
        "lane_exclude": "[]",
        "full_ci": "true",
        "full_release": "",
        "full_matrix": "",
        "release_only": "",  # a schedule is no release candidate, focused or full
        "focused_mode": "",
        "affected": "",  # a schedule is never focused
        "affected_tests": "",
        "split_coverage": "",
        "affected_lanes": "",
        "mac_affected": "",  # nor is its Mac suite
        "mac_tests": "",
        "scheduled_maintenance": "true",
        "core": "true",
        "site_only": "false",
        "homepage_only": "false",
        "surface_only": "false",
        "apple_only": "false",
        "upgrade": "true",
        "focused_matrix": '{"include":[]}',
        "macos_full": "true",
        "apple_build": "true",
        "notifier": "true",
        "contracts": "true",
        "plugins_browser": "true",
        "plugins": "false",
        "electron": "true",
    }.items():
        context[f"needs.changes.outputs.{key}"] = result
    return context


def matrices(job: dict[str, Any], context: dict[str, Any]) -> list[dict[str, str]]:
    """Expand the successful schedule's literal matrix without silently accepting collisions."""
    matrix = value(job.get("strategy", {}).get("matrix", {}), context)
    require(isinstance(matrix, dict), "schedule matrix is not an object")
    dimensions = {k: value(v, context) for k, v in matrix.items() if k not in {"include", "exclude"}}
    require(all(isinstance(v, list) and v for v in dimensions.values()), "invalid schedule matrix dimensions")
    rows = [dict(zip(dimensions, values, strict=True)) for values in itertools.product(*dimensions.values())]
    include = value(matrix.get("include", []), context)
    require(isinstance(include, list), "schedule include is not a list")
    if not dimensions and include:
        rows = []
    for extra in include:
        require(isinstance(extra, dict), "schedule include is not an object")
        require(not any(all(row.get(k) == v for k, v in extra.items()) for row in rows), "ambiguous matrix include")
        rows.append(extra)
    exclude = value(matrix.get("exclude", []), context)
    require(isinstance(exclude, list), "schedule exclude is not a list")
    return [row for row in rows if not any(all(row.get(k) == v for k, v in removed.items()) for removed in exclude)]


def required_steps(job: dict[str, Any], context: dict[str, Any]) -> list[str]:
    """Require every applicable shell workload and named action; omit only source-conditioned inactive steps."""
    result = []
    for step in job.get("steps", []):
        active = bool(expression(str(step.get("if", "true")), context))
        if "id" in step:  # in a successful run a step that ran succeeded, and a later step may ask for that
            context = context | {f"steps.{step['id']}.outcome": "success" if active else "skipped"}
        if not active:
            continue
        if "name" in step:
            display = name(step["name"], context)
        elif "run" in step:
            display = "Run " + name(step["run"].splitlines()[0], context)
        else:
            continue  # unnamed checkout/cache/setup actions are bound by the exact workflow and source commit
        require(display and display not in result, f"duplicate or empty required step: {display}")
        result.append(display)
    require(result, f"job has no required workload: {job['name']}")
    return result


def _env(raw: Any, context: dict[str, Any]) -> str:  # noqa: ANN401 - JSON workflow values
    """An `env` value as a step's condition reads it: GitHub writes booleans in lower case."""
    result = value(raw, context)
    return str(result).lower() if isinstance(result, bool) else str(result)


def policy(root: Path = ROOT) -> dict[str, Any]:
    """Derive separate schema 1; candidate policy and release evidence remain untouched."""
    source = (root / WORKFLOW).read_bytes()
    workflow = yaml.safe_load(source)
    require(isinstance(workflow.get(True, workflow.get("on")), dict), "missing workflow events")
    require("schedule" in workflow.get(True, workflow.get("on")), "workflow has no schedule")
    jobs = workflow["jobs"]
    context = schedule_context(jobs)
    required, skipped, bindings = {}, [], {}
    for ident, job in jobs.items():
        if ident in FAMILY_IDS:
            continue
        active = bool(expression(str(job.get("if", "true")), context))
        for matrix in matrices(job, context) if active else [{}]:
            local = context | OPTIONAL_MATRIX | {f"matrix.{k}": v for k, v in matrix.items()}
            local["runner.os"] = "macOS" if str(matrix.get("os", "")).startswith("macos") else "Linux"
            display = name(job["name"], local) if active else job["name"]
            require(display not in bindings, f"duplicate schedule job: {display}")
            bindings[display] = ident
            if active:
                local |= {f"env.{key}": _env(raw, local) for key, raw in job.get("env", {}).items()}
                required[display] = required_steps(job, local)
            else:
                skipped.append(display)
    source_job = jobs["local-plugin-check"]
    source_context = context | {
        "matrix.name": "source-plugin",
        "matrix.path": "plugins/source-plugin",
        "runner.os": "Linux",
    }
    quarantine = jobs["quarantine"]
    quarantine_runs = []
    for matrix in matrices(quarantine, context):
        local = context | {f"matrix.{k}": v for k, v in matrix.items()}
        local["runner.os"] = "macOS" if matrix["os"].startswith("macos") else "Linux"
        quarantine_runs.append(name(quarantine["name"], local))
    return {
        "schema": 1,
        "repository": REPOSITORY,
        "workflow": WORKFLOW,
        "workflow_sha256": hashlib.sha256(source).hexdigest(),
        "event": "schedule",
        "branch": "main",
        "attempt": 1,
        "required_jobs": required,
        "skipped_jobs": sorted(skipped),
        "job_ids": bindings,
        "families": {
            "source_plugins": {
                "job_id": "local-plugin-check",
                "plan_job": "Optional source plugins",
                "selected_output": "selected",
                "active_value": "True",
                "placeholder": source_job["name"],
                "placeholder_conclusion": "skipped",
                "name_pattern": r"Source plugin \([^()]+\)",
                "kind": "source_plugin",
                "required_steps": required_steps(source_job, source_context),
            },
            "quarantine": {
                "kind": "quarantine",
                "plan_job_id": "quarantine-plan",
                "job_id": "quarantine",
                "plan": jobs["quarantine-plan"]["name"],
                "placeholder": quarantine["name"],
                "placeholder_conclusion": "skipped",
                "runs": quarantine_runs,
                "allowed_conclusions": ["success", "failure", "skipped", "cancelled"],
                "non_blocking": True,
            },
        },
    }


def render(root: Path = ROOT) -> str:
    """Canonical bytes consumed from an immutable reviewed Core commit."""
    return json.dumps(policy(root), sort_keys=True, indent=2) + "\n"


def main(args: list[str]) -> int:
    """Write or check this manifest only; never read provider or operational state."""
    if args not in ([], ["--check"]):
        print(__doc__, file=sys.stderr)
        return 2
    target, text = ROOT / MANIFEST, render(ROOT)
    if args:
        if not target.is_file() or target.read_text(encoding="utf-8") != text:
            print(f"{MANIFEST} is stale: run uv run --no-sync python scripts/main_schedule_policy.py", file=sys.stderr)
            return 1
    else:
        target.write_text(text, encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
