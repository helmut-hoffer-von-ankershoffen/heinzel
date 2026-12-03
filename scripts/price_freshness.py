# /// script
# requires-python = ">=3.15"
# dependencies = []
# ///
"""Refuse a release cut while the shipped AI price table is past its review window (el89).

An installed version keeps pricing after the window and says "Prices as of DATE"; the window gates only what ships.
The table is read from source with `ast`, so this check never imports product code. `--refresh` renews the window
after the provider's own pages confirm the shipped rates, limits and retirement date; anything else changes nothing.
"""

import argparse
import ast
import re
import sys
import urllib.request
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

SOURCE = Path(__file__).resolve().parents[1] / "src" / "heinzel" / "modules" / "heinzel" / "_priced_model.py"
NAMES = ("CHECKED", "FRESH_UNTIL")
DOCS = "https://developers.openai.com/api/docs"
MODEL_PAGE = f"{DOCS}/models/gpt-4.1-mini.md"
DEPRECATIONS_PAGE = f"{DOCS}/deprecations.md"
WINDOW = timedelta(hours=72)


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
        "FRESH_UNTIL (72 hours later) with `python3 scripts/price_freshness.py --refresh` and ship that commit before "
        "cutting the release."
    )


def fetch(url: str) -> str:
    """The text of one of the provider's documentation pages."""
    request = urllib.request.Request(url, headers={"User-Agent": "heinzel-price-check"})  # noqa: S310 - fixed HTTPS
    with urllib.request.urlopen(request, timeout=30) as response:  # noqa: S310 - fixed HTTPS URLs
        body: bytes = response.read(2 * 1024 * 1024)
    return body.decode("utf-8")


def _shipped(pattern: str, text: str) -> str:
    if (found := re.search(pattern, text)) is None:
        msg = f"the price table source no longer matches {pattern!r}"
        raise ValueError(msg)
    return found[1]


def differences(text: str, model_page: str, deprecations: str, today: date) -> list[str]:
    """What the provider's pages do not confirm about the shipped table; empty when they confirm all of it.

    Raises:
        ValueError: If the price table source has not the expected shape.
    """
    snapshot = _shipped(r'MODEL = "openai:([^"]+)"', text)
    rates = re.search(r'return Decimal\("([\d.]+)"\), Decimal\("([\d.]+)"\)', text)
    if rates is None:
        msg = "the price table source no longer returns two literal rates"
        raise ValueError(msg)
    retires = date.fromisoformat(_shipped(r"retires this snapshot on (\d{4}-\d{2}-\d{2})", text))
    found: list[str] = []
    for name, shipped in zip(("Input", "Output"), rates.groups(), strict=True):
        listed = re.findall(rf"^\| {name} \| \$([\d.]+) \| 1M tokens \|$", model_page, re.MULTILINE)
        if len(listed) != 1 or float(listed[0]) != float(shipped):
            found.append(f"{name.lower()} rate: shipped {shipped}, listed {listed or 'nothing'}")
    for name, label in (("CONTEXT", "context window"), ("MAX_OUTPUT", "max output tokens")):
        shipped = int(_shipped(rf"\n{name} = ([\d_]+)\n", text))
        if f"- {shipped:,} {label}" not in model_page:
            found.append(f"{label}: {shipped:,} is not listed")
    if f"Default snapshot: `{snapshot}`" not in model_page:
        found.append(f"snapshot {snapshot} is no longer the listed one")
    rows = [line for line in deprecations.splitlines() if f"`{snapshot}`" in line and line.startswith("| **")]
    dates = {datetime.strptime(row.split("**")[1], "%b %d, %Y").replace(tzinfo=UTC).date() for row in rows}
    if dates != {retires}:
        found.append(f"retirement date: shipped {retires}, listed {sorted(map(str, dates)) or 'nothing'}")
    if retires - today <= WINDOW:
        found.append(f"{snapshot} retires on {retires}: replace the model")
    return found


def refresh(source: Path, now: datetime, get: Callable[[str], str] = fetch) -> list[str]:
    """Renew REVISION, CHECKED and FRESH_UNTIL when the pages confirm the table; else return why not.

    Raises:
        ValueError: If the price table source has not the expected shape.
    """
    text = source.read_text(encoding="utf-8")
    if found := differences(text, get(MODEL_PAGE), get(DEPRECATIONS_PAGE), now.date()):
        return found

    def moment(at: datetime) -> str:
        return f"datetime({at.year}, {at.month}, {at.day}, {at.hour}, {at.minute}, tzinfo=UTC)"

    for name, value in (
        ("REVISION", f'"openai-gpt-4.1-mini-standard-{now:%Y-%m-%d}"'),
        ("CHECKED", moment(now)),
        ("FRESH_UNTIL", moment(now + WINDOW)),
    ):
        text, count = re.subn(rf"^{name} = .*$", f"{name} = {value}", text, flags=re.MULTILINE)
        if count != 1:
            msg = f"the price table source must assign {name} once"
            raise ValueError(msg)
    source.write_text(text, encoding="utf-8")
    return []


def main() -> int:
    """Exit 0 when the table may ship now, 1 with the refresh steps otherwise."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=SOURCE, help="table to check (tests); never written")
    parser.add_argument("--now", type=datetime.fromisoformat, default=None, help="ISO time with offset (tests)")
    parser.add_argument("--refresh", action="store_true", help="renew the window if the provider's pages confirm it")
    args = parser.parse_args()
    now = args.now or datetime.now(UTC)
    if now.tzinfo is None:
        parser.error("--now needs a UTC offset")
    if args.refresh:
        # Only the shipped table is ever written: --source is for the read-only check.
        if unconfirmed := refresh(SOURCE, now.astimezone(UTC).replace(second=0, microsecond=0)):
            print("error: not refreshed:\n  " + "\n  ".join(unconfirmed), file=sys.stderr)
            return 1
        print(f"refreshed {SOURCE}: commit it before the cut")
        return 0
    found = problem(*window(args.source), now.astimezone(UTC))
    if found:
        print(f"error: {found}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
