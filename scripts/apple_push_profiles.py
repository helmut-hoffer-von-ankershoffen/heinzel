#!/usr/bin/env -S uv run --quiet --script
# /// script
# requires-python = ">=3.15"
# dependencies = ["cryptography==50.0.2", "pyjwt==2.15.1"]  # pyjwt[crypto]: ES256 needs cryptography
# ///
"""Provision push for the iOS app (ADR 0176): the App IDs, the Push capability and the App Store profiles.

Through the App Store Connect API, idempotently:

1. registers team.heinzel.apple.notifications (the notification service extension) as an iOS bundle identifier;
2. enables Push Notifications on team.heinzel.apple;
3. creates the App Store profiles of the app and the extension with the Apple Distribution certificate, under the
   names apple/distribution/ExportOptions-testflight.plist uses, and only after each is written removes the older
   profile of the same name. If Apple refuses a second profile of that name, nothing is deleted: remove the old one
   in the developer account and run again.

Each profile's base64 is written to a private file in OUT; only the file paths are printed, named by the GitHub secret
they belong to:

    HEINZEL_IOS_PROFILE_B64=OUT/team.heinzel.apple.mobileprovision.b64
    HEINZEL_IOS_NOTIFICATIONS_PROFILE_B64=OUT/team.heinzel.apple.notifications.mobileprovision.b64

Enabling Push changes the app's App ID, so its Developer ID profile must be made again afterwards:
`scripts/apple_devid_profiles.py OUT`. Credentials as there (ASC_KEY_ID, ASC_ISSUER_ID, ASC_KEY_PATH, or the env file).
No key, token or profile content is ever printed.
"""

from __future__ import annotations

import argparse
import importlib.util
import os
import pathlib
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
PROFILE_TYPE = "IOS_APP_STORE"
CERTIFICATE_TYPES = "DISTRIBUTION,IOS_DISTRIBUTION"
PUSH = "PUSH_NOTIFICATIONS"
# Bundle identifier -> (GitHub secret, the exact profile name the export options name).
TARGETS = {
    APP: ("HEINZEL_IOS_PROFILE_B64", "Heinzel iOS App Store Mini"),
    NOTIFICATIONS: ("HEINZEL_IOS_NOTIFICATIONS_PROFILE_B64", "Heinzel iOS Notifications App Store Mini"),
}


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


def ensure_push(call: Call, bundle: str) -> bool:
    """Enable Push Notifications on the bundle; whether it had to be enabled now."""
    capabilities = call("GET", f"/v1/bundleIds/{bundle}/bundleIdCapabilities", None).get("data", [])
    if any(item.get("attributes", {}).get("capabilityType") == PUSH for item in capabilities):
        return False
    call(
        "POST",
        "/v1/bundleIdCapabilities",
        {
            "data": {
                "type": "bundleIdCapabilities",
                "attributes": {"capabilityType": PUSH},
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


def make_profile(call: Call, identifier: str, bundle: str, certificate: str, out: pathlib.Path) -> pathlib.Path:
    """Make the profile of the export options' name, write its base64 privately, then remove the older one.

    The new profile comes first, as in apple_devid_profiles.py: a refused or empty answer leaves the old profile in
    place, so the release is never left without one.

    Raises:
        ProfileError: If Apple refuses the new profile or returns no content; nothing was deleted then.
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


def run(call: Call, out: pathlib.Path, certificate: str | None = None, now: datetime | None = None) -> list[str]:
    """Provision push; the lines name each secret and its base64 file, then what to run next."""
    moment = now or datetime.now(UTC)
    out.mkdir(parents=True, exist_ok=True, mode=0o700)
    chosen = distribution_certificate(call, certificate, moment)
    bundles = {APP: _shared.bundle_id(call, APP), NOTIFICATIONS: ensure_bundle(call, NOTIFICATIONS, "Heinzel Notices")}
    enabled = ensure_push(call, bundles[APP])
    lines = [
        f"{TARGETS[identifier][0]}={make_profile(call, identifier, bundles[identifier], chosen, out)}"
        for identifier in TARGETS
    ]
    if enabled:
        lines.append("Push was enabled now: refresh the Developer ID profiles with scripts/apple_devid_profiles.py.")
    return lines


def main(argv: list[str] | None = None) -> int:
    """Command line entry."""
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("out", type=pathlib.Path, help="private folder for the base64 profile files")
    parser.add_argument("--certificate-id", help="App Store Connect id of the Apple Distribution certificate")
    args = parser.parse_args(argv)
    try:
        lines = run(_shared.api(_shared.load_credentials()), args.out.expanduser(), args.certificate_id)
    except ProfileError as error:
        print(error, file=sys.stderr)
        return 1
    print("\n".join(lines))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
