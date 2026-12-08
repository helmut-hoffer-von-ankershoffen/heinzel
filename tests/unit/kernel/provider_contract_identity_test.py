"""Provider declarations retain their historical public ABI and registrations."""

import importlib.util
import pickle
import runpy
import sys
from typing import get_origin, get_type_hints

import pytest
from pydantic import BaseModel, ValidationError

import heinzel
from heinzel.kernel import _protocols as facade
from heinzel.kernel.ai import _capabilities as capabilities
from heinzel.spec import _calendar, _chat, _contacts, _mail, _meetings

pytestmark = pytest.mark.unit

LEAVES = (_contacts, _calendar, _chat, _mail, _meetings)
PROVIDERS = {"calendar": "Calendar", "chat": "Chat", "directory": "Directory", "mail": "Mail", "meetings": "Meetings"}


@pytest.mark.parametrize("leaf", LEAVES)
def test_public_identity_schema_pickle_and_runtime_annotations(leaf):
    for name in leaf.__all__:
        contract = getattr(leaf, name)
        assert getattr(facade, name) is contract
        assert getattr(heinzel, name) is contract
        if not isinstance(contract, type):  # a limit such as `SELF_OPTIONS`, a type alias or a function
            assert isinstance(contract, int) or callable(contract) or get_origin(contract) is not None, name
            continue
        assert contract.__module__ == facade.__name__
        assert contract.__qualname__ == name
        assert pickle.loads(pickle.dumps(contract)) is contract  # noqa: S301 - our own public classes
        if issubclass(contract, BaseModel):
            assert contract.model_json_schema() == getattr(facade, name).model_json_schema()
        for member in vars(contract).values():
            if callable(member) and hasattr(member, "__annotations__"):
                get_type_hints(member)
    for capability, name in PROVIDERS.items():
        assert capabilities.CAPABILITIES[capability].protocol is getattr(facade, name)


@pytest.mark.parametrize("leaf", LEAVES)
def test_fresh_leaf_reuses_historical_resident_before_building_dependents(leaf, monkeypatch):
    monkeypatch.delitem(sys.modules, facade.__name__)
    spec = importlib.util.spec_from_file_location(facade.__name__, leaf.__file__)
    assert spec is not None
    assert spec.loader is not None
    resident = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(resident)
    for name, value in vars(facade).items():
        if name not in vars(resident):
            setattr(resident, name, value)
    monkeypatch.setitem(sys.modules, facade.__name__, resident)
    fresh = runpy.run_path(leaf.__file__)
    for name in leaf.__all__:
        if isinstance(fresh[name], int):  # a limit: equal at every path, no identity
            assert fresh[name] == getattr(resident, name)
        elif not isinstance(fresh[name], type):  # an alias or a function is rebuilt at each path, no identity
            assert callable(fresh[name]) or get_origin(fresh[name]) is not None
        else:
            assert fresh[name] is getattr(resident, name)
    registered = runpy.run_path(capabilities.__file__)["CAPABILITIES"]
    for capability, name in PROVIDERS.items():
        assert registered[capability].protocol is getattr(resident, name)


def test_input_validation_keeps_mutable_historical_bindings(monkeypatch):
    monkeypatch.setattr(facade, "MAX_TITLE", 3)
    with pytest.raises(ValidationError):
        _calendar.EventChange(title="long")
    with pytest.raises(ValidationError):
        _mail.MailDraft(to=["ada@example.com"], subject="long", text="hello")
    monkeypatch.setattr(facade, "plain_addresses", lambda values, what: ["bea@example.com"])
    assert _calendar.EventChange(attendees=["ignored"]).attendees == ["bea@example.com"]
    assert _mail.MailDraft(to=["ignored"], subject="Hi", text="hello").to == ["bea@example.com"]


def test_historical_validation_and_nested_models():
    with pytest.raises(ValidationError):
        _calendar.EventChange()
    with pytest.raises(ValidationError):
        _mail.MailDraft(to=["bad"], subject="Hi", text="hello")
    with pytest.raises(ValueError, match="twice"):
        _mail.MailQuery.parse("label:inbox label:sent")
    with pytest.raises(ValidationError):
        _contacts.Relation(who={}, guess=True)
    with pytest.raises(ValidationError):
        _chat.SelfAnswer(timed_out=True, text="answer")
    with pytest.raises(ValidationError):
        _meetings.TranscriptSegment(offset_seconds=-1, text="hello")
    assert get_type_hints(_calendar.Calendar.create_event)["event"] is _calendar.EventDraft
    assert get_type_hints(_mail.Mail.create_draft)["draft"] is _mail.MailDraft
    assert _calendar.FreeBusy(who={}).who.__class__ is _contacts.Participant
