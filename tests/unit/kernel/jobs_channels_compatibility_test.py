"""Jobs and channel seams retain historical identities and observable behavior."""

import importlib.util
import pickle
import sys
from contextvars import ContextVar
from datetime import timedelta
from pathlib import Path
from types import ModuleType

import pytest
from pydantic import ValidationError

from heinzel.kernel import _channels, _jobs
from heinzel.services.core import _jobs as job_service
from heinzel.spec import _channels as channel_spec

pytestmark = pytest.mark.unit


def test_channel_paths_share_identity_and_pickle() -> None:
    assert _channels is channel_spec
    notice = _channels.ChannelNotice(key="k", helper="Mira", title="Hi", body="Hello", route="/")
    assert pickle.loads(pickle.dumps(notice)) == notice  # noqa: S301 - test-owned value
    assert type(notice).__module__ == "heinzel.kernel._channels"


@pytest.mark.parametrize("values", [{"key": ""}, {"extra": True}, {"title": "x" * 121}])
def test_channel_validation_errors_match(values: dict[str, object]) -> None:
    payload = {"key": "k", "helper": "Mira", "title": "Hi", "body": "Hello", "route": "/"} | values
    with pytest.raises(ValidationError) as legacy:
        _channels.ChannelNotice.model_validate(payload)
    with pytest.raises(ValidationError) as moved:
        channel_spec.ChannelNotice.model_validate(payload)
    assert moved.value.errors() == legacy.value.errors()


def test_job_cadence_patch_and_exception_restoration(monkeypatch: pytest.MonkeyPatch) -> None:
    cadence = ContextVar("isolated_cadence", default=None)
    monkeypatch.setattr(_jobs, "_tick_interval", cadence)
    assert _jobs.tick_interval is job_service.tick_interval
    assert _jobs.using_tick_interval is job_service.using_tick_interval

    def failing_job() -> None:
        with job_service.using_tick_interval(timedelta(seconds=2)):
            assert _jobs.tick_interval() == timedelta(seconds=2)
            message = "fixture"
            raise ValueError(message)

    with _jobs.using_tick_interval(timedelta(seconds=10)):
        with pytest.raises(ValueError, match="fixture"):
            failing_job()
        assert job_service.tick_interval() == timedelta(seconds=10)
    assert cadence.get() is None
    assert _jobs.CompiledJobs().jobs == ()


def test_partial_resident_base_is_adopted_before_channel_models(monkeypatch: pytest.MonkeyPatch) -> None:
    resident = ModuleType("heinzel.kernel._channels")
    resident._Message = _channels._Message
    monkeypatch.setitem(sys.modules, resident.__name__, resident)
    path = Path(channel_spec.__file__)
    spec = importlib.util.spec_from_file_location("_channel_handover_fixture", path)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, spec.name, module)
    spec.loader.exec_module(module)
    assert module.ChannelNotice.__bases__ == (resident._Message,)
    assert module.ChannelReceipt(channel="fixture", status="queued").reference is None


def test_complete_resident_channel_module_is_retained(monkeypatch: pytest.MonkeyPatch) -> None:
    spec = importlib.util.spec_from_file_location("_channel_resident_fixture", channel_spec.__file__)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, spec.name, module)
    spec.loader.exec_module(module)
    assert sys.modules[spec.name] is _channels
