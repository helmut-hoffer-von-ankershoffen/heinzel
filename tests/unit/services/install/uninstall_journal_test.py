"""Captured journal facts retain their wire representation without host access."""

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from heinzel.services.install._uninstall_journal import integration_records

pytestmark = pytest.mark.unit


def integration(content=b"definition\n"):
    return SimpleNamespace(
        name="example",
        prefix=Path("/tool"),
        platform="linux",
        unit=Path("/unit"),
        program=Path("/tool/bin/hz"),
        arguments=("hz", "start"),
        environment={"Z": "last", "A": "first"},
        directory=Path("/state"),
        locks=(Path("/lock-b"), Path("/lock-a")),
        files=(SimpleNamespace(path=Path("/unit"), identity=(1, 2, 3), content=content),),
    )


def test_record_retains_exact_json_bytes_and_input_order():
    item = integration()
    records = integration_records((item,))
    assert json.dumps(records).encode() == (
        b'[{"name": "example", "prefix": "/tool", "platform": "linux", '
        b'"unit": "/unit", "program": "/tool/bin/hz", "arguments": ["hz", "start"], '
        b'"environment": {"Z": "last", "A": "first"}, "directory": "/state", '
        b'"locks": ["/lock-b", "/lock-a"], "files": [{"path": "/unit", '
        b'"identity": [1, 2, 3], "content": "definition\\n"}]}]'
    )
    assert records[0]["environment"] is item.environment
    assert item.files[0].content == b"definition\n"


def test_empty_inventory_remains_empty():
    assert integration_records(()) == []


def test_non_utf8_capture_is_refused():
    with pytest.raises(UnicodeDecodeError):
        integration_records((integration(b"\xff"),))
