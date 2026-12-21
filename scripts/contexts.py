# /// script
# requires-python = ">=3.15"
# dependencies = []
# ///
"""Read `contexts.toml`: who owns a file, and the import contracts that follow from the map.

contexts.py check      every file has exactly one owner and pyproject.toml holds the generated contracts
contexts.py write      regenerate the contracts block in pyproject.toml
contexts.py owner FILE the context that owns FILE
contexts.py select     changed paths on stdin: python=true|false (level L0)
contexts.py upgrade    changed paths on stdin: upgrade=true|false (the in-place upgrade lane and the macOS cells)
contexts.py macos      changed paths on stdin: macos=true|false (the macOS-specific tests job)
contexts.py apple      changed paths on stdin: apple=true|false (the macOS Apple build job)
contexts.py ci --checks KEY ...  read one diff and map for the requested CI decisions (unrequested jobs stay on)
"""

from __future__ import annotations

import argparse
import re
import subprocess
import sys
import tomllib
from functools import cache
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Callable

ROOT = Path(__file__).resolve().parents[1]
SCOPE = ("src/", "web/", "desktop/", "apple/")
BEGIN = "# BEGIN generated from contexts.toml (scripts/contexts.py write); do not edit by hand"
END = "# END generated from contexts.toml"


def load(root: Path = ROOT) -> dict[str, Any]:
    """The parsed `contexts.toml`."""
    return tomllib.loads((root / "contexts.toml").read_text(encoding="utf-8"))


def tracked(root: Path = ROOT) -> list[str]:
    """Files git tracks inside the mapped trees."""
    out = subprocess.run(["git", "ls-files", *SCOPE], cwd=root, check=True, capture_output=True, text=True, timeout=60)  # noqa: S603, S607
    return [line for line in out.stdout.splitlines() if line]


@cache
def _glob(pattern: str) -> re.Pattern[str]:
    """A repository glob as a regex: `**` crosses directories, `*` and `?` stay inside one."""
    out, index = "", 0
    while index < len(pattern):
        if pattern.startswith("**/", index):
            out, index = out + "(?:.*/)?", index + 3
        elif pattern.startswith("**", index):
            out, index = out + ".*", index + 2
        elif pattern[index] == "*":
            out, index = out + "[^/]*", index + 1
        elif pattern[index] == "?":
            out, index = out + "[^/]", index + 1
        else:
            out, index = out + re.escape(pattern[index]), index + 1
    return re.compile(out)


def matches(path: str, patterns: list[str]) -> bool:
    """Whether `path` matches any of the repository globs."""
    return any(_glob(pattern).fullmatch(path) for pattern in patterns)


_matches = matches


def owners(config: dict[str, Any], files: list[str]) -> dict[str, list[str]]:
    """File to the names of the contexts that own it (a healthy map has exactly one)."""
    found: dict[str, list[str]] = {}
    for name, context in config["context"].items():
        for path in files:
            if _matches(path, context["src"]) and not _matches(path, context.get("exclude", [])):
                found.setdefault(path, []).append(name)
    return {path: found.get(path, []) for path in files}


def python_needed(config: dict[str, Any], changed: list[str]) -> tuple[bool, str]:
    """Whether a change needs the Python jobs, and why not when it does not (the selector's level L0).

    Only a change that stays inside the contexts listed in `[select] skip_python` or inside `[select] docs` skips them;
    a path no context owns, a context that is not listed and every shared path keep them.
    """
    select = config["select"]
    skip = set(select["skip_python"])
    prose = [path for path in changed if matches(path, select["docs"]) and not matches(path, select["keep"])]
    owned = owners(config, [path for path in changed if path not in prose])
    outside = [path for path, names in owned.items() if len(names) != 1 or names[0] not in skip]
    if outside:
        return True, f"{outside[0]}: needs the Python jobs"
    return False, "only " + ", ".join(sorted({n for names in owned.values() for n in names} | {"docs"}))


def upgrade_needed(config: dict[str, Any], changed: list[str]) -> tuple[bool, str]:
    """Whether a change runs the in-place upgrade lane and the macOS cells on its pull request, and why.

    A path owned by, or a test of, a context in `[select] upgrade`, and every path of `[select] upgrade_paths` select
    them; an empty change selects them too (fail closed).
    """
    select = config["select"]
    if not changed:
        return True, "no changed paths: the upgrade lane runs"
    names = select["upgrade"]
    contexts = [config["context"][name] for name in names]
    for path in changed:
        if matches(path, select["upgrade_paths"]):
            return True, f"{path}: an upgrade path"
        owned = owners(config, [path])[path]
        if any(name in names for name in owned) or any(matches(path, c.get("tests", [])) for c in contexts):
            return True, f"{path}: in an upgrade context ({', '.join(names)})"
    return False, f"no path in {', '.join(names)} or the upgrade paths"


# What makes Python code able to behave differently on macOS. Wide on purpose: a false hit only costs one Mac job.
PLATFORM = re.compile(
    r"sys\.platform|platform\.(?:system|machine|release|mac_ver)|os\.uname|darwin|macos|launchctl|launchd|osascript"
    r"|subprocess|signal\.|fcntl|psutil|socket"
    r"|os\.(?:kill|killpg|exec\w*|spawn\w*|fork|setsid|getpgid|chmod|chown|symlink|replace|rename)\b"
    r"|expanduser|gettempdir|Path\.home|tempfile|TMPDIR"
    r"|os\.(?:open|fsync|fchmod|lstat|scandir|link|unlink|getuid|geteuid|waitpid|pipe|mkfifo|umask|environ)\b"
    r"|\.resolve\((?:\)|strict)|realpath|is_symlink|unicodedata|tarfile|zipfile|shutil|\bselect(?:ors)?\b|multiprocessing"
    r"|\bpty\b|termios",
    re.IGNORECASE,
)
# A test takes another path on a Mac when a statement or a skip mark branches on the platform; naming macOS does not.
PLATFORM_TEST = re.compile(
    r"^[ \t]*(?:if|elif|@pytest\.mark\.(?:skipif|xfail))\b.*(?:sys\.platform|platform\.(?:system|machine|mac_ver))",
    re.MULTILINE,
)


def platform_neutral(config: dict[str, Any], path: str, root: Path = ROOT) -> bool:
    """Whether a changed path clearly behaves the same on macOS. Fail safe: unknown, new and removed paths are not.

    Neutral are the paths of `[select] neutral` and a Python file under src/heinzel/ or tests/ that exactly one context
    owns, still exists and names nothing platform-bound.
    """
    if matches(path, config["select"]["neutral"]):
        return True
    file = root / path
    if not path.startswith(("src/heinzel/", "tests/")) or not path.endswith(".py") or not file.is_file():
        return False
    test = path.startswith("tests/")
    if not test and len(owners(config, [path])[path]) != 1:
        return False
    return not (PLATFORM_TEST if test else PLATFORM).search(file.read_text(encoding="utf-8", errors="replace"))


def macos_needed(config: dict[str, Any], changed: list[str], root: Path = ROOT) -> tuple[bool, str]:
    """Whether a pull request runs the macOS-specific tests job, and why.

    A path owned by, or a test of, a context in `[select] macos`, every path of `[select] macos_paths` and
    `[select] mac_python_paths` (what the Mac cells call Mac-relevant always starts a Mac job), a changed
    file under tests/ that still exists and applies the marker `[select] macos_marker`, and every path that is not
    clearly platform neutral (`platform_neutral`) select them; an empty change selects them too (fail closed).
    """
    select = config["select"]
    if not changed:
        return True, "no changed paths: the macOS jobs run"
    names = select["macos"]
    contexts = [config["context"][name] for name in names]
    marker = select["macos_marker"]
    for path in changed:
        if matches(path, select["macos_paths"] + select.get("mac_python_paths", [])):
            return True, f"{path}: a macOS path"
        owned = owners(config, [path])[path]
        if any(name in names for name in owned) or any(matches(path, c.get("tests", [])) for c in contexts):
            return True, f"{path}: in a macOS context ({', '.join(names)})"
        file = root / path
        tests = path.startswith("tests/") and file.is_file()
        text = file.read_text(encoding="utf-8", errors="replace") if tests else ""
        if f"mark.{marker}" in text:
            return True, f"{path}: names the marker {marker}"
        if not platform_neutral(config, path, root):
            return True, f"{path}: not clearly platform neutral"
    return False, "only platform-neutral paths"


def apple_needed(config: dict[str, Any], changed: list[str]) -> tuple[bool, str]:
    """Whether a pull request runs the macOS Apple build job (the Swift Mac and iOS compiles), and why.

    A path of `[select] apple_paths` (the native apps, the Electron app, the notifier app and their CI files) selects
    it, and so does a path that is neither one of them nor of `[select] not_apple` or `neutral`: an unknown path is not
    known to stay out of the build. An empty change selects it too (fail closed).
    """
    if not changed:
        return True, "no changed paths: the Apple build runs"
    for path in changed:
        if matches(path, config["select"]["apple_paths"]):
            return True, f"{path}: an Apple build path"
        if not matches(path, config["select"]["not_apple"] + config["select"]["neutral"]):
            return True, f"{path}: not known to stay out of the Apple build"
    return False, "no path of the native apps or their CI files"


def _ignores(entries: list[str]) -> str:
    if not entries:
        return ""
    body = ",\n".join(f'    "{entry}"' for entry in entries)
    return f"ignore_imports = [\n{body},\n]\n"


def contracts_block(config: dict[str, Any]) -> str:
    """The `[[tool.importlinter.contracts]]` tables that follow from the contexts."""
    contexts = config["context"]
    inner = [c["package"] for c in contexts.values() if c.get("package") and not c.get("head")]
    heads = [c["package"] for c in contexts.values() if c.get("head")]
    allow = config.get("allow", {})
    blocks = [
        "[[tool.importlinter.contracts]]\n"
        'name = "Contexts import the spec and the ports, not each other (contexts.toml)"\n'
        'type = "independence"\n'
        f"modules = {inner!r}\n".replace("'", '"')
        + _ignores(allow.get("contexts", [])),
        (
            "[[tool.importlinter.contracts]]\n"
            'name = "The ports import no head and no module: they are spec (contexts.toml)"\n'
            'type = "forbidden"\n'
            'source_modules = ["heinzel.ports"]\n'
            'forbidden_modules = ["heinzel.heads", "heinzel.modules"]\n'
        ),
        "[[tool.importlinter.contracts]]\n"
        'name = "Heads import the spec and the head kit, not each other (contexts.toml)"\n'
        'type = "independence"\n'
        f"modules = {heads!r}\n".replace("'", '"')
        + _ignores(allow.get("heads", [])),
    ]
    if "src/heinzel/spec/**" in contexts["spec"]["src"]:
        layers = ["heinzel.kernel", "heinzel.spec", "heinzel.ports"]
        if "services" in contexts:
            layers.insert(1, "heinzel.services")
        blocks.append(
            "[[tool.importlinter.contracts]]\n"
            'name = "Kernel composition depends on declarative spec (contexts.toml)"\n'
            'type = "layers"\n' + f"layers = {layers!r}\n".replace("'", '"')
        )
    return "\n".join([BEGIN, "", *["\n".join(b.rstrip("\n").split("\n")) + "\n" for b in blocks], END, ""])


def current_block(text: str) -> str | None:
    """The generated block as it stands in pyproject.toml, or None."""
    if BEGIN not in text or END not in text:
        return None
    start = text.index(BEGIN)
    return text[start : text.index(END) + len(END) + 1]


def problems(root: Path = ROOT) -> list[str]:
    """What is wrong with the map and the generated contracts."""
    config = load(root)
    found = [
        f"{path}: {', '.join(names) or 'no context'}"
        for path, names in owners(config, tracked(root)).items()
        if len(names) != 1
    ]
    pyproject = (root / "pyproject.toml").read_text(encoding="utf-8")
    if current_block(pyproject) != contracts_block(config):
        found.append(
            "pyproject.toml: the generated import contracts are stale; run `uv run python scripts/contexts.py write`"
        )
    return found


def write(root: Path = ROOT) -> None:
    """Regenerate the contracts block in pyproject.toml."""
    path = root / "pyproject.toml"
    text = path.read_text(encoding="utf-8")
    block = contracts_block(load(root))
    old = current_block(text)
    path.write_text(text.replace(old, block) if old else text.rstrip("\n") + "\n\n" + block, encoding="utf-8")


CI_CHECKS: dict[str, Callable[[dict[str, Any], list[str]], tuple[bool, str]]] = {
    "python": python_needed,
    "upgrade": upgrade_needed,
    "macos": macos_needed,
    "apple": apple_needed,
}


def ci_answers(config: dict[str, Any], changed: list[str], checks: list[str]) -> str:
    """Keep unrequested or unreadable policies on; an independent policy can still return its own decision."""
    answers = []
    for key, decide in CI_CHECKS.items():
        needed = True
        if key in checks:
            try:
                needed, _ = decide(config, changed)
            except Exception as error:  # noqa: BLE001 - each CI policy previously had its own process and failure result
                sys.stderr.write(f"{key}: {error}\n")
        answers.append(f"{key}={str(needed).lower()}")
    return " ".join(answers)


def main() -> int:
    """Entry point."""
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("action", choices=["check", "write", "owner", "select", "upgrade", "macos", "apple", "ci"])
    parser.add_argument("file", nargs="?")
    parser.add_argument("--checks", nargs="+", choices=CI_CHECKS)
    args = parser.parse_args()
    if args.action == "write":
        write()
    elif args.action == "ci":
        sys.stdout.write(
            ci_answers(load(), [line.strip() for line in sys.stdin if line.strip()], args.checks or []) + "\n"
        )
    elif args.action == "select" or args.action in CI_CHECKS:
        key = "python" if args.action == "select" else args.action
        needed, why = CI_CHECKS[key](load(), [line.strip() for line in sys.stdin if line.strip()])
        sys.stdout.write(f"{key}={str(needed).lower()}\n")
        sys.stderr.write(f"{why}\n")
    elif args.action == "owner":
        sys.stdout.write(" ".join(owners(load(), [args.file])[args.file]) + "\n")
    else:
        found = problems()
        sys.stderr.write("\n".join(found[:40]) + ("\n" if found else ""))
        return 1 if found else 0
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
