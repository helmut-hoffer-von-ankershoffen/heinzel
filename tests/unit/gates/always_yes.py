"""Does a test notice when a gate always says yes? (the proof behind `WHOLE` in names_test.py)

    uv run python tests/unit/gates/always_yes.py            # every entry without a result
    uv run python tests/unit/gates/always_yes.py verify_scope   # these again

Each gate is changed in a copy of the working tree, never here: its refusals are taken out, or its body is the `yes` of
its entry. The test named in the entry must then fail; how it fails goes into always_yes.toml. Kept once: run it again
for an entry when its gate or its test was rewritten.
"""

import ast
import json
import re
import shutil
import subprocess
import sys
import tempfile
import textwrap
import tomllib
from collections.abc import Mapping
from pathlib import Path
from xml.etree import ElementTree as ET

ROOT = Path(__file__).resolve().parents[3]
WORKERS = "3"
RESULTS = Path(__file__).with_name("always_yes.toml")
REFUSING = re.compile(r"_*(require|refuse|reject|verify|check)")
"""Calls that stand alone and only ever refuse."""


class _Yes(ast.NodeTransformer):
    """Takes every refusal out of a function."""

    def visit_Raise(self, node: ast.Raise) -> ast.stmt:
        return ast.copy_location(ast.Pass(), node)

    def visit_Expr(self, node: ast.Expr) -> ast.stmt:
        if isinstance(node.value, ast.Call):
            called = ast.unparse(node.value.func).rsplit(".", 1)[-1]
            if REFUSING.match(called):
                return ast.copy_location(ast.Pass(), node)
        return node


def changed(source: str, name: str, yes: str) -> str:
    """`source` with the function `name` (as Python qualifies it) always saying yes.

    Raises:
        LookupError: If there is no such function, or it refuses nothing by itself and `yes` is empty.
    """
    tree = ast.parse(source)
    node: ast.AST = tree
    for part in name.split("."):
        if part == "<locals>":
            continue
        found = [
            one
            for one in ast.walk(node)
            if isinstance(one, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)) and one.name == part
        ]
        if not found:
            raise LookupError(name)
        node = found[0]
    assert isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
    before = ast.unparse(node)
    first, last = node.body[0].lineno, node.end_lineno
    if yes:
        node.body = ast.parse(textwrap.dedent(yes)).body
    else:
        _Yes().generic_visit(node)
    if ast.unparse(node) == before:
        msg = f"{name} refuses nothing by itself: give its entry a `yes`"
        raise LookupError(msg)
    lines = source.splitlines()
    body = textwrap.indent("\n".join(ast.unparse(one) for one in node.body), " " * (node.col_offset + 4))
    return "\n".join([*lines[: first - 1], body, *lines[last:]]) + "\n"


def copied(to: Path) -> Path:
    """The working tree as it is now, with an environment of its own."""
    listing = ["git", "ls-files", "-co", "--exclude-standard", "-z"]
    names = subprocess.run(listing, cwd=ROOT, capture_output=True, text=True, check=True, timeout=60).stdout.split("\0")
    for name in filter(None, names):
        if (ROOT / name).is_file():
            (to / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(ROOT / name, to / name)
    subprocess.run(["git", "init", "-q"], cwd=to, check=True, timeout=60)
    subprocess.run(["uv", "sync", "--frozen", "--all-extras", "-q"], cwd=to, check=True, timeout=900)
    return to


def tested(tree: Path, tests: list[str]) -> list[tuple[str, str]]:
    """The tests that fail there, each with the first line of why.

    Raises:
        RuntimeError: If pytest did not run them, or one of them is not there.
    """
    report = tree / "always-yes.xml"
    report.unlink(missing_ok=True)
    command = ["uv", "run", "--frozen", "pytest", "-q", "-p", "no:cacheprovider", f"--junitxml={report}"]
    command += ["-n", WORKERS, *tests]
    done = subprocess.run(command, cwd=tree, capture_output=True, text=True, check=False, timeout=1800)
    if done.returncode not in {0, 1} or not report.is_file():
        raise RuntimeError(done.stdout[-600:] + done.stderr[-600:])
    failed: list[tuple[str, str]] = []
    for case in ET.parse(report).getroot().iter("testcase"):  # noqa: S314 - written by pytest a moment ago
        for problem in (*case.findall("failure"), *case.findall("error")):
            file = case.attrib["classname"].replace(".", "/") + ".py"
            why = (problem.attrib.get("message") or "").strip().splitlines()
            failed.append((f"{file}::{case.attrib['name']}".removeprefix("tests/"), why[0][:160] if why else ""))
    return failed


def say(line: str) -> None:
    """One line for the person who runs this."""
    print(line, flush=True)  # noqa: T201


def results() -> dict[str, dict[str, str]]:
    """What was found for each gate, by file and name: the test, and how it failed."""
    return tomllib.loads(RESULTS.read_text(encoding="utf-8")) if RESULTS.is_file() else {}


def keep(found: Mapping[str, Mapping[str, str]]) -> None:
    """Write the results, sorted; written by this script only."""
    lines = ["# How each test in WHOLE (names_test.py) fails once its gate always says yes. Written by always_yes.py."]
    for gate in sorted(found):
        lines += ["", f"[{json.dumps(gate)}]", *(f"{key} = {json.dumps(text)}" for key, text in found[gate].items())]
    RESULTS.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main(wanted: list[str]) -> int:
    """Try the gates without a result, or those whose name holds one of `wanted`."""
    sys.path.insert(0, str(ROOT))
    from tests.unit.gates.names_test import WHOLE, where

    entries = {":".join(where(one.function)): one for one in WHOLE}
    found = {gate: result for gate, result in results().items() if gate in entries}
    due = [
        gate
        for gate, one in entries.items()
        if (any(part in gate for part in wanted) if wanted else found.get(gate, {}).get("test") != one.test)
    ]
    survived = []
    with tempfile.TemporaryDirectory(prefix="hz-always-yes-") as folder:
        tree = copied(Path(folder)) if due else ROOT
        if due and (broken := tested(tree, sorted({f"tests/{entries[gate].test}" for gate in due}))):
            say(f"these fail without any change: {broken}")
            return 1
        for gate in due:
            one, (file, name) = entries[gate], gate.split(":", 1)
            path = tree / file
            before = path.read_text(encoding="utf-8")
            path.write_text(changed(before, name, one.yes), encoding="utf-8")
            failed = tested(tree, [f"tests/{one.test}"])
            path.write_text(before, encoding="utf-8")
            found.pop(gate, None)
            if failed:
                found[gate] = {"test": one.test, "fails": failed[0][1] or "no reason given"}
            else:
                survived.append(gate)
            say(f"{gate}: {one.test} {f'fails: {failed[0][1]}' if failed else 'DOES NOT NOTICE'}")
            keep(found)
    keep(found)
    return 1 if survived else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
