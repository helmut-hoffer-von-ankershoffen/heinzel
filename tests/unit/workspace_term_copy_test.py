"""User-facing copy names the hz side Workspace, never backend (owner, 2026-11-28).

Scans the string literals of the Swift apps, the Electron app and the web app. Code identifiers such as
`backendVersion` do not match the whole word; the client header's `backend=` field is wire protocol, not copy.
"""

import re
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit
ROOT = Path(__file__).resolve().parents[2]
SOURCES = (
    "apple/App/*.swift",
    "apple/Shared/*.swift",
    "apple/Widgets/*.swift",
    "desktop/src/*.js",
    "desktop/src/*.cjs",
    "desktop/src/*.html",
    "web/src/**/*.ts",
    "web/src/**/*.tsx",
)
SKIP = ("web/src/api/schema.d.ts",)
LITERAL = re.compile(r'"[^"\n]*"|\'[^\'\n]*\'|`[^`\n]*`')
WORD = re.compile(r"\bbackend\b", re.IGNORECASE)
PROTOCOL = re.compile(r"[;\"'`]backend=")


def _offending() -> list[str]:
    found = []
    for pattern in SOURCES:
        for path in sorted(ROOT.glob(pattern)):
            name = path.relative_to(ROOT).as_posix()
            if name in SKIP or ".test." in name or "/test/" in name:
                continue
            for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
                if line.lstrip().startswith(("//", "*", "/*", "#")):
                    continue
                found.extend(
                    f"{name}:{number}: {literal[:80]}"
                    for literal in LITERAL.findall(line)
                    if WORD.search(PROTOCOL.sub("", literal))
                )
    return found


def test_user_facing_strings_say_workspace_not_backend():
    assert _offending() == []


def test_the_scan_finds_a_backend_string_and_skips_identifiers_and_the_header_field():
    assert WORD.search(PROTOCOL.sub("", '"Running · Local backend"'))
    assert not WORD.search(PROTOCOL.sub("", '"flavor=native;app=1;backend=2"'))
    assert not WORD.search('"backendObservedAt"')
