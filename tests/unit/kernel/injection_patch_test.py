"""Historical injection helpers resolve the kernel's patch seam at call time."""

import inspect

import pytest

from heinzel.kernel import _kernel
from heinzel.kernel._services import ServiceContract
from heinzel.kernel.ai._agent_writes import Caller

pytestmark = pytest.mark.unit


@pytest.mark.parametrize(("helper", "result"), [("_service_contract", ServiceContract), ("_is_caller", Caller)])
def test_injection_patch_is_dynamic(monkeypatch, helper, result):
    callback = getattr(_kernel, helper)
    token = object()
    seen = []

    def parse(annotation):
        seen.append(annotation)
        return result

    assert inspect.isfunction(callback)
    assert len(inspect.signature(callback).parameters) == 1
    monkeypatch.setattr(_kernel, "_injected_type", parse)
    assert callback(token)
    assert seen == [token]
    monkeypatch.setattr(_kernel, "_injected_type", lambda annotation: object())
    assert not callback(token)

    def broken(annotation):
        message = "annotation failure"
        raise ValueError(message)

    monkeypatch.setattr(_kernel, "_injected_type", broken)
    with pytest.raises(ValueError, match="annotation failure"):
        callback(token)
