# /// script
# requires-python = ">=3.15"
# dependencies = []
# ///
"""Run the browser tests of the standard app's plugins against one core wheel.

    make test-plugins-browser PLUGINS=<heinzel-plugins checkout> CORE=<wheel>

The plugins repository runs them when it composes the app, after the core is published. A change to the web app that
breaks one was found only then, twice in a day. CI runs them here on the pull request's own wheel.

Which plugins: the checkout's own standard profile, those with a tests/browser. Each runs the checkout's
`make acceptance`, as the composition does; the first failure does not stop the others.
"""

import os
import subprocess
import sys
import tomllib
from pathlib import Path

LIMIT = 240
"""Seconds for one plugin: building it, its environment and its tests take under a minute."""
OURS = {"MAKEFLAGS", "MFLAGS", "MAKEOVERRIDES", "MAKELEVEL", "VIRTUAL_ENV"}
"""What the make and the environment that run this script would hand on to the plugins' own."""
WHAT_TO_DO = (
    "If this change is right and the plugin's own test is outdated, ship that test in heinzel-plugins first, then move "
    "the heinzel-plugins pin in .github/workflows/ci.yml to its commit."
)


def standard(checkout: Path) -> list[str]:
    """The plugins of the standard app that have browser tests, by the checkout's own metadata."""
    found: list[str] = []
    for path in sorted((checkout / "plugins").glob("*/pyproject.toml")):
        data = tomllib.loads(path.read_text(encoding="utf-8"))
        profiles = data.get("tool", {}).get("heinzel", {}).get("plugin", {}).get("profiles", [])
        if "standard" in profiles and (path.parent / "tests/browser").is_dir():
            found.append(data["project"]["name"])
    return found


def main(arguments: list[str]) -> int:
    """Exit 0 when every one passes; else name each that failed and what to do about it."""
    if len(arguments) != 2:  # noqa: PLR2004 - the two operands of the usage line
        print(__doc__, file=sys.stderr)
        return 2
    checkout, core = Path(arguments[0]).resolve(), Path(arguments[1]).resolve()
    plugins = standard(checkout)
    if not plugins:
        print("::error::No plugin of the standard app has browser tests in this checkout: check the pin.")
        return 1
    environment = {key: value for key, value in os.environ.items() if key not in OURS}
    failed: list[str] = []
    for name in plugins:
        print(f"::group::{name}", flush=True)
        command = ["make", "--no-print-directory", "acceptance", f"NAME={name}", f"CORE={core}"]
        try:
            passed = not subprocess.run(  # noqa: S603 - make, with names it listed
                command, cwd=checkout, env=environment, check=False, timeout=LIMIT
            ).returncode
        except subprocess.TimeoutExpired:
            print(f"{name} did not finish within {LIMIT} seconds.")
            passed = False
        if not passed:
            failed.append(name)
        print("::endgroup::", flush=True)
    for name in failed:
        print(f"::error::The browser tests of {name} fail on this change. {WHAT_TO_DO}")
    if not failed:
        print(f"The browser tests of {', '.join(plugins)} pass on this core.")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
