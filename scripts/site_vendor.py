# /// script
# requires-python = ">=3.15"
# dependencies = []
# ///
"""Copy the catalog's plugin screenshots from pinned revisions into docs/assets/external/ before MkDocs builds.

The catalog snapshot (docs/_data/catalog.json) names each screenshot by an immutable raw.githubusercontent.com URL:
repository, full revision and path. With every such file vendored here, the pages point at the local copy
(scripts/site_pages.py) and the privacy plugin has nothing to download, so a cold checkout builds without network.
The files are generated, not committed (.gitignore). A repository without a checkout fails with a clear message, or
is fetched with --fetch: one git request for the repository. A request for each screenshot made GitHub answer "too
many requests", and the site was not published.

Usage: uv run --script scripts/site_vendor.py [--source OWNER/REPO=PATH ...] [--fetch] [--catalog FILE] [--docs DIR]
"""

import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from collections.abc import Iterator
from pathlib import Path, PurePosixPath

ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "docs/_data/catalog.json"
DOCS = ROOT / "docs"
EXTERNAL = "assets/external"
RAW = re.compile(
    r"https://raw\.githubusercontent\.com/(?P<repository>[A-Za-z0-9-]+/[A-Za-z0-9._-]+)/(?P<revision>[0-9a-f]{40})/"
    r"(?P<path>[^\s\"'<>?#]+)"
)
RASTER = {".png", ".jpg", ".jpeg", ".webp"}
MAX_BYTES = 8 * 1024 * 1024
GITHUB = "https://github.com"
PAUSES = (5, 20, 60)  # seconds before each further try of a fetch: a busy GitHub recovers within a minute or two


class VendorError(ValueError):
    """A screenshot cannot be vendored from an exact pinned source."""


def urls(value: object) -> Iterator[str]:
    """Every raw.githubusercontent.com string anywhere in the catalog data.

    Yields:
        Each such URL, as often as it occurs.
    """
    if isinstance(value, dict):
        for item in value.values():
            yield from urls(item)
    elif isinstance(value, list):
        for item in value:
            yield from urls(item)
    elif isinstance(value, str) and value.startswith("https://raw.githubusercontent.com/"):
        yield value


def local_path(url: str) -> str:
    """Where a vendored copy of `url` lives below docs/; the same layout the privacy plugin uses.

    Raises:
        VendorError: The URL is not an immutable raster asset of one repository revision.
    """
    match = RAW.fullmatch(url)
    path = PurePosixPath(match["path"]) if match else None
    if match is None or path is None or ".." in path.parts or path.suffix.lower() not in RASTER:
        msg = f"not an immutable raster asset URL: {url}"
        raise VendorError(msg)
    return f"{EXTERNAL}/{url.removeprefix('https://')}"


def _git(checkout: Path, *args: str, timeout: float = 60) -> subprocess.CompletedProcess[bytes]:
    environment = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
    return subprocess.run(  # noqa: S603 - fixed git argv; repository, revision and path match RAW
        ["git", "-C", str(checkout), *args],  # noqa: S607
        env=environment | {"GIT_CONFIG_NOSYSTEM": "1", "GIT_TERMINAL_PROMPT": "0"},
        capture_output=True,
        check=False,
        timeout=timeout,
    )


def fetch(catalog: Path, folder: Path, known: dict[str, Path], host: str = GITHUB) -> dict[str, Path]:
    """Fetch below `folder` each repository that the catalog names and `known` lacks: its pinned revisions, no history.

    Returns:
        The checkouts by repository, `known` included.

    Raises:
        VendorError: A URL is not immutable, or a repository did not answer after the last pause either.
    """
    wanted: dict[str, set[str]] = {}
    for url in set(urls(json.loads(catalog.read_text(encoding="utf-8")))):
        local_path(url)  # refuses anything but an immutable screenshot before GitHub is asked
        match = RAW.fullmatch(url)
        if match and match["repository"] not in known:
            wanted.setdefault(match["repository"], set()).add(match["revision"])
    checkouts = dict(known)
    for repository, revisions in sorted(wanted.items()):
        checkout = checkouts[repository] = folder / repository
        checkout.mkdir(parents=True)
        _git(checkout, "init", "-q")
        _git(checkout, "config", "maintenance.auto", "false")  # nothing goes on in here once it is taken away
        request = ("fetch", "-q", "--depth=1", "--no-tags", f"{host}/{repository}", *sorted(revisions))
        for pause in (*PAUSES, None):
            asked = _git(checkout, *request, timeout=300)
            if asked.returncode == 0:
                break
            reason = asked.stderr.decode(errors="replace").strip()[-300:]
            if pause is None:
                msg = f"{repository} could not be fetched: {reason}"
                raise VendorError(msg)
            print(f"site-vendor: {repository} did not answer, again in {pause} s: {reason}", file=sys.stderr)
            time.sleep(pause)
    return checkouts


def _blob(checkout: Path, revision: str, path: str) -> bytes:
    found = _git(checkout, "cat-file", "blob", f"{revision}:{path}")
    if found.returncode != 0:
        msg = f"{checkout} does not have {revision}:{path}; fetch that revision or pin the checkout to it"
        raise VendorError(msg)
    if len(found.stdout) > MAX_BYTES:
        msg = f"{path} at {revision} is larger than {MAX_BYTES} bytes"
        raise VendorError(msg)
    return found.stdout


def vendor(catalog: Path, docs: Path, sources: dict[str, Path]) -> list[Path]:
    """Write every catalog screenshot from its repository's checkout; return the files written.

    Raises:
        VendorError: A URL is not immutable, its repository has no checkout, or the checkout lacks the revision.
    """
    written = []
    for url in sorted(set(urls(json.loads(catalog.read_text(encoding="utf-8"))))):
        target = docs / local_path(url)
        match = RAW.fullmatch(url)
        assert match is not None  # local_path refused anything else  # noqa: S101
        checkout = sources.get(match["repository"])
        if checkout is None:
            msg = f"no checkout for {match['repository']}: pass --source {match['repository']}=PATH or --fetch"
            raise VendorError(msg)
        data = _blob(checkout, match["revision"], match["path"])
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        written.append(target)
    return written


def main(argv: list[str]) -> int:
    """Vendor the screenshots; 1 when one cannot be vendored, 2 for bad arguments."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--catalog", type=Path, default=CATALOG)
    parser.add_argument("--docs", type=Path, default=DOCS)
    parser.add_argument("--source", action="append", default=[], metavar="OWNER/REPO=PATH")
    parser.add_argument("--fetch", action="store_true", help="fetch the repositories that no --source names")
    try:
        args = parser.parse_args(argv)
    except SystemExit as stop:
        return 2 if stop.code else 0
    sources = {}
    for source in args.source:
        repository, separator, path = source.partition("=")
        if not separator or not re.fullmatch(r"[A-Za-z0-9-]+/[A-Za-z0-9._-]+", repository) or not path:
            print(f"--source takes OWNER/REPO=PATH, not {source!r}", file=sys.stderr)
            return 2
        sources[repository] = Path(path)
    try:
        with tempfile.TemporaryDirectory(prefix="site-vendor-") as folder:
            known = fetch(args.catalog, Path(folder), sources) if args.fetch else sources
            written = vendor(args.catalog, args.docs, known)
    except VendorError as error:
        print(f"site-vendor: {error}", file=sys.stderr)
        return 1
    print(f"site-vendor: {len(written)} screenshots in {args.docs / EXTERNAL}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
