# /// script
# requires-python = ">=3.15"
# dependencies = []
# ///
"""Refuse a release cut while the shipped AI price table is past its review window (el89).

An installed version keeps pricing after the window and says "Prices as of DATE"; the window gates only what ships.
The table is read from source with `ast`, so this check never imports product code.
"""

import argparse
import ast
import sys
from datetime import UTC, datetime
from pathlib import Path

SOURCE = Path(__file__).resolve().parents[1] / "src" / "heinzel" / "modules" / "heinzel" / "_priced_model.py"
NAMES = ("CHECKED", "FRESH_UNTIL")


def _moment(node: ast.expr) -> datetime | None:
    if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "datetime"):
        return None
    parts = [arg.value for arg in node.args if isinstance(arg, ast.Constant) and type(arg.value) is int]
    if len(parts) != len(node.args) or not 3 <= len(parts) <= 7:  # noqa: PLR2004 - datetime's positional fields
        return None
    keywords = {keyword.arg: keyword.value for keyword in node.keywords}
    zone = keywords.pop("tzinfo", None)
    if keywords or not (isinstance(zone, ast.Name) and zone.id == "UTC"):
        return None
    year, month, day, hour, minute, second, micro = (*(int(part) for part in parts), 0, 0, 0, 0)[:7]
    return datetime(year, month, day, hour, minute, second, micro, tzinfo=UTC)


def window(source: Path) -> tuple[datetime, datetime]:
    """Return (CHECKED, FRESH_UNTIL) as written in the price table source.

    Raises:
        ValueError: If either is missing or not a literal UTC datetime.
    """
    found: dict[str, datetime] = {}
    for node in ast.parse(source.read_text(encoding="utf-8")).body:
        if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
            name = node.targets[0].id
            if name in NAMES and (value := _moment(node.value)) is not None:
                found[name] = value
    if set(found) != set(NAMES):
        msg = f"{source} must define CHECKED and FRESH_UNTIL as literal UTC datetimes"
        raise ValueError(msg)
    return found["CHECKED"], found["FRESH_UNTIL"]


def problem(checked: datetime, until: datetime, now: datetime) -> str | None:
    """Say why the table blocks a release at `now`, or None when it may ship."""
    if checked <= now < until:
        return None
    return (
        f"the AI price table (prices as of {checked:%Y-%m-%d}) is outside its review window "
        f"{checked:%Y-%m-%d %H:%M} to {until:%Y-%m-%d %H:%M} UTC. Recheck the rates and the snapshot's retirement "
        "date on the pages named in src/heinzel/modules/heinzel/_priced_model.py, then set REVISION, CHECKED and "
        "FRESH_UNTIL (72 hours later) and ship that commit before cutting the release."
    )


def main() -> int:
    """Exit 0 when the table may ship now, 1 with the refresh steps otherwise."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=SOURCE)
    parser.add_argument("--now", type=datetime.fromisoformat, default=None, help="ISO time with offset (tests)")
    args = parser.parse_args()
    now = args.now or datetime.now(UTC)
    if now.tzinfo is None:
        parser.error("--now needs a UTC offset")
    found = problem(*window(args.source), now.astimezone(UTC))
    if found:
        print(f"error: {found}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
