"""Our own plugins the signed channel file names: nothing is asked while nothing is new."""

from datetime import UTC, datetime

import pytest

from heinzel.kernel import PluginRelease
from heinzel.modules.system.updater import _named_plugins

pytestmark = pytest.mark.unit
FOUND = PluginRelease("0.9.18", datetime(2026, 12, 22, tzinfo=UTC))


@pytest.mark.parametrize(
    ("named", "current", "files", "asked", "result"),
    [
        (("0.9.18", "a"), "0.9.18", {"a"}, [], None),
        (("0.9.18", "a"), "0.9.19", {"a"}, [], None),  # installed by hand, newer than what fits
        (("0.9.18", "a"), "0.9.17", {"a", "sdist"}, ["index", "files"], FOUND),
        (("0.9.18", "a"), "0.9.17", {"b"}, ["index", "files"], None),  # another wheel under that version
        (("0.9.17", "a"), "0.9.16", set(), ["index"], FOUND),  # the index is ahead of the file: as without it
        (None, "0.9.17", set(), ["index"], FOUND),  # not named: never "gone"
        (("0.9.18", "a"), "local", set(), ["index"], FOUND),
    ],
)
def test_the_index_is_asked_only_for_news(named, current, files, asked, result):
    calls = []

    def index(name, _timeout):
        calls.append("index")
        return FOUND

    def digests(name, version, _timeout):
        calls.append("files")
        return files, None

    assert _named_plugins.latest(named, "heinzel-clock", current, 1.0, index, digests) == result
    assert calls == asked
