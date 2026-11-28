"""Compatibility declarations for soundscapes (ADR 0058, ADR 0166)."""

import hashlib
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import cast

from pydantic import ValidationError

from heinzel.kernel._lets import Let
from heinzel.services.look import _soundscapes as _sound_service
from heinzel.services.look._soundscapes import (
    _ID3,
    _MP3_BITRATES,
    _MP3_FRAME_HEADER,
    _MP3_RATES,
    _OGG,
    _TRACK_TYPES,
    _TYPES,
    AUDIO_FILE,
    DAYPARTS,
    MAX_ASSET_BYTES,
    MAX_CURVE,
    MAX_LAYERS,
    MAX_LINE,
    MAX_NAME,
    MAX_PAIRS,
    MAX_SOUNDSCAPE_BYTES,
    MAX_TITLE,
    MAX_TRACK_SECONDS,
    MAX_TRACK_URL,
    MAX_TRACKS,
    MEDIA_ORIGINS,
    NAME,
    NEEDS_ATTRIBUTION,
    NUMERIC_SIGNALS,
    OFF,
    SOUND_CSP,
    SOUND_ROUTE,
    SOUNDSCAPE_SUFFIX,
    STREAM_PROVIDERS,
    TRACK_URL,
    VIDEO,
    AfterValidator,
    Annotated,
    AudioFile,
    BaseModel,
    ConfigDict,
    Field,
    Line,
    Literal,
    Mapping,
    NoticeKind,
    Self,
    SoundAsset,
    SoundAssets,
    SoundEarcon,
    SoundLayer,
    Soundscape,
    SoundStream,
    SoundTrack,
    StreamProvider,
    ThemeChoice,
    _https,
    _mp3_frame_length,
    _mp3_frames,
    _one_line,
    _parts,
    _points,
    _provider,
    _read_regular,
    _track_url,
    audio_type,
    model_validator,
    problems_of,
    re,
    read_audio,
    sourced_soundscapes,
    tomllib,
    urlsplit,
)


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


def read_regular_file(path: Path, limit: int, where: str) -> bytes:
    """Read through the historical reader patchpoint."""
    return _read_regular(path, limit, where)


_sound_service.initialize_asset_source(cast("_sound_service.SoundAssetSource", sys.modules[__name__]))

# Preserve names historically available through star imports.


# Explicit historical re-exports.
__all__ = [
    "AUDIO_FILE",
    "DAYPARTS",
    "MAX_ASSET_BYTES",
    "MAX_CURVE",
    "MAX_LAYERS",
    "MAX_LINE",
    "MAX_NAME",
    "MAX_PAIRS",
    "MAX_SOUNDSCAPE_BYTES",
    "MAX_TITLE",
    "MAX_TRACKS",
    "MAX_TRACK_SECONDS",
    "MAX_TRACK_URL",
    "MEDIA_ORIGINS",
    "NAME",
    "NEEDS_ATTRIBUTION",
    "NUMERIC_SIGNALS",
    "OFF",
    "SOUNDSCAPE_SUFFIX",
    "SOUND_CSP",
    "SOUND_ROUTE",
    "STREAM_PROVIDERS",
    "TRACK_URL",
    "VIDEO",
    "_ID3",
    "_MP3_BITRATES",
    "_MP3_FRAME_HEADER",
    "_MP3_RATES",
    "_OGG",
    "_TRACK_TYPES",
    "_TYPES",
    "AfterValidator",
    "Annotated",
    "AudioFile",
    "BaseModel",
    "ConfigDict",
    "Field",
    "Let",
    "Line",
    "Literal",
    "Mapping",
    "NoticeKind",
    "Path",
    "Self",
    "SoundAsset",
    "SoundAssets",
    "SoundEarcon",
    "SoundLayer",
    "SoundStream",
    "SoundTrack",
    "Soundscape",
    "SoundscapeLet",
    "StreamProvider",
    "ThemeChoice",
    "ValidationError",
    "_https",
    "_mp3_frame_length",
    "_mp3_frames",
    "_one_line",
    "_parts",
    "_points",
    "_provider",
    "_read_regular",
    "_track_url",
    "audio_type",
    "cast",
    "dataclass",
    "hashlib",
    "model_validator",
    "problems_of",
    "re",
    "read_audio",
    "read_regular_file",
    "sourced_soundscapes",
    "sys",
    "tomllib",
    "urlsplit",
]
