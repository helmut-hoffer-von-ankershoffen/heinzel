#!/usr/bin/env -S uv run --quiet --script
# /// script
# requires-python = ">=3.15"
# dependencies = ["cryptography==50.0.2", "pyjwt==2.15.1"]  # pyjwt[crypto]: ES256 needs cryptography
# ///
"""Provision the iOS app and its extensions: App IDs, capabilities (push, ADR 0176; App Groups) and profiles.

Through the App Store Connect API, idempotently:

1. registers team.heinzel.apple.notifications (the notification service extension) as an iOS bundle identifier;
2. registers team.heinzel.apple.share (the Send to Heinzel share extension);
3. enables Push Notifications on team.heinzel.apple and App Groups on the share extension;
4. creates the App Store profiles of the app and the extensions with the Apple Distribution certificate, under the
   names apple/distribution/ExportOptions-testflight.plist uses, and only after each is written removes the older
   profile of the same name. If Apple refuses a second profile of that name, nothing is deleted: remove the old one
   in the developer account and run again.

The App Store Connect API can switch the App Groups capability on but cannot assign a group to an App ID. A share
profile without group.team.heinzel.apple.activity is therefore removed again and refused: assign the group to
team.heinzel.apple.share in the developer account (Certificates, Identifiers & Profiles; needs a sign-in), then run
again. `--only IDENTIFIER` provisions that one target and leaves the other App IDs and profiles untouched.

Each profile's base64 is written to a private file in OUT; only the file paths are printed, named by the GitHub secret
they belong to:

    HEINZEL_IOS_PROFILE_B64=OUT/team.heinzel.apple.mobileprovision.b64
    HEINZEL_IOS_NOTIFICATIONS_PROFILE_B64=OUT/team.heinzel.apple.notifications.mobileprovision.b64
    HEINZEL_IOS_SHARE_PROFILE_B64=OUT/team.heinzel.apple.share.mobileprovision.b64

Enabling Push changes the app's App ID, so its Developer ID profile must be made again afterwards:
`scripts/apple_devid_profiles.py OUT`. Credentials as there (ASC_KEY_ID, ASC_ISSUER_ID, ASC_KEY_PATH, or the env file).
No key, token or profile content is ever printed.
"""

from __future__ import annotations

import argparse
import base64
import importlib.util
import os
import pathlib
import plistlib
import sys
from datetime import UTC, datetime
from typing import Any

_SIBLING = pathlib.Path(__file__).with_name("apple_devid_profiles.py")
_spec = importlib.util.spec_from_file_location("apple_devid_profiles", _SIBLING)
if _spec is None or _spec.loader is None:  # pragma: no cover - the sibling script is in the same folder
    _MISSING = f"{_SIBLING} is missing"
    raise SystemExit(_MISSING)
_shared = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_shared)

ProfileError = _shared.ProfileError
Call = _shared.Call
APP = "team.heinzel.apple"
NOTIFICATIONS = "team.heinzel.apple.notifications"
SHARE = "team.heinzel.apple.share"
APP_GROUP = "group.team.heinzel.apple.activity"
PROFILE_TYPE = "IOS_APP_STORE"
CERTIFICATE_TYPES = "DISTRIBUTION,IOS_DISTRIBUTION"
PUSH = "PUSH_NOTIFICATIONS"
APP_GROUPS = "APP_GROUPS"
# Bundle identifier -> (GitHub secret, the exact profile name the export options name).
TARGETS = {
    APP: ("HEINZEL_IOS_PROFILE_B64", "Heinzel iOS App Store Mini"),
    NOTIFICATIONS: ("HEINZEL_IOS_NOTIFICATIONS_PROFILE_B64", "Heinzel iOS Notifications App Store Mini"),
    SHARE: ("HEINZEL_IOS_SHARE_PROFILE_B64", "Heinzel iOS Share App Store Mini"),
}
# Extension identifiers this script registers -> the App ID's name.
NAMES = {NOTIFICATIONS: "Heinzel Notices", SHARE: "Heinzel Share"}


def ensure_bundle(call: Call, identifier: str, name: str) -> str:
    """The resource id of `identifier`, registered as an iOS bundle identifier if it isn't yet."""
    try:
        return _shared.bundle_id(call, identifier)
    except ProfileError:
        pass
    created = call(
        "POST",
        "/v1/bundleIds",
        {"data": {"type": "bundleIds", "attributes": {"identifier": identifier, "name": name, "platform": "IOS"}}},
    )
    found = created.get("data", {}).get("id")
    if not isinstance(found, str) or not found:
        msg = f"Apple did not register {identifier}."
        raise ProfileError(msg)
    return found


def ensure_capability(call: Call, bundle: str, capability: str) -> bool:
    """Enable the capability on the bundle; whether it had to be enabled now."""
    capabilities = call("GET", f"/v1/bundleIds/{bundle}/bundleIdCapabilities", None).get("data", [])
    if any(item.get("attributes", {}).get("capabilityType") == capability for item in capabilities):
        return False
    call(
        "POST",
        "/v1/bundleIdCapabilities",
        {
            "data": {
                "type": "bundleIdCapabilities",
                "attributes": {"capabilityType": capability},
                "relationships": {"bundleId": {"data": {"type": "bundleIds", "id": bundle}}},
            }
        },
    )
    return True


def distribution_certificate(call: Call, chosen: str | None, now: datetime) -> str:
    """The valid Apple Distribution certificate: the named one, or the only one.

    Raises:
        ProfileError: If none or several are valid, or the named one is not valid.
    """
    path = _shared._query("/v1/certificates", certificateType=CERTIFICATE_TYPES)  # noqa: SLF001 - the sibling's query
    data = call("GET", path, None).get("data", [])

    def valid(item: dict[str, Any]) -> bool:
        expires = item.get("attributes", {}).get("expirationDate")
        try:
            return bool(expires) and datetime.fromisoformat(expires) > now
        except ValueError:
            return False

    ids = [str(item["id"]) for item in data if valid(item)]
    if chosen is not None:
        if chosen not in ids:
            msg = "The named certificate is not a valid Apple Distribution certificate."
            raise ProfileError(msg)
        return chosen
    if len(ids) != 1:
        msg = (
            f"Found {len(ids)} valid Apple Distribution certificates; "
            "pass --certificate-id with the one in HEINZEL_IOS_CERTIFICATE_B64."
        )
        raise ProfileError(msg)
    return ids[0]


def app_groups(content: str) -> list[str]:
    """The App Groups a profile authorizes, read from the property list inside its signed envelope."""
    try:
        raw = base64.b64decode(content, validate=True)
        body = raw[raw.index(b"<?xml") : raw.index(b"</plist>") + len(b"</plist>")]
        groups = plistlib.loads(body)["Entitlements"]["com.apple.security.application-groups"]
    except (ValueError, KeyError, TypeError, plistlib.InvalidFileException):
        return []
    return [str(group) for group in groups] if isinstance(groups, list) else []


def make_profile(call: Call, identifier: str, bundle: str, certificate: str, out: pathlib.Path) -> pathlib.Path:
    """Make the profile of the export options' name, write its base64 privately, then remove the older one.

    The new profile comes first, as in apple_devid_profiles.py: a refused or empty answer leaves the old profile in
    place, so the release is never left without one.

    Raises:
        ProfileError: If Apple refuses the new profile or returns no content (nothing was deleted then), or the share
            profile lacks the App Group (only that new profile is removed again).
    """
    _secret, name = TARGETS[identifier]
    existing = call("GET", _shared._query(f"/v1/bundleIds/{bundle}/profiles"), None).get("data", [])  # noqa: SLF001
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
    new = created.get("data", {}).get("id")
    if not isinstance(content, str) or not content:
        msg = f"Apple returned no profile content for {identifier}; the old profile is kept."
        raise ProfileError(msg)
    if identifier == SHARE and APP_GROUP not in app_groups(content):
        call("DELETE", f"/v1/profiles/{new}", None)
        msg = (
            f"The profile of {identifier} lacks {APP_GROUP}: assign that App Group to the App ID in the developer "
            "account (needs a sign-in), then run again."
        )
        raise ProfileError(msg)
    target = out / f"{identifier}.mobileprovision.b64"
    descriptor = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(descriptor, "w") as handle:
        handle.write(content)
    target.chmod(0o600)
    # Only after the new profile is safely written: the older ones of the same name stop being needed.
    for item in existing:
        attributes = item.get("attributes", {})
        if attributes.get("profileType") == PROFILE_TYPE and attributes.get("name") == name and item.get("id") != new:
            call("DELETE", f"/v1/profiles/{item['id']}", None)
    return target


def run(
    call: Call,
    out: pathlib.Path,
    certificate: str | None = None,
    now: datetime | None = None,
    only: str | None = None,
) -> list[str]:
    """Provision every target, or `only` one; the lines name each secret and its base64 file, then what to run next."""
    moment = now or datetime.now(UTC)
    out.mkdir(parents=True, exist_ok=True, mode=0o700)
    chosen = distribution_certificate(call, certificate, moment)
    wanted = [only] if only else list(TARGETS)
    bundles = {
        identifier: ensure_bundle(call, identifier, NAMES[identifier])
        if identifier in NAMES
        else _shared.bundle_id(call, identifier)
        for identifier in wanted
    }
    enabled = APP in bundles and ensure_capability(call, bundles[APP], PUSH)
    if SHARE in bundles:
        ensure_capability(call, bundles[SHARE], APP_GROUPS)
    lines = [
        f"{TARGETS[identifier][0]}={make_profile(call, identifier, bundles[identifier], chosen, out)}"
        for identifier in wanted
    ]
    if enabled:
        lines.append("Push was enabled now: refresh the Developer ID profiles with scripts/apple_devid_profiles.py.")
    return lines


def main(argv: list[str] | None = None) -> int:
    """Command line entry."""
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("out", type=pathlib.Path, help="private folder for the base64 profile files")
    parser.add_argument("--certificate-id", help="App Store Connect id of the Apple Distribution certificate")
    parser.add_argument("--only", choices=list(TARGETS), help="provision just this target")
    args = parser.parse_args(argv)
    try:
        call = _shared.api(_shared.load_credentials())
        lines = run(call, args.out.expanduser(), args.certificate_id, only=args.only)
    except ProfileError as error:
        print(error, file=sys.stderr)
        return 1
    print("\n".join(lines))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
