#!/usr/bin/env -S uv run --quiet --script
# /// script
# requires-python = ">=3.15"
# dependencies = ["cryptography==50.0.2", "pyjwt==2.15.1"]  # pyjwt[crypto]: ES256 needs cryptography
# ///
"""Create or refresh the Developer ID provisioning profiles of the Swift app and its extensions.

For team.heinzel.apple, .widgets and .share this creates a new MAC_APP_DIRECT profile with the existing
Developer ID Application certificate through the App Store Connect API, then removes the older profiles this script
made for the same bundle. Each profile's base64 is written to a private file in OUT; only the file paths are printed,
named by the GitHub secret they belong to (environment macos-developer-id):

    HEINZEL_MAC_APP_PROFILE_B64=OUT/team.heinzel.apple.provisionprofile.b64
    HEINZEL_MAC_WIDGET_PROFILE_B64=OUT/team.heinzel.apple.widgets.provisionprofile.b64
    HEINZEL_MAC_SHARE_PROFILE_B64=OUT/team.heinzel.apple.share.provisionprofile.b64

team.heinzel.apple.share must be registered first (scripts/apple_push_profiles.py). `--only IDENTIFIER` refreshes
that one profile and leaves the others untouched.

Credentials: ASC_KEY_ID, ASC_ISSUER_ID and ASC_KEY_PATH from the environment, else from the env file
(ASC_ENV_FILE, default ~/.appstoreconnect/heinzel-mini.env). The key only signs the request token; no key, token or
profile content is ever printed. With more than one valid Developer ID Application certificate, pass
--certificate-id to name the one in HEINZEL_MAC_CERTIFICATE_B64.
"""

from __future__ import annotations

import argparse
import json
import os
import pathlib
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable, Mapping
from datetime import UTC, datetime
from typing import Any

API = "https://api.appstoreconnect.apple.com"
PROFILE_TYPE = "MAC_APP_DIRECT"
# Apple lists certificates of the newer intermediate under their own type.
CERTIFICATE_TYPE = "DEVELOPER_ID_APPLICATION,DEVELOPER_ID_APPLICATION_G2"
# Bundle identifier -> (GitHub secret, profile name prefix). The prefix marks the profiles this script owns.
TARGETS = {
    "team.heinzel.apple": ("HEINZEL_MAC_APP_PROFILE_B64", "Heinzel Developer ID App"),
    "team.heinzel.apple.widgets": ("HEINZEL_MAC_WIDGET_PROFILE_B64", "Heinzel Developer ID Widgets"),
    "team.heinzel.apple.share": ("HEINZEL_MAC_SHARE_PROFILE_B64", "Heinzel Developer ID Share"),
}
CREDENTIALS = ("ASC_KEY_ID", "ASC_ISSUER_ID", "ASC_KEY_PATH")

Call = Callable[[str, str, dict[str, Any] | None], dict[str, Any]]


class ProfileError(RuntimeError):
    """The account cannot provide the requested profiles; the message holds no secret."""


def load_credentials(environ: Mapping[str, str] = os.environ) -> dict[str, str]:
    """ASC credentials from the environment, else from the env file.

    Raises:
        ProfileError: If a credential is missing.
    """
    found = {name: environ[name] for name in CREDENTIALS if environ.get(name)}
    if len(found) < len(CREDENTIALS):
        path = pathlib.Path(environ.get("ASC_ENV_FILE", "~/.appstoreconnect/heinzel-mini.env")).expanduser()
        if path.is_file():
            for line in path.read_text().splitlines():
                key, sep, value = line.strip().removeprefix("export ").partition("=")
                if sep and key.strip() in CREDENTIALS and key.strip() not in found:
                    found[key.strip()] = value.strip().strip("'\"")
    missing = [name for name in CREDENTIALS if not found.get(name)]
    if missing:
        msg = f"Missing App Store Connect credentials: {', '.join(missing)}."
        raise ProfileError(msg)
    found["ASC_KEY_PATH"] = str(pathlib.Path(os.path.expandvars(found["ASC_KEY_PATH"])).expanduser())
    return found


def token(credentials: Mapping[str, str], now: float | None = None) -> str:
    """A 20-minute ES256 request token signed with the ASC key."""
    import jwt  # noqa: PLC0415 - only the live API path needs the signer

    issued = int(time.time() if now is None else now)
    payload = {"iss": credentials["ASC_ISSUER_ID"], "iat": issued, "exp": issued + 1200, "aud": "appstoreconnect-v1"}
    key = pathlib.Path(credentials["ASC_KEY_PATH"]).read_text()
    return jwt.encode(payload, key, algorithm="ES256", headers={"kid": credentials["ASC_KEY_ID"]})


def api(credentials: Mapping[str, str]) -> Call:
    """The live App Store Connect caller; errors carry the status and Apple's error codes only."""

    def call(method: str, path: str, body: dict[str, Any] | None) -> dict[str, Any]:
        request = urllib.request.Request(  # noqa: S310 - fixed HTTPS API origin
            API + path,
            method=method,
            data=json.dumps(body).encode() if body is not None else None,
            headers={"Authorization": f"Bearer {token(credentials)}", "Content-Type": "application/json"},
        )
        try:
            with urllib.request.urlopen(request, timeout=60) as response:  # noqa: S310 - fixed HTTPS API origin
                raw = response.read()
        except urllib.error.HTTPError as error:
            try:
                codes = [item.get("code", "") for item in json.loads(error.read()).get("errors", [])]
            except (ValueError, AttributeError):
                codes = []
            msg = f"{method} {path.split('?', maxsplit=1)[0]}: HTTP {error.code} {' '.join(codes)}".strip()
            raise ProfileError(msg) from None
        return json.loads(raw) if raw else {}

    return call


def _query(path: str, **filters: str) -> str:
    return (
        path
        + "?"
        + urllib.parse.urlencode({f"filter[{key}]": value for key, value in filters.items()} | {"limit": "200"})
    )


def bundle_id(call: Call, identifier: str) -> str:
    """The resource id of exactly `identifier` (the API filter also matches longer identifiers).

    Raises:
        ProfileError: If the bundle identifier is not registered.
    """
    data = call("GET", _query("/v1/bundleIds", identifier=identifier), None).get("data", [])
    matches = [str(item["id"]) for item in data if item.get("attributes", {}).get("identifier") == identifier]
    if len(matches) != 1:
        msg = f"Bundle identifier {identifier} is not registered exactly once in the developer account."
        raise ProfileError(msg)
    return matches[0]


def certificate_id(call: Call, chosen: str | None, now: datetime) -> str:
    """The valid Developer ID Application certificate: the named one, or the only one.

    Raises:
        ProfileError: If none or several are valid, or the named one is not valid.
    """
    data = call("GET", _query("/v1/certificates", certificateType=CERTIFICATE_TYPE), None).get("data", [])

    def valid(item: dict[str, Any]) -> bool:
        expires = item.get("attributes", {}).get("expirationDate")
        try:
            return bool(expires) and datetime.fromisoformat(expires) > now
        except ValueError:
            return False

    ids = [str(item["id"]) for item in data if valid(item)]
    if chosen is not None:
        if chosen not in ids:
            msg = "The named certificate is not a valid Developer ID Application certificate."
            raise ProfileError(msg)
        return chosen
    if len(ids) != 1:
        msg = (
            f"Found {len(ids)} valid Developer ID Application certificates; "
            "pass --certificate-id with the one in HEINZEL_MAC_CERTIFICATE_B64."
        )
        raise ProfileError(msg)
    return ids[0]


def refresh(call: Call, identifier: str, certificate: str, out: pathlib.Path, now: datetime) -> pathlib.Path:
    """Create the new profile, write its base64 privately, then remove this script's older profiles for the bundle.

    Raises:
        ProfileError: If Apple returns no profile content.
    """
    _secret, prefix = TARGETS[identifier]
    bundle = bundle_id(call, identifier)
    existing = call("GET", _query(f"/v1/bundleIds/{bundle}/profiles"), None).get("data", [])
    name = f"{prefix} {now:%Y%m%d%H%M%S}"
    created = call(
        "POST",
        "/v1/profiles",
        {
            "data": {
                "type": "profiles",
                "attributes": {"name": name, "profileType": PROFILE_TYPE},
                "relationships": {
                    "bundleId": {"data": {"type": "bundleIds", "id": bundle}},
                    "certificates": {"data": [{"type": "certificates", "id": certificate}]},
                },
            }
        },
    )
    content = created.get("data", {}).get("attributes", {}).get("profileContent")
    if not isinstance(content, str) or not content:
        msg = f"Apple returned no profile content for {identifier}."
        raise ProfileError(msg)
    target = out / f"{identifier}.provisionprofile.b64"
    descriptor = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(descriptor, "w") as handle:
        handle.write(content)
    pathlib.Path(target).chmod(0o600)
    # Only after the new profile is safely written: the older ones this script made stop being needed.
    for item in existing:
        attributes = item.get("attributes", {})
        if (
            attributes.get("profileType") == PROFILE_TYPE
            and str(attributes.get("name", "")).startswith(prefix + " ")
            and attributes.get("name") != name
        ):
            call("DELETE", f"/v1/profiles/{item['id']}", None)
    return target


def run(
    call: Call,
    out: pathlib.Path,
    certificate: str | None = None,
    now: datetime | None = None,
    only: str | None = None,
) -> list[str]:
    """Refresh every profile, or `only` one; the lines name each secret and its base64 file."""
    moment = now or datetime.now(UTC)
    out.mkdir(parents=True, exist_ok=True, mode=0o700)
    chosen = certificate_id(call, certificate, moment)
    return [
        f"{TARGETS[identifier][0]}={refresh(call, identifier, chosen, out, moment)}"
        for identifier in ([only] if only else TARGETS)
    ]


def main(argv: list[str] | None = None) -> int:
    """Command line entry."""
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("out", type=pathlib.Path, help="private folder for the base64 profile files")
    parser.add_argument("--certificate-id", help="App Store Connect id of the Developer ID Application certificate")
    parser.add_argument("--only", choices=list(TARGETS), help="refresh just this profile")
    args = parser.parse_args(argv)
    try:
        lines = run(api(load_credentials()), args.out.expanduser(), args.certificate_id, only=args.only)
    except ProfileError as error:
        print(error, file=sys.stderr)
        return 1
    print("\n".join(lines))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
