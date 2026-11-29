"""Fresh and resident-wheel imports retain one local web contract owner."""

import subprocess
import sys
from pathlib import Path

import pytest

from heinzel.testing import scaled

pytestmark = pytest.mark.integration


@pytest.mark.parametrize("first", ["heinzel.kernel._local_web", "heinzel.services.core._local_web"])
def test_local_web_import_order(first: str) -> None:
    script = """
import importlib
import sys
first = importlib.import_module(sys.argv[1])
old = importlib.import_module('heinzel.kernel._local_web')
new = importlib.import_module('heinzel.services.core._local_web')
assert first is old is new
assert old.LocalWebRuntime is new.LocalWebRuntime
assert old.PersistentWeb is new.PersistentWeb
assert old.LocalWebRuntime.__module__ == 'heinzel.kernel._local_web'
namespace = {}
exec('from heinzel.kernel._local_web import *', namespace)
assert {key for key in namespace if not key.startswith('_')} == {
    'Callable', 'LocalWebRuntime', 'OwnedWebFacts', 'PersistentWeb', 'RLock', 'dataclass', 'field'
}
"""
    subprocess.run(
        [sys.executable, "-c", script, first], check=True, capture_output=True, text=True, timeout=scaled(10)
    )


@pytest.mark.parametrize("fixture_name", ["local_web_190e.py", "local_web_0914.py"])
def test_old_wheel_resident_values_survive_service_import(fixture_name: str) -> None:
    fixture = Path(__file__).parents[1] / "fixtures" / fixture_name
    script = """
import importlib
import importlib.util
import pickle
import sys
import heinzel.kernel
name = 'heinzel.kernel._local_web'
spec = importlib.util.spec_from_file_location(name, sys.argv[1])
old = importlib.util.module_from_spec(spec)
sys.modules[name] = old
spec.loader.exec_module(old)
heinzel.kernel._local_web = old
sys.modules.pop('heinzel.services.core._local_web', None)
import heinzel.services.core
if hasattr(heinzel.services.core, '_local_web'):
    del heinzel.services.core._local_web
revoked = []
runtime = old.LocalWebRuntime(43210, frozenset({'https://one.example'}), revoked.append)
lock = runtime._origin_lock
historical = {key: value for key, value in vars(old).items() if not key.startswith('_')}
encoded = pickle.dumps(old.LocalWebRuntime)
method = old.LocalWebRuntime.apply_origins
opened = []
persistent = old.PersistentWeb(lambda: opened.append('opened')) if hasattr(old, 'PersistentWeb') else None
new = importlib.import_module('heinzel.services.core._local_web')
assert new is old
assert all(getattr(new, key) is value for key, value in historical.items())
assert pickle.loads(encoded) is type(runtime)
assert new.LocalWebRuntime.apply_origins is method
assert pickle.loads(pickle.dumps(new.PersistentWeb)) is new.PersistentWeb
if persistent is None:
    persistent = new.PersistentWeb(lambda: opened.append('opened'))
assert type(runtime) is new.LocalWebRuntime
assert type(persistent) is new.PersistentWeb
assert runtime._origin_lock is lock
runtime.apply_origins(frozenset({'https://two.example'}))
assert runtime.loaded_origins == frozenset({'https://two.example'})
assert revoked == [frozenset({'https://one.example'})]
assert runtime.port == 43210
persistent.open_local()
assert opened == ['opened']
assert persistent.retire_strays() == ([], [])
namespace = {}
exec('from heinzel.kernel._local_web import *', namespace)
assert namespace['LocalWebRuntime'] is type(runtime)
"""
    subprocess.run(
        [sys.executable, "-c", script, str(fixture)], check=True, capture_output=True, text=True, timeout=scaled(10)
    )
