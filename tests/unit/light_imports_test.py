"""Of the packages behind an answer only what is used is loaded; anything unfamiliar loads as Python always does."""

import importlib
import json
import py_compile
import subprocess
import sys
from importlib.metadata import EntryPoint, version
from pathlib import Path

import pytest

from heinzel import _light_imports
from heinzel.kernel import Kernel, Origin, Settings, Status
from heinzel.kernel._source_loading import CaptureCatalog, SealedRuntime
from heinzel.modules.system import doctor

pytestmark = pytest.mark.unit

CLIENT = """
import json, sys
from heinzel._light_imports import load_lightly
load_lightly()
from pydantic_ai import Agent
from pydantic_ai.models.anthropic import AnthropicModel
from pydantic_ai.providers.anthropic import AnthropicProvider
Agent(AnthropicModel("claude-sonnet-5-6", provider=AnthropicProvider(api_key="none")))
types = [name for name in sys.modules if name.startswith("anthropic.types")]
print(json.dumps([len(types), len(sys.modules)]))
"""


def test_a_model_is_built_with_a_part_of_its_packages():
    done = subprocess.run([sys.executable, "-c", CLIENT], capture_output=True, text=True, check=True)
    types, everything = json.loads(done.stdout)
    assert types < 600, "of 2,200; 420 with the versions tried"
    assert everything < 2000, "of 3,400"


@pytest.mark.parametrize("package", sorted(_light_imports.TRIED))
def test_the_releases_hz_is_tested_with_are_named(package):
    """A new release: let the tests run with it, then name it here."""
    distribution, release = _light_imports.TRIED[package]
    assert version(distribution).startswith(f"{release}.")
    assert _light_imports.loaded_whole() == []


@pytest.fixture
def package(tmp_path, monkeypatch):
    """Write the package `lightly`, of which release 1.0 was tried, and import it; say whether its import waited."""
    monkeypatch.setattr(_light_imports, "TRIED", {"lightly": ("lightly", "1.0")})
    _light_imports._loads_lightly.cache_clear()
    monkeypatch.syspath_prepend(str(tmp_path))
    (tmp_path / "lightly_used.py").write_text("VALUE = 7\n")
    (tmp_path / "lightly").mkdir()

    def written(source, installed="1.0.4"):
        (tmp_path / "lightly" / "__init__.py").write_text(source)
        if installed is not None:
            record = tmp_path / f"lightly-{installed}.dist-info"
            record.mkdir()
            (record / "METADATA").write_text(f"Metadata-Version: 2.4\nName: lightly\nVersion: {installed}\n")
        importlib.invalidate_caches()
        return tmp_path / "lightly"

    yield written
    _light_imports._loads_lightly.cache_clear()
    for name in ("lightly", "lightly_used"):
        sys.modules.pop(name, None)


USES = "import lightly_used\ndef use():\n    return lightly_used.VALUE\n"


def _loaded():
    module = importlib.import_module("lightly")
    return module, "lightly_used" not in sys.modules


def test_an_import_waits_until_it_is_used(package):
    package(USES)
    module, waited = _loaded()
    assert waited
    assert module.use() == 7
    assert "lightly_used" in sys.modules


def test_one_inside_try_does_not_wait(package):
    package("try:\n    import lightly_used\nexcept ImportError:\n    pass\n")
    assert not _loaded()[1]


WHOLE = {
    "1.1.0": "lightly 1.1.0 is loaded whole: hz knows 1.0",
    "1.01": "lightly 1.01 is loaded whole: hz knows 1.0",
    None: "lightly of an unknown version is loaded whole: hz knows 1.0",
}


@pytest.mark.parametrize("installed", WHOLE)
def test_another_release_or_none_known_loads_as_always_and_that_is_said(package, installed, caplog):
    caplog.set_level("INFO", logger="heinzel._light_imports")
    package(USES, installed)
    module, waited = _loaded()
    assert not waited
    assert module.use() == 7
    assert caplog.messages == [WHOLE[installed]] == _light_imports.loaded_whole()


def test_a_record_that_cannot_be_read_loads_as_always(package, monkeypatch):
    def unreadable(_name):
        msg = "damaged"
        raise ValueError(msg)

    package(USES)
    monkeypatch.setattr(importlib.metadata, "version", unreadable)
    assert not _loaded()[1]
    assert _light_imports.loaded_whole() == [WHOLE[None]]


def test_the_doctor_says_it_as_a_detail_and_only_then(package, tmp_path):
    kernel = Kernel(
        Settings(state_dir=tmp_path / "state", data_dir=tmp_path / "data", cache_dir=tmp_path / "cache"), []
    )

    def said():
        return [(check.status, check.detail) for check in doctor.core(kernel) if check.name == "ai packages"]

    assert said() == [], "it isn't installed"
    package(USES, "1.1.0")
    assert said() == [(Status.UP, WHOLE["1.1.0"])]


def test_a_file_that_is_not_plain_source_loads_as_always(package):
    folder = package(USES)
    py_compile.compile(str(folder / "__init__.py"), cfile=str(folder / "__init__.pyc"))
    (folder / "__init__.py").unlink()
    module, waited = _loaded()
    assert not waited
    assert module.use() == 7


def test_a_file_that_needs_its_imports_at_once_gets_them_and_that_is_said(package, caplog):
    caplog.set_level("INFO", logger="heinzel._light_imports")
    package("import sys\nimport lightly_used\nif 'lightly_used' not in sys.modules:\n    raise RuntimeError\n" + USES)
    module, waited = _loaded()
    assert not waited
    assert module.use() == 7
    assert caplog.messages == ["lightly is loaded with all its imports: it failed while they waited"]


def test_what_always_fails_fails_as_always_and_a_missing_import_where_it_is_used(package):
    folder = package("raise ImportError('Please install the rest')\n")
    with pytest.raises(ImportError, match="Please install the rest"):
        _loaded()
    assert "lightly" not in sys.modules
    (folder / "__init__.py").write_text("import lightly_missing\ndef use():\n    return lightly_missing.VALUE\n")
    importlib.invalidate_caches()
    module, _waited = _loaded()
    for _ in range(2):
        with pytest.raises(ModuleNotFoundError, match="lightly_missing"):
            module.use()


def test_a_source_bound_plugin_still_asks_its_seal_for_every_import(tmp_path, monkeypatch):
    """With Python's switch for the whole process it did not: the seal's own `__import__` was passed over."""
    _light_imports.load_lightly()
    assert _light_imports._LightFinder in sys.meta_path
    assert sys.get_lazy_imports() == "normal"
    asked = []
    real = SealedRuntime.import_module

    def counted(self, name, *args, **kwargs):
        asked.append(name)
        return real(self, name, *args, **kwargs)

    monkeypatch.setattr(SealedRuntime, "import_module", counted)
    root = tmp_path / "sealed_beside_light"
    root.mkdir()
    (root / "__init__.py").write_text(
        "import json\nfrom heinzel.kernel import Module\nmodule = Module('sealed', 'sealed')\n"
        "def late():\n    import json\n    return json\n"
    )
    monkeypatch.syspath_prepend(str(tmp_path))
    entry = EntryPoint(name="sealed", value=root.name, group="heinzel.modules")
    origin = Origin(distribution="fixture", version="1", builtin=False)
    captured = CaptureCatalog().capture(entry, root, origin, frozenset({"heinzel"}))
    try:
        assert asked == ["json", "heinzel.kernel"]
        assert sys.modules[root.name].late() is json
        assert asked == ["json", "heinzel.kernel", "json"]
        assert Path(sys.modules[root.name].__file__).parent == root
    finally:
        sys.meta_path.remove(captured.finder)
        sys.modules.pop(root.name, None)
