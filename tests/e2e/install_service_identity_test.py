"""Fresh and resident installer identities against the published pre-extraction wheel."""

import hashlib
import json
import subprocess
import sys
import zipfile
from pathlib import Path
from urllib.request import urlopen

import pytest

from heinzel.testing import scaled

pytestmark = pytest.mark.e2e


@pytest.fixture(scope="module")
def published_installer(tmp_path_factory):
    path = tmp_path_factory.mktemp("published-installer") / "heinzel-0.9.57-py3-none-any.whl"
    with urlopen("https://pypi.org/pypi/heinzel/0.9.57/json", timeout=scaled(60)) as response:
        metadata = json.load(response)
    artifact = next(item for item in metadata["urls"] if item["filename"] == path.name)
    assert artifact["url"].startswith("https://files.pythonhosted.org/")
    with urlopen(artifact["url"], timeout=scaled(60)) as response:  # noqa: S310 - publisher URL checked above
        content = response.read(32 * 1024 * 1024)
    assert hashlib.sha256(content).hexdigest() == artifact["digests"]["sha256"]
    path.write_bytes(content)
    return path


@pytest.mark.parametrize("resident", [False, True], ids=["fresh", "resident"])
def test_published_installer_survives_service_import(published_installer, resident, tmp_path):
    with zipfile.ZipFile(published_installer) as wheel:
        wheel.extractall(tmp_path)
    source = Path(__file__).resolve().parents[2] / "src" / "heinzel"
    script = r"""
import importlib
import pickle
import shutil
import sys
from pathlib import Path

old_name = "heinzel.kernel.install._installation_continuity"
new_name = "heinzel.services.install._installation_continuity"
root, source, mode = sys.argv[1:]
if mode == "True":
    sys.path.insert(0, root)
    old = importlib.import_module(old_name)
    assert Path(old.__file__).is_relative_to(root)
    assert new_name not in sys.modules
    # Replace the wheel's on-disk code while the original module and its globals are resident.
    shutil.copytree(source, Path(root) / "heinzel", dirs_exist_ok=True, ignore=shutil.ignore_patterns("__pycache__"))
    importlib.invalidate_caches()
else:
    old = importlib.import_module(old_name)
held = {name: getattr(old, name) for name in ("_stable", "_ChangedError", "_seen", "_settled")}
error_bytes = pickle.dumps(old._ChangedError("before"))
key = Path("/fixture")
old._seen.add(key)
old._settled[key] = ("authority", "a", "b", 0)
new = importlib.import_module(new_name)
assert new is old is importlib.import_module(old_name)
for name, value in held.items():
    assert getattr(new, name) is value
assert key in new._seen and new._settled[key] == ("authority", "a", "b", 0)
assert type(pickle.loads(error_bytes)) is new._ChangedError
assert type(pickle.loads(pickle.dumps(new._ChangedError("after")))) is held["_ChangedError"]
assert pickle.loads(pickle.dumps(new._stable)) is held["_stable"]
calls = []
def snapshot(prefix):
    calls.append(prefix)
    return "a" * 64
old._snapshot = snapshot
old._ATTEMPTS = 2
assert new._stable(key, lambda: "authority", "authority") == "a" * 64
assert calls == [key, key]
new._seen = set()
assert old._seen is new._seen and key not in old._seen
"""
    result = subprocess.run(
        [sys.executable, "-c", script, str(tmp_path), str(source), str(resident)],
        check=False,
        capture_output=True,
        text=True,
        timeout=scaled(30),
    )
    assert result.returncode == 0, result.stderr
