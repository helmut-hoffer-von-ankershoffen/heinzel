"""A published process that imports `heinzel.kernel._claude_code` fresh after a wheel swap defines no class again.

The published 0.9.66 chat bridge and access test import the kernel path inside functions, so after `hz system update`
the new file loads beneath the modules the old process holds. The code moved to `services.core._claude_code`; the
kernel path stays a facade. A first attempt loaded `spec._errors` and the process runner a second time there and
raised a `HeinzelError` the old process did not catch. The subprocess below holds the old kernel packages and the old
error and process modules, as recorded in each published manifest, then makes the published lazy imports.
"""

import gzip
import json
import subprocess
import sys
from pathlib import Path

import pytest

from heinzel.testing import scaled

pytestmark = pytest.mark.unit

REPO = Path(__file__).resolve().parents[3]
MANIFESTS = REPO / "tests/fixtures/published_resident"
DEFINING = ("0.9.66",)  # the oldest release users update from (ADR 0180)
HELD = ("heinzel.kernel._errors", "heinzel.kernel._bounded_process")
# The process module is held under its moved home's name, so the manifest lists its classes as resident names only.
ALIASED = {"heinzel.kernel._bounded_process": ("ProcessOutcome", "_Capture")}

_PROBE = """
import importlib, json, sys, types
source, held = sys.argv[1], json.loads(sys.argv[2])
for name in ("heinzel", "heinzel.kernel"):
    package = types.ModuleType(name)
    package.__path__ = [source + "/" + name.replace(".", "/")]
    sys.modules[name] = package
for name, classes in held.items():
    module = types.ModuleType(name)
    for cls in classes:
        base = module.__dict__.get("HeinzelError", Exception)
        setattr(module, cls, type(cls, (base,), {"__module__": name}))
    sys.modules[name] = module
before = set(sys.modules)
lazy = json.loads(sys.argv[3])
loaded = importlib.import_module("heinzel.kernel._claude_code")
missing = [name for name in lazy if not hasattr(loaded, name)]
errors = sys.modules["heinzel.kernel._errors"]
try:
    loaded.require_no_model_override(["--model", "opus"])
except Exception as error:
    raised = [type(error).__module__, isinstance(error, errors.HeinzelError)]
print(json.dumps({
    "fresh": sorted(name for name in set(sys.modules) - before if name.startswith("heinzel")),
    "missing": missing,
    "raised": raised,
    "denied_module": loaded.SubscriptionDeniedError.__module__,
    "same_errors": loaded.HeinzelError is errors.HeinzelError,
}))
"""


def _manifest(version: str) -> tuple[dict[str, list[str]], list[str], set[str]]:
    held: dict[str, list[str]] = {}
    lazy: list[str] = []
    resident: set[str] = set()
    for line in gzip.decompress((MANIFESTS / f"{version}.txt.gz").read_bytes()).decode().splitlines()[1:]:
        kind, *rest = line.split(" ")
        if kind == "define":
            if rest[0] in HELD:
                held[rest[0]] = sorted(rest[1:], key=lambda name: name != "HeinzelError")
        elif kind == "resident":
            resident.add(rest[0])
            if rest[0] in ALIASED:
                held.setdefault(rest[0], sorted(set(rest[1:]).intersection(ALIASED[rest[0]])))
        elif kind == "lazy" and rest[1] == "heinzel.kernel._claude_code":
            lazy += rest[2].split(",")
    return held, lazy, resident


@pytest.mark.parametrize("version", DEFINING)
def test_a_published_process_loads_the_moved_module_beneath_the_errors_it_holds(version: str) -> None:
    held, lazy, resident = _manifest(version)
    assert set(held) == set(HELD), "the manifest no longer records the held modules"
    result = subprocess.run(
        [sys.executable, "-I", "-c", _PROBE, str(REPO / "src"), json.dumps(held), json.dumps(lazy)],
        capture_output=True,
        text=True,
        check=True,
        timeout=scaled(30),
    )
    probe = json.loads(result.stdout)
    assert probe["missing"] == []
    assert probe["same_errors"] is True
    assert probe["raised"] == ["heinzel.kernel._claude_code", True]
    assert probe["denied_module"] == "heinzel.kernel._claude_code"
    # In this bare probe the facade, its moved home and their helpers load fresh.
    assert probe["fresh"] == [
        "heinzel.kernel._claude_code",
        "heinzel.services",
        "heinzel.services.core",
        "heinzel.services.core._claude_code",
        "heinzel.spec",
        "heinzel.spec._published",
    ]
    # The release holds the helpers already: in its process only the facade and its moved home load fresh.
    assert set(probe["fresh"]) - resident == {"heinzel.kernel._claude_code", "heinzel.services.core._claude_code"}
