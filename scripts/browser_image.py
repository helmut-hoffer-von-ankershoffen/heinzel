# /// script
# requires-python = ">=3.12"
# dependencies = []
# ///
"""Which job container the Linux browser lanes start from (bead 08jv0).

Writes `image=REF` to $GITHUB_OUTPUT (or stdout): the pinned image of `.github/browser-image/pin` when it is usable,
otherwise `image=` and the lanes install browsers and host libraries on the runner as before. Usable means: a pin is
set, it was built for the Playwright version web/package.json pins, ghcr.io serves that digest without credentials
(as the job container pulls it), and its build provenance verifies (`gh attestation verify`: this repository's
`browser-image.yml` on main, a GitHub-hosted runner).

An image that cannot be reached falls back with a warning. A malformed pin, a registry that serves another digest, or a
reachable image whose provenance does not verify fails closed (exit 1): that is a wrong image, not an outage.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Callable

REPO = Path(__file__).resolve().parent.parent
PIN = REPO / ".github/browser-image/pin"
PACKAGE = REPO / "web/package.json"
WORKFLOW = ".github/workflows/browser-image.yml"
REFERENCE = re.compile(r"^ghcr\.io/(?P<name>[a-z0-9][a-z0-9._/-]*)@(?P<digest>sha256:[0-9a-f]{64})$")
MANIFESTS = (
    "application/vnd.oci.image.index.v1+json, application/vnd.oci.image.manifest.v1+json, "
    "application/vnd.docker.distribution.manifest.list.v2+json, application/vnd.docker.distribution.manifest.v2+json"
)
TIMEOUT = 20


class PinError(Exception):
    """The pin or the image it names is wrong: the lanes fail closed."""

    def __init__(self, what: str, detail: str) -> None:
        """Say what is wrong, with the value that shows it."""
        super().__init__(f"{what}: {detail}")


@dataclass(frozen=True)
class Pin:
    """The pinned image reference (by digest) and the Playwright version it was built for."""

    image: str
    playwright: str


def read_pin(text: str) -> Pin:
    """The `image=` and `playwright=` lines of the pin file; comments and blank lines are ignored.

    Raises:
        PinError: an unknown line, an image that is not a ghcr.io reference by digest, or only one of both values.
    """
    values: dict[str, str] = {}
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        key, sep, value = line.partition("=")
        if not sep or key not in {"image", "playwright"}:
            message = "unexpected line in the pin"
            raise PinError(message, repr(line))
        values[key] = value.strip()
    pin = Pin(values.get("image", ""), values.get("playwright", ""))
    if pin.image and not REFERENCE.match(pin.image):
        message = "the pinned image is not a ghcr.io reference by sha256 digest"
        raise PinError(message, repr(pin.image))
    if bool(pin.image) != bool(pin.playwright):
        message = "the pin needs both image and playwright, or neither"
        raise PinError(message, repr(pin))
    return pin


def locked_playwright(package_json: str) -> str:
    """The playwright-core version web/package.json pins.

    Raises:
        PinError: web/package.json names no playwright-core.
    """
    package = json.loads(package_json)
    for section in ("dependencies", "devDependencies"):
        version = package.get(section, {}).get("playwright-core")
        if version:
            return str(version)
    message = "web/package.json pins no playwright-core"
    raise PinError(message, "dependencies, devDependencies")


def _open(url: str, headers: dict[str, str] | None = None) -> bytes | str:
    """GET one https URL on ghcr.io; with headers, a HEAD that returns the served digest header.

    Raises:
        PinError: the URL is not on https://ghcr.io/.
    """
    if not url.startswith("https://ghcr.io/"):
        message = "refusing a registry URL outside ghcr.io"
        raise PinError(message, url)
    method = "HEAD" if headers else "GET"
    request = urllib.request.Request(url, method=method, headers=headers or {})  # noqa: S310 - https://ghcr.io only
    with urllib.request.urlopen(request, timeout=TIMEOUT) as response:  # noqa: S310 - https://ghcr.io only
        return str(response.headers.get("Docker-Content-Digest", "")) if headers else bytes(response.read())


def anonymously_pullable(image: str, fetch: Callable[..., bytes | str] = _open) -> bool:
    """Whether ghcr.io serves this digest to a client without credentials, as the job container pulls it.

    Raises:
        PinError: the registry answered with another digest than the one asked for.
    """
    match = REFERENCE.match(image)
    if match is None:
        return False
    name, digest = match["name"], match["digest"]
    try:
        token = json.loads(fetch(f"https://ghcr.io/token?scope=repository:{name}:pull"))["token"]
        served = fetch(
            f"https://ghcr.io/v2/{name}/manifests/{digest}",
            {"Authorization": f"Bearer {token}", "Accept": MANIFESTS},
        )
    except (urllib.error.URLError, OSError, KeyError, ValueError, TypeError):
        return False
    if served and served != digest:
        message = "ghcr.io served another digest"
        raise PinError(message, f"{served!r} for {digest}")
    return True


def provenance_verifies(image: str, repository: str, run: Callable[..., subprocess.CompletedProcess[str]]) -> bool:
    """Whether the image's build provenance names this repository's image workflow on main, on a hosted runner."""
    command = [
        "gh", "attestation", "verify", f"oci://{image}",
        "--repo", repository,
        "--signer-workflow", f"{repository}/{WORKFLOW}",
        "--source-ref", "refs/heads/main",
        "--deny-self-hosted-runners",
    ]  # fmt: skip
    result = run(command, capture_output=True, text=True, check=False, timeout=120)
    sys.stderr.write(result.stdout + result.stderr)
    return result.returncode == 0


def decide(
    pin: Pin,
    locked: str,
    repository: str,
    pullable: Callable[[str], bool],
    verifies: Callable[[str, str], bool],
) -> tuple[str, str]:
    """The image the lanes start from ('' for the runner install) and why.

    Raises:
        PinError: the image is reachable but its provenance does not verify.
    """
    if not pin.image:
        return "", "no browser image is pinned; the lanes install browsers on the runner"
    if pin.playwright != locked:
        return "", (
            f"the browser image was built for Playwright {pin.playwright}, web/package.json pins {locked}; "
            "the lanes install browsers on the runner until the pin follows"
        )
    if not pullable(pin.image):
        return "", f"{pin.image} cannot be pulled without credentials; the lanes install browsers on the runner"
    if not verifies(pin.image, repository):
        message = "the build provenance does not verify"
        raise PinError(message, f"{pin.image} for {repository}")
    return pin.image, f"the browser lanes start from {pin.image}"


def main() -> int:
    """Write the decision as the step output `image`; exit 1 when the lanes must fail closed."""
    repository = os.environ.get("GITHUB_REPOSITORY", "")
    try:
        pin = read_pin(PIN.read_text(encoding="utf-8"))
        locked = locked_playwright(PACKAGE.read_text(encoding="utf-8"))
        image, reason = decide(
            pin,
            locked,
            repository,
            anonymously_pullable,
            lambda image, repo: provenance_verifies(image, repo, subprocess.run),
        )
    except PinError as error:
        print(f"::error::browser image: {error}")
        return 1
    print(f"::{'warning' if pin.image and not image else 'notice'}::{reason}")
    line = f"image={image}\n"
    output = os.environ.get("GITHUB_OUTPUT")
    if output:
        with Path(output).open("a", encoding="utf-8") as handle:
            handle.write(line)
    else:
        sys.stdout.write(line)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
