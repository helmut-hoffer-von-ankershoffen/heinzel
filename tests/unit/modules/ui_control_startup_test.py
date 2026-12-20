"""Absent runtime records avoid building a validator; present records retain strict validation."""

from types import SimpleNamespace

import pytest
from pydantic import TypeAdapter, ValidationError

from heinzel.kernel import private_write
from heinzel.modules.system.lifecycle import _service

pytestmark = pytest.mark.unit


def test_missing_runtime_does_not_construct_a_json_validator(tmp_path, monkeypatch):
    service = SimpleNamespace(runtime=tmp_path / "runtime.json")

    def unexpected(*args, **kwargs):
        pytest.fail("A runtime probe constructed another JSON validator")

    with monkeypatch.context() as missing:
        missing.setattr(TypeAdapter, "__init__", unexpected)
        with pytest.raises(FileNotFoundError):
            _service.WebService._control(service, {}, 123, "status")

    # The first present file may load the shared adapter lazily. Subsequent
    # probes must apply the same validation without rebuilding the schema.
    private_write(service.runtime, "[]")
    with pytest.raises(ValidationError):
        _service.WebService._control(service, {}, 123, "status")
    monkeypatch.setattr(TypeAdapter, "__init__", unexpected)
    with pytest.raises(ValidationError):
        _service.WebService._control(service, {}, 123, "status")


@pytest.mark.parametrize("content", ["not-json", "[]", "{}"])
def test_present_invalid_runtime_still_fails_before_contacting_control(tmp_path, monkeypatch, content):
    path = tmp_path / "runtime.json"
    private_write(path, content)

    def refused(*args):
        pytest.fail("Invalid runtime reached its control socket")

    monkeypatch.setattr(_service.PrivateControl, "request", refused)
    with pytest.raises((ValueError, _service.HeinzelError)):
        _service.WebService._control(SimpleNamespace(runtime=path), {}, 123, "status")
