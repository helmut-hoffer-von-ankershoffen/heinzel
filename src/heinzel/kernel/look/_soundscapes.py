"""Compatibility declarations for soundscapes (ADR 0058, ADR 0166).

The soundscape models and audio checks live in `heinzel.services.look._soundscapes` and `SoundscapeLet` in
`heinzel.services.look._soundscape_let`; every class and function keeps this module as its `__module__`. The audio
checks read their limit and reader on this module when they run, and setting a name `SoundscapeLet` reads here (a
test's `monkeypatch`) still reaches it.
"""

import hashlib
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import cast

from pydantic import ValidationError

from heinzel.kernel._lets import Let
from heinzel.services.look import _soundscape_let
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
from heinzel.spec._published import PatchPoints, keep_patch_points

SoundscapeLet = _soundscape_let.SoundscapeLet
read_regular_file = _sound_service.read_regular_file

_sound_service.initialize_asset_source(cast("_sound_service.SoundAssetSource", sys.modules[__name__]))

# Preserve names historically available through star imports.


# The globals `SoundscapeLet` and the file reader read when they run, so a patch here reaches the leaf that reads it.
_PATCH_POINTS: PatchPoints = {
    name: ((_soundscape_let, name),)
    for name in (
        "MAX_SOUNDSCAPE_BYTES",
        "OFF",
        "SOUND_ROUTE",
        "Soundscape",
        "ValidationError",
        "hashlib",
        "problems_of",
        "read_audio",
    )
} | {"_read_regular": ((_sound_service, "_read_regular"),)}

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

keep_patch_points(__name__)
