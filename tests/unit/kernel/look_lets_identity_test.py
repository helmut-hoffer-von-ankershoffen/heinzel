"""The theme, soundscape, signal and view lets moved out of the kernel keep their identity and patch points."""

import importlib.util
import pickle
import sys
from datetime import timedelta
from pathlib import Path
from types import ModuleType

import pytest

from heinzel.kernel.look import _soundscapes, _theme_signals, _theme_svg, _themes, _views
from heinzel.services.look import _soundscape_let, _theme_let, _view_let
from heinzel.spec import _look_lets

pytestmark = pytest.mark.unit

MOVED = [
    (_themes, "ThemeLet", _theme_let, "heinzel.kernel._themes"),
    (_soundscapes, "SoundscapeLet", _soundscape_let, "heinzel.kernel._soundscapes"),
    (_theme_signals, "SignalLet", _look_lets, "heinzel.kernel._theme_signals"),
    (_views, "ViewLet", _view_let, "heinzel.kernel._views"),
]
STREAM = {"name": "fm", "title": "FM", "kind": "stream", "stream": {"provider": "youtube", "video": "tRsQsTMvPNg"}}
LOGO = b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1 1"><rect width="1" height="1"/></svg>'


@pytest.mark.parametrize(("facade", "name", "leaf", "flat"), MOVED, ids=[name for _, name, _, _ in MOVED])
def test_a_moved_let_keeps_its_published_path_and_pickles_to_one_class(
    facade: ModuleType, name: str, leaf: ModuleType, flat: str
) -> None:
    held = getattr(facade, name)
    assert held is getattr(leaf, name)
    assert (held.__module__, held.__qualname__) == (facade.__name__, name)
    assert pickle.loads(pickle.dumps(held)) is held  # noqa: S301 - generated in this test
    assert flat.rpartition(".")[2] == facade.__name__.rpartition(".")[2]


@pytest.mark.parametrize(
    ("facade", "name"),
    [
        (_themes, "read_regular_file"),
        (_soundscapes, "read_regular_file"),
        (_views, "read_bundle_file"),
        (_theme_svg, "svg_problem"),
    ],
)
def test_a_moved_reader_keeps_its_published_path(facade: ModuleType, name: str) -> None:
    function = getattr(facade, name)
    assert function.__module__ == facade.__name__
    assert pickle.loads(pickle.dumps(function)) is function  # noqa: S301 - generated in this test


def _fresh(leaf: ModuleType) -> ModuleType:
    spec = importlib.util.spec_from_file_location(f"look_let_handover_{leaf.__name__}", leaf.__file__)
    assert spec is not None
    assert spec.loader is not None
    loaded = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(loaded)
    return loaded


@pytest.mark.parametrize("pre_054", [False, True], ids=["nested", "pre-0.9.54"])
@pytest.mark.parametrize(("facade", "name", "leaf", "flat"), MOVED, ids=[name for _, name, _, _ in MOVED])
def test_a_leaf_loaded_after_a_swap_reuses_the_resident_let(  # noqa: PLR0913, PLR0917 - the case and its fixtures
    facade: ModuleType, name: str, leaf: ModuleType, flat: str, pre_054: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A process holding the let at its published path (or the flat one through 0.9.53) keeps that class."""
    if pre_054:
        monkeypatch.delitem(sys.modules, facade.__name__)
        monkeypatch.setitem(sys.modules, flat, facade)
    assert getattr(_fresh(leaf), name) is getattr(facade, name)


def test_patching_the_published_paths_reaches_the_moved_lets(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    signal = _theme_signals.SignalLet
    with pytest.raises(ValueError, match="1m to 1d"):
        signal(name="weather", func=print, every=timedelta(days=2))
    monkeypatch.setattr(_theme_signals, "MAX_EVERY", timedelta(days=3))
    assert signal(name="weather", func=print, every=timedelta(days=2)).every == timedelta(days=2)

    absent = tmp_path / "absent"
    view = _views.ViewLet(name="inspector", directory=absent, source="read", title="A title", fallback="Use the CLI.")
    assert view.title == "A title"
    monkeypatch.setattr(_views, "MAX_TEXT", 4)
    with pytest.raises(ValueError, match="bounded, printable"):
        _views.ViewLet(name="inspector", directory=absent, source="read", title="A title", fallback="Use the CLI.")

    sound = _soundscapes.Soundscape.model_validate(STREAM)
    assert _soundscapes.SoundscapeLet(name="fm", soundscape=sound).name == "fm"
    monkeypatch.setattr(_soundscapes, "OFF", "fm")
    with pytest.raises(ValueError, match="that is no sound"):
        _soundscapes.SoundscapeLet(name="fm", soundscape=sound)

    theme = _themes.Theme.model_validate(_themes.DEFAULT_THEME.model_dump() | {"name": "acme", "title": "Acme"})
    assert _themes.ThemeLet(name="acme", theme=theme).name == "acme"
    monkeypatch.setattr(_themes, "DEFAULT", "acme")
    with pytest.raises(ValueError, match="built-in one"):
        _themes.ThemeLet(name="acme", theme=theme)

    assert _theme_svg.svg_problem(LOGO) is None
    monkeypatch.setattr(_theme_svg, "MAX_LOGO_BYTES", 8)
    assert _theme_svg.svg_problem(LOGO) is not None

    monkeypatch.setattr(_themes, "_read_regular", lambda *_args: b"patched")
    assert _themes.read_regular_file(tmp_path, 1, "here") == b"patched"


def test_undoing_the_patches_restores_the_leaves() -> None:
    assert vars(_look_lets)["MAX_EVERY"] == timedelta(days=1)
    assert vars(_view_let)["MAX_TEXT"] == _views.MAX_TEXT
    assert vars(_soundscape_let)["OFF"] == _soundscapes.OFF
    assert vars(_theme_let)["DEFAULT"] == _themes.DEFAULT
    assert _theme_svg.svg_problem(LOGO) is None
