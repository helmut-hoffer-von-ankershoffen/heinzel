"""Mounted Settings on a phone: a stored value the list doesn't offer is shown, kept and never overwritten (hlhg)."""

import json
import os
import tomllib
from pathlib import Path

import pytest

from heinzel import Config, Kernel, Module, ModuleRecord, Settings
from heinzel.kernel import Origin, discover
from tests.e2e.connector_bindings_test import isolated, mounted

pytestmark = pytest.mark.e2e


def with_layer(settings: Settings, home: Path) -> Kernel:
    """The built-in modules and one installed company layer, `acme`, from its own plugin."""
    records = discover(plugins=False)[0]
    acme = Module("acme", "Test-only company layer.")
    acme.layer()
    records.append(
        ModuleRecord(
            qualname="acme", module=acme, origin=Origin(distribution="heinzel-acme", version="1.0.0", builtin=False)
        )
    )
    return Kernel(settings, records, config=Config.load(home))


@pytest.mark.timeout(600)
@pytest.mark.parametrize("engine", ["chromium", "webkit"])
def test_a_stored_layer_that_is_not_installed_stays_shown_and_saved(tmp_path, monkeypatch, engine):
    settings = isolated(tmp_path, monkeypatch)
    file = Path(os.environ["HZ_CONFIG_HOME"]) / "config.toml"
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_text('[hz]\nexpert = true\n\n[team]\nlayer = "gone-layer"\n', encoding="utf-8")

    stdout = mounted(tmp_path, monkeypatch, with_layer(settings, tmp_path / "home"), "settings-unlisted.mjs", engine)

    shown = json.loads(stdout.strip().splitlines()[-1])
    assert shown["before"]["value"] == shown["after"]["value"] == "gone-layer"
    saved = tomllib.loads(file.read_text(encoding="utf-8"))
    assert saved["team"] == {"layer": "gone-layer", "short_name": "PX"}
