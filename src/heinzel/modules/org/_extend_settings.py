"""The switches of `[org.countdown]` and the person's work email, read afresh from their own files (ADR 0185)."""

__lazy_modules__ = [
    "heinzel.modules.org._models",
]

from pathlib import Path

from heinzel import Config, HeinzelError
from heinzel.modules.org._models import OrgSettings
from heinzel.modules.org.countdown import MeetingSettings


def meeting_settings() -> tuple[MeetingSettings, str | None]:
    """The switches and the email. A project's hz.toml can't switch either on. Off when unreadable."""
    try:
        config = Config.load(Path.home())
        return config.settings(MeetingSettings, "org.countdown"), config.settings(OrgSettings, "org").email
    except (HeinzelError, OSError, ValueError):
        return MeetingSettings(), None
