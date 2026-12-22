"""Fresh and resident-wheel imports retain one local web contract owner."""

import subprocess
import sys

import pytest

from heinzel.testing import process_hang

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
        [sys.executable, "-c", script, first], check=True, capture_output=True, text=True, timeout=process_hang()
    )
