# /// script
# requires-python = ">=3.15"
# dependencies = []
# ///
"""Measure each album track's beat grid (tempo and first beat) offline and keep it as data.

The sidebar Heinzels hop on this grid while a track plays, phased by the real playback position; nothing is analysed
at run time. Run `uv run --script scripts/album_beats.py --write` after the album changes: it downloads every track
from where the app downloads it (the content-addressed `https://latent-heinzels.heinzel.team/media/sha256/...` objects
of `desktop/src/album-catalog.json`, verified by size and SHA-256, cached in `--cache`), measures it, writes a `beat`
entry into the catalog and the sidebar's copy `web/src/sound/album-beats.json`. Without `--write` it only reports.

Method (constant tempo, after Ellis 2007, "Beat Tracking by Dynamic Programming", the tempo estimate librosa uses):
`ffmpeg` decodes to 4 kHz mono, split at 200 Hz into a low and a high band. The onset strength is the half-wave
rectified rise of each band's log energy, 100 frames a second, summed and with its local mean removed. The tempo is the
autocorrelation peak of that envelope between 40 and 220 BPM, weighted by a log-normal prior around 120 BPM (one octave
wide) so the felt octave wins over its half and double. It is refined, and the first beat found, by folding the
envelope at candidate periods: the period whose fold is most peaked wins and the peak's phase is the first beat. The
fold's peak over its mean is the confidence; a track below `CONFIDENT` (ambient, no steady beat) gets no grid and its
Heinzels bob gently instead.

An album mixed at one tempo (`SET_TEMPO`) keeps that tempo: measured track by track, a set's sparse parts read as a
fraction of it. Only the first beat is measured there, and by the kick: an off-beat hat is often the sharper onset, so
the strongest onset alone puts the hops half a beat late. The beat is the onset the low band answers (`kick_phase`).

Why no library: the decoding needs `ffmpeg` (any build; `brew install ffmpeg`), which the album's own tooling already
uses; the analysis is a few hundred lines of arithmetic in the standard library, so no audio stack (numpy, numba,
librosa) enters the project's lock for a script that runs once per album.
"""

import argparse
import hashlib
import json
import math
import re
import shutil
import subprocess
import sys
import urllib.request
from array import array
from dataclasses import dataclass
from operator import mul
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / "desktop" / "src" / "album-catalog.json"
WEB_COPY = ROOT / "web" / "src" / "sound" / "album-beats.json"
ORIGIN = "https://latent-heinzels.heinzel.team"
SHA256 = re.compile(r"[0-9a-f]{64}")
RATE = 4000  # samples a second after decoding; the bands' energy needs no more
FPS = 100  # onset frames a second
HOP = RATE // FPS
MIN_BPM, MAX_BPM, PRIOR_BPM = 40.0, 220.0, 120.0
BINS = 50  # phase bins of a fold
SET_TEMPO = {"stay-close-until-we-see-the-light": 129.0}  # album id to the tempo its set was mixed at
KICK_SECONDS = 0.1  # how long a kick's low end sounds after its onset
CONFIDENT = 2.0  # fold peak over its mean; steady music is far above, noise and ambience below
METHOD = (
    "onset autocorrelation with a 120 BPM log-normal prior, refined by envelope folding; a set mixed at one tempo "
    "keeps it, and its first beat is the onset the kick's low end follows (scripts/album_beats.py)"
)


@dataclass(frozen=True)
class Grid:
    """A constant-tempo beat grid and how sure the measurement is."""

    bpm: float
    offset: float  # seconds from the track's start to its first beat, less than one beat
    confidence: float


def media_url(media: dict[str, Any]) -> str:
    """Where the app downloads this track.

    Raises:
        ValueError: the key is not the content-addressed `/media/sha256/<sha256>.mp4` of its digest.
    """
    sha = str(media.get("sha256", ""))
    if not SHA256.fullmatch(sha) or media.get("key") != f"/media/sha256/{sha}.mp4":
        message = f"not a content-addressed album object: {media.get('key')!r}"
        raise ValueError(message)
    return f"{ORIGIN}/media/sha256/{sha}.mp4"


def fetch(media: dict[str, Any], cache: Path) -> Path:
    """The verified file in `cache`, downloaded once.

    Raises:
        ValueError: the download's size or SHA-256 is not the catalog's.
    """
    target = cache / f"{media['sha256']}.mp4"
    if target.exists() and hashlib.sha256(target.read_bytes()).hexdigest() == media["sha256"]:
        return target
    # The media host refuses urllib's default agent; a plain client name passes.
    request = urllib.request.Request(media_url(media), headers={"User-Agent": "album-beats/1"})  # noqa: S310 - fixed https origin
    with urllib.request.urlopen(request, timeout=120) as answer:  # noqa: S310 - fixed https origin
        data = answer.read()
    if len(data) != media["bytes"] or hashlib.sha256(data).hexdigest() != media["sha256"]:
        message = f"{media['key']}: size or SHA-256 mismatch"
        raise ValueError(message)
    partial = target.with_suffix(".part")
    partial.write_bytes(data)
    partial.replace(target)
    return target


def decode(path: Path) -> array[int]:
    """Interleaved s16 at `RATE`: channel 0 below 200 Hz, channel 1 above.

    Raises:
        SystemExit: ffmpeg is not installed.
    """
    graph = (
        "[0:a:0]aresample=4000,aformat=channel_layouts=mono,asplit=2[a][b];"
        "[a]lowpass=f=200[lo];[b]highpass=f=200[hi];[lo][hi]amerge=inputs=2[out]"
    )
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        message = "album_beats: ffmpeg is needed to decode the album (brew install ffmpeg)"
        raise SystemExit(message)
    raw = subprocess.run(  # noqa: S603 - fixed arguments, a local file
        [ffmpeg, "-v", "error", "-i", str(path), "-filter_complex", graph, "-map", "[out]", "-f", "s16le", "-"],
        check=True,
        capture_output=True,
        timeout=600,  # a ten-minute track decodes in seconds
    ).stdout
    samples: array[int] = array("h")
    samples.frombytes(raw[: len(raw) // 4 * 4])
    if sys.byteorder != "little":
        samples.byteswap()
    return samples


def onsets(samples: array[int]) -> list[float]:
    """Onset strength, `FPS` frames a second, from interleaved two-band s16 samples."""
    frames = len(samples) // (2 * HOP)
    envelope = [0.0] * frames
    previous = [0.0, 0.0]
    for frame in range(frames):
        start = frame * 2 * HOP
        rise = 0.0
        for band in (0, 1):
            chunk = samples[start + band : start + 2 * HOP : 2]
            level = math.log10(1e-6 + sum(map(mul, chunk, chunk)) / (HOP * 32768.0**2))
            if frame:
                rise += max(0.0, level - previous[band])
            previous[band] = level
        envelope[frame] = rise
    # Remove the local mean (half a second either side) so slow swells don't read as beats.
    width = FPS // 2
    running = [0.0]
    for value in envelope:
        running.append(running[-1] + value)
    out = []
    for index, value in enumerate(envelope):
        low, high = max(0, index - width), min(frames, index + width + 1)
        out.append(max(0.0, value - (running[high] - running[low]) / (high - low)))
    return out


def _prior(bpm: float) -> float:
    return math.exp(-0.5 * math.log2(bpm / PRIOR_BPM) ** 2)


def _fold(envelope: list[float], period: float) -> tuple[float, float]:
    """Peak over mean of the envelope folded at `period` frames, and the peak's phase in frames."""
    bins = [0.0] * BINS
    scale = BINS / period
    for index, value in enumerate(envelope):
        if value:
            bins[int((index % period) * scale) % BINS] += value
    total = sum(bins)
    if not total:
        return 0.0, 0.0
    smooth = [bins[i - 1] * 0.25 + bins[i] * 0.5 + bins[(i + 1) % BINS] * 0.25 for i in range(BINS)]
    peak = max(range(BINS), key=smooth.__getitem__)
    # Centre of mass of the peak and its neighbours, for sub-bin phase.
    left, centre, right = bins[peak - 1], bins[peak], bins[(peak + 1) % BINS]
    shift = (right - left) / (left + centre + right) if left + centre + right else 0.0
    return smooth[peak] / (total / BINS), ((peak + 0.5 + shift) / scale) % period


def measure(envelope: list[float]) -> Grid:
    """The constant-tempo grid that best explains the onset envelope."""
    count = len(envelope)
    if not any(envelope):
        return Grid(0.0, 0.0, 0.0)
    lags = range(int(FPS * 60 / MAX_BPM), int(FPS * 60 / MIN_BPM) + 1)
    score = {
        lag: sum(map(mul, envelope, envelope[lag:])) / (count - lag) * _prior(FPS * 60 / lag)
        for lag in lags
        if lag < count
    }
    best = max(score, key=score.__getitem__)
    before, after = score.get(best - 1, score[best]), score.get(best + 1, score[best])
    bend = before - 2 * score[best] + after
    lag = best + (0.5 * (before - after) / bend if bend else 0.0)
    bpm = FPS * 60 / lag
    # Coarse then fine: 1.5 % either side in 0.1 BPM steps, then 0.12 BPM either side in 0.01 BPM steps.
    for half, step in ((bpm * 0.015, 0.1), (0.12, 0.01)):
        candidates = [bpm - half + step * k for k in range(int(2 * half / step) + 1)]
        bpm = max(candidates, key=lambda c: _fold(envelope, FPS * 60 / c)[0])
    confidence, phase = _fold(envelope, FPS * 60 / bpm)
    return Grid(bpm, phase / FPS, confidence)


def kick_phase(samples: array[int], envelope: list[float], bpm: float) -> Grid:
    """The grid at a known tempo whose beats fall on the kick.

    Both the onsets and the low band's loudness are folded at one beat. Each phase counts as much as its onset is sharp
    and as the low end right after it is loud, so a hat between two kicks loses to the kick.
    """
    period = FPS * 60 / bpm
    scale = BINS / period
    onset, low = [0.0] * BINS, [0.0] * BINS
    for index, value in enumerate(envelope):
        chunk = samples[index * 2 * HOP : (index + 1) * 2 * HOP : 2]
        place = int((index % period) * scale) % BINS
        onset[place] += value
        low[place] += sum(map(mul, chunk, chunk))
    total = sum(onset)
    if not total:
        return Grid(0.0, 0.0, 0.0)
    after = max(1, round(KICK_SECONDS * FPS * scale))
    smooth = [onset[i - 1] * 0.25 + onset[i] * 0.5 + onset[(i + 1) % BINS] * 0.25 for i in range(BINS)]
    body = [sum(low[(i + step) % BINS] for step in range(after)) for i in range(BINS)]
    peak = max(range(BINS), key=lambda i: smooth[i] * body[i])
    left, centre, right = onset[peak - 1], onset[peak], onset[(peak + 1) % BINS]
    shift = (right - left) / (left + centre + right) if left + centre + right else 0.0
    phase = ((peak + 0.5 + shift) / scale) % period
    return Grid(bpm, phase / FPS, smooth[peak] / (total / BINS))


def entry(grid: Grid) -> dict[str, float] | None:
    """The catalog's `beat` entry, or None when the track has no steady beat."""
    if grid.confidence < CONFIDENT:
        return None
    return {"bpm": round(grid.bpm, 3), "offsetSeconds": round(grid.offset, 4)}


def web_copy(catalog: dict[str, Any]) -> dict[str, Any]:
    """The sidebar's copy: track id to beat grid, for every track that has one."""
    tracks = {
        track["id"]: track["beat"] for album in catalog["albums"] for track in album["tracks"] if track.get("beat")
    }
    return {"schemaVersion": 1, "method": METHOD, "tracks": tracks}


def dump(data: dict[str, Any]) -> str:
    """JSON as the catalog is formatted."""
    return json.dumps(data, indent=2, ensure_ascii=False) + "\n"


def main(argv: list[str] | None = None) -> int:
    """Measure every track; with `--write`, store the grids."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--cache", type=Path, required=True, help="folder for the downloaded tracks (not the repo)")
    parser.add_argument("--write", action="store_true", help="write the catalog and its web copy")
    parser.add_argument("--only", action="append", default=[], help="measure only this track id (repeatable)")
    args = parser.parse_args(argv)
    args.cache.mkdir(parents=True, exist_ok=True)
    catalog = json.loads(CATALOG.read_text(encoding="utf-8"))
    for album in catalog["albums"]:
        tempo = SET_TEMPO.get(album["id"])
        for track in album["tracks"]:
            if args.only and track["id"] not in args.only:
                continue
            samples = decode(fetch(track["media"], args.cache))
            envelope = onsets(samples)
            grid = kick_phase(samples, envelope, tempo) if tempo else measure(envelope)
            beat = entry(grid)
            track.pop("beat", None)
            if beat:
                track["beat"] = beat
            note = "" if beat else "  (no steady beat: gentle bob)"
            print(f"{track['id']:40} {grid.bpm:8.3f} BPM  first beat {grid.offset:6.3f} s", end="")
            print(f"  confidence {grid.confidence:5.2f}{note}")
    if args.write:
        CATALOG.write_text(dump(catalog), encoding="utf-8")
        WEB_COPY.write_text(dump(web_copy(catalog)), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
