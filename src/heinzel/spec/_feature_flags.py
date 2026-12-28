"""Feature flags: big work merges dark and stays off until someone switches it on by name (ADR 0115).

A flag hides behaviour, not data: a state schema change follows the rule that schemas are only ever fixed forward.
Register a flag here when the work starts, and delete it with its checks when the work ships.

What shipped and a person can still switch off moves from `FEATURES` to `SWITCHES`: it is on for everybody, and a plain
switch of the same name in the kernel's settings turns it off (ADR 0115, 28 December 2026). The checks stay the same.

The declarations of `heinzel.kernel.ai._features`, which stays the published path: the functions keep it as their
`__module__` and read `FEATURES` and `RETIRED_FEATURES` there at call time when it is loaded, so setting one there (a
test's `monkeypatch`) still applies.
"""

import sys
from collections.abc import Set as AbstractSet
from typing import Protocol, cast

_PUBLISHED_MODULE = "heinzel.kernel.ai._features"

FEATURES: dict[str, str] = {
    "push_notices": "Notices also pushed to the iPhone, iPad and Mac apps, end-to-end encrypted through the Heinzel "
    "push relay (ADR 0176); a project's hz.toml can't switch it.",
    "live_activities": "Live Activities on the iPhone and iPad for the next meeting and a Heinzel at work (ADR 0182); "
    "nothing starts one yet.",
    "attention_countdown": "A meeting countdown the Mac and iPhone apps read and answer; it replaces the 5-minute "
    "calendar notices; a project's hz.toml can't switch it.",
    "working_location_edit": "Doctor also checks that your calendar connector may write, which setting a day's "
    "working location needs. Off, the edit is still offered whenever the connector can write; a read-only calendar is "
    "then no finding.",
    "share_to_heinzel": "Send to Heinzel: the share extension writes a shared link or text into a Heinzel's inbox, "
    "signed by the device's action key (ADR 0183); a project's hz.toml can't switch it.",
    "cookie_handoff": "Hand one site's imported sign-in to a paired iPhone or iPad, signed by the Mac app and sealed "
    "for that device (bead qb6uo); the Mac app's end of it is not built yet.",
    "point_at_it": "Suggest a change: point at anything in the app, say what should be different, and it becomes an "
    "issue with a picture in the tracker you choose for it in `suggest.tracker` (ADR 0141); a project's hz.toml can't "
    "switch it.",
    "heinzel_hands": "A Heinzel runs commands on this Mac, several at once and in the background, inside a fence that "
    "opens only the shared folder and the folders you gave it (ADR 0224). Off, it has no such tool; a project's "
    "hz.toml can't switch it.",
    "heinzel_hands_network": "A command of a Heinzel may reach web servers when the Heinzel asks for that, and then "
    "sees no notes and no given folder (ADR 0224). Off, no command has a network. It counts only beside "
    "`heinzel_hands`, and a project's hz.toml can't switch it.",
    "heinzel_things": "Files, photos and folders in the chat with a Heinzel (ADR 0214): add them beside your message "
    "and it answers about what is in them. Photos and PDFs need a Mac; a project's hz.toml can't switch it.",
    "work_sessions": "A Heinzel works in a folder you give it, inside a boundary hz proves first (ADR 0192); so far "
    "only `hz work check`, which tries that boundary; a project's hz.toml can't switch it.",
}
"""Every flag and what it switches on; everything is off unless named in the setting `features`."""

SWITCHES: frozenset[str] = frozenset({"heinzel_voice"})
"""What is on unless its person switches it off: each is a yes-or-no setting of this name in the kernel's `Settings`,
which a project's hz.toml can't set. A setting `features` that still names one is ignored, not reported."""


RETIRED_FEATURES = frozenset(
    {
        "persistent_web",
        "sidebar_browser",
        "durable_agents",
        "one_chat",
        "connected_frontdoor",
        "connected_channels",
        "captured_writes",
        "managed_mcp",
        "native_audio",
        "app_cookie_import",
        "pack_receipts",
    }
)
"""Flags that shipped or were removed (one_chat: the one kind of chat, ADR 0157; connected_channels: deleted, notices
and questions go to the owner's own chat, ADR 0160; captured_writes: deleted, ADR 0121 was not built;
managed_mcp: shipped, Start is always on, ADR 0175; native_audio: shipped, ADR 0166; app_cookie_import: shipped, ADR
0189; pack_receipts: shipped, ADR 0020); a setting still naming one is ignored, not reported."""


class _Flagged(Protocol):
    """What the flags read of settings (`heinzel.kernel.Settings`)."""

    @property
    def features(self) -> AbstractSet[str]: ...


def _published[T](name: str, default: T) -> T:
    """`name` on the published path when that module is loaded, else `default`: read on every call."""
    published = sys.modules.get(_PUBLISHED_MODULE)
    return default if published is None else cast("T", vars(published).get(name, default))


def feature_catalog() -> dict[str, str]:
    """Return the registered preview flags and their user-facing descriptions."""
    return _published("FEATURES", FEATURES).copy()


def feature_enabled(settings: _Flagged, name: str) -> bool:
    """Whether the flag `name` is on.

    Raises:
        KeyError: If `name` is not registered, so a typo in code can't silently leave work dark forever.
    """
    if name in SWITCHES:
        return getattr(settings, name) is True
    if name not in _published("FEATURES", FEATURES):
        raise KeyError(name)
    return name in settings.features


def unknown_features(settings: _Flagged) -> list[str]:
    """Names in the setting that no flag has, to report; they switch nothing on."""
    # Shipped work no longer has a gate; older selected profiles may still name these retired flags.
    known = _published("FEATURES", FEATURES).keys()
    return sorted(set(settings.features) - known - SWITCHES - _published("RETIRED_FEATURES", RETIRED_FEATURES))


for _function in (feature_catalog, feature_enabled, unknown_features):
    _function.__module__ = _PUBLISHED_MODULE

__all__ = ["FEATURES", "RETIRED_FEATURES", "SWITCHES", "feature_catalog", "feature_enabled", "unknown_features"]
