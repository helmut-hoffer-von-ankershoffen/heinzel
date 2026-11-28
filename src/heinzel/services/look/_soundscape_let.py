"""The soundscape let: a soundscape a module offers, checked with its audio files (ADR 0058, ADR 0166).

`heinzel.kernel.look._soundscapes` stays its published path: `SoundscapeLet` keeps it as its `__module__`, a process
that holds the class there (or, through 0.9.53, in `heinzel.kernel._soundscapes`) keeps its own after a wheel swap,
and the checks read the helpers here at call time, which the published facade forwards a patch to.
"""

import hashlib
from dataclasses import dataclass
from pathlib import Path

from pydantic import ValidationError

from heinzel.services.look._soundscapes import (
    MAX_SOUNDSCAPE_BYTES,
    OFF,
    SOUND_ROUTE,
    Soundscape,
    problems_of,
    read_audio,
)
from heinzel.spec._basic_lets import Let
from heinzel.spec._look_lets import published_at

_published = published_at("heinzel.kernel.look._soundscapes", "heinzel.kernel._soundscapes")


@_published
@dataclass(frozen=True, kw_only=True, slots=True)
class SoundscapeLet(Let):
    """A soundscape a module offers (`module.soundscape`), named after it; consumed by `system.sound`."""

    soundscape: Soundscape
    directory: Path | None = None
    """The directory of the soundscape's file, which its audio files are relative to; None for one built in Python."""

    def __post_init__(self) -> None:
        """Check the soundscape again, so one built with `model_construct` can't skip the checks, and its files.

        Raises:
            ValueError: If the soundscape isn't valid, is called `off`, the let isn't named after it, or an audio
                file doesn't pass the checks of `read_audio`, or all of them are larger than 8 MB.
        """
        try:
            soundscape = Soundscape.model_validate(self.soundscape.model_dump())
        except ValidationError as exc:
            msg = f"Soundscape {self.soundscape.name!r} isn't valid: {problems_of(exc)}"
            raise ValueError(msg) from exc
        if soundscape.name == OFF:
            msg = f"No plugin can offer a soundscape named {OFF!r}: that is no sound"
            raise ValueError(msg)
        if self.name != soundscape.name:
            msg = f"A soundscape let is named after its soundscape: {soundscape.name!r}, not {self.name!r}"
            raise ValueError(msg)
        assets = soundscape.assets()
        if assets and self.directory is None:
            msg = f"Soundscape {soundscape.name!r} ships audio files, so it comes from a soundscape file"
            raise ValueError(msg)
        total = sum(len(read_audio(self.directory, asset)[0]) for asset in assets.values()) if self.directory else 0
        if total > MAX_SOUNDSCAPE_BYTES:
            msg = f"Soundscape {soundscape.name!r} ships more than {MAX_SOUNDSCAPE_BYTES // 1024 // 1024} MB of audio"
            raise ValueError(msg)
        object.__setattr__(self, "soundscape", soundscape)

    def asset(self, part: str) -> tuple[bytes, str, str]:
        """The content, media type and extension of asset `part` (`layer-0`, `earcon-draft`), checked as it is read.

        Raises:
            ValueError: If there is no such asset, or its file no longer passes the checks of `read_audio`.
        """
        asset = self.soundscape.assets().get(part)
        if asset is None or self.directory is None:
            msg = f"Soundscape {self.soundscape.name!r} has no {part!r}"
            raise ValueError(msg)
        content, media_type = read_audio(self.directory, asset)
        return content, media_type, asset.file.rpartition(".")[2]

    def asset_url(self, part: str) -> str:
        """Where the web head serves asset `part`, with a version of its content, so a changed file is a new URL.

        Raises:
            ValueError: If there is no such asset, or its file no longer passes the checks of `read_audio`.
        """
        content, _, extension = self.asset(part)
        version = hashlib.sha256(content).hexdigest()[:16]
        return f"{SOUND_ROUTE}/{self.soundscape.name}/{part}.{extension}?v={version}"


__all__ = ["SoundscapeLet", "_published"]
