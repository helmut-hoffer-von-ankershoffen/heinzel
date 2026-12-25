"""The album's beat grid is measured offline from its audio and kept as data: the math, the catalog and its web copy."""

import importlib.util
import json
import math
import sys
from array import array
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit
ROOT = Path(__file__).resolve().parents[2]


def load(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    assert spec
    assert spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


beats = load("album_beats")


def clicks(bpm: float, offset: float, seconds: float, rate: int = beats.RATE, noise: float = 0.0) -> array:
    """A stereo s16 stream like the decoder's: a low thump and a high tick on every beat, quiet hiss between."""
    samples = array("h", bytes(4 * int(seconds * rate)))
    period = 60 / bpm
    seed = 7
    for frame in range(len(samples) // 2):
        seed = (seed * 1103515245 + 12345) & 0x7FFFFFFF
        hiss = (seed / 0x7FFFFFFF - 0.5) * noise
        since = (frame / rate - offset) % period
        hit = math.exp(-since * 40) if frame / rate >= offset else 0.0
        samples[2 * frame] = int(max(-1, min(1, hit * math.sin(2 * math.pi * 80 * since) + hiss)) * 20000)
        samples[2 * frame + 1] = int(max(-1, min(1, hit * math.sin(2 * math.pi * 1500 * since) * 0.5 + hiss)) * 20000)
    return samples


@pytest.mark.parametrize(("bpm", "offset"), [(120.0, 0.25), (96.0, 0.0), (140.0, 0.31), (75.0, 0.6)])
def test_measures_tempo_and_first_beat_of_a_click_track(bpm, offset):
    grid = beats.measure(beats.onsets(clicks(bpm, offset, 40, noise=0.05)))
    assert grid.bpm == pytest.approx(bpm, abs=0.25)
    period = 60 / bpm
    # The offset is the first beat at or after zero: the phase on the grid, modulo one beat.
    error = (grid.offset - offset) % period
    assert min(error, period - error) < 0.03
    assert grid.confidence >= beats.CONFIDENT


def test_noise_without_a_beat_is_not_confident():
    grid = beats.measure(beats.onsets(noise_only(30)))
    assert grid.confidence < beats.CONFIDENT


def noise_only(seconds: float) -> array:
    samples = array("h", bytes(4 * int(seconds * beats.RATE)))
    seed = 3
    for index in range(len(samples)):
        seed = (seed * 1103515245 + 12345) & 0x7FFFFFFF
        samples[index] = int((seed / 0x7FFFFFFF - 0.5) * 8000)
    return samples


def off_beat_hats(bpm: float, offset: float, seconds: float) -> array:
    """A soft kick over a held bass note on every beat and a loud, sharp hat halfway to the next."""
    rate = beats.RATE
    samples = array("h", bytes(4 * int(seconds * rate)))
    period = 60 / bpm
    for frame in range(len(samples) // 2):
        kick = (frame / rate - offset) % period
        hat = (frame / rate - offset - period / 2) % period
        low = 0.1 * math.sin(2 * math.pi * 55 * frame / rate)
        low += 0.5 * math.exp(-kick * 15) * math.sin(2 * math.pi * 55 * kick)
        high = 0.9 * math.exp(-hat * 60) * math.sin(2 * math.pi * 1500 * hat)
        samples[2 * frame] = int(low * 20000)
        samples[2 * frame + 1] = int(high * 20000)
    return samples


def test_a_set_s_first_beat_is_the_kick_and_not_the_louder_hat_between():
    """Half a beat late, the Heinzels would land between the kicks all album long."""
    bpm, offset = 129.0, 0.05
    period = 60 / bpm
    samples = off_beat_hats(bpm, offset, 40)
    envelope = beats.onsets(samples)

    def away(measured: float, wanted: float) -> float:
        error = (measured - wanted) % period
        return min(error, period - error)

    # The sharpest onset alone is the hat: this is what the kick has to win against.
    _, strongest = beats._fold(envelope, beats.FPS * period)
    assert away(strongest / beats.FPS, offset + period / 2) < 0.03
    grid = beats.kick_phase(samples, envelope, bpm)
    assert grid.bpm == bpm
    assert away(grid.offset, offset) < 0.03
    assert beats.kick_phase(array("h", bytes(4 * beats.RATE)), [0.0] * beats.FPS, bpm).confidence == 0


def test_the_set_s_album_keeps_one_tempo_and_starts_every_track_on_a_beat():
    catalog = json.loads((ROOT / "desktop/src/album-catalog.json").read_text(encoding="utf-8"))
    albums = {album["id"]: album["tracks"] for album in catalog["albums"]}
    for name, tempo in beats.SET_TEMPO.items():
        for track in albums[name]:
            assert track["beat"]["bpm"] == tempo, track["id"]
            # The tracks are cut from the set on a beat, so the first one is at their very start.
            assert track["beat"]["offsetSeconds"] < 0.02, track["id"]


def test_every_track_of_every_album_has_an_id_of_its_own():
    """The beats, the artwork and the links are kept by track id, whichever album it is on."""
    catalog = json.loads((ROOT / "desktop/src/album-catalog.json").read_text(encoding="utf-8"))
    ids = [track["id"] for album in catalog["albums"] for track in album["tracks"]]
    assert len(ids) == len(set(ids)) == 37 + 14


def test_tempo_prefers_the_octave_nearest_a_walking_pace():
    """Autocorrelation also peaks at half and double the tempo; the prior around 120 BPM picks the felt one."""
    grid = beats.measure(beats.onsets(clicks(110, 0.1, 40)))
    assert grid.bpm == pytest.approx(110, abs=0.25)


def test_silence_has_no_grid():
    grid = beats.measure(beats.onsets(array("h", bytes(4 * beats.RATE * 10))))
    assert grid.confidence == 0
    assert beats.entry(grid) is None


def test_entry_rounds_and_omits_unconfident_grids():
    assert beats.entry(beats.Grid(bpm=91.23456, offset=0.123456, confidence=beats.CONFIDENT + 1)) == {
        "bpm": 91.235,
        "offsetSeconds": 0.1235,
    }
    assert beats.entry(beats.Grid(bpm=91, offset=0.1, confidence=beats.CONFIDENT - 0.01)) is None


def test_the_web_copy_is_the_catalog_s_beat_grid():
    """The sidebar reads the web copy; the desktop catalog is the source. `album_beats.py --write` keeps them equal."""
    catalog = json.loads((ROOT / "desktop/src/album-catalog.json").read_text(encoding="utf-8"))
    web = json.loads((ROOT / "web/src/sound/album-beats.json").read_text(encoding="utf-8"))
    assert web == beats.web_copy(catalog)
    ids = {track["id"] for album in catalog["albums"] for track in album["tracks"]}
    assert set(web["tracks"]) <= ids
    for grid in web["tracks"].values():
        assert 40 <= grid["bpm"] <= 220
        assert 0 <= grid["offsetSeconds"] < 60 / grid["bpm"]


def test_media_url_only_for_content_addressed_keys():
    media = {"key": "/media/sha256/" + "a" * 64 + ".mp4", "sha256": "a" * 64}
    assert beats.media_url(media) == "https://latent-heinzels.heinzel.team/media/sha256/" + "a" * 64 + ".mp4"
    with pytest.raises(ValueError, match="content-addressed"):
        beats.media_url({"key": "/elsewhere.mp4", "sha256": "a" * 64})
