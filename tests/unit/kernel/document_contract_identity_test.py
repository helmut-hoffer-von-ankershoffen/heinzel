"""Document contracts preserve public identity and resident consumer registrations."""

import importlib.util
import pickle
import runpy
import sys
from typing import get_args, get_type_hints

import pytest
from pydantic import ValidationError

import heinzel
from heinzel.kernel import _protocols as facade
from heinzel.kernel.ai import _capabilities as capabilities
from heinzel.modules import document
from heinzel.spec import _documents as declarations

pytestmark = pytest.mark.unit


def test_public_contracts_and_registered_consumers_share_identity():
    for name in declarations.__all__:
        cls = getattr(declarations, name)
        assert getattr(facade, name) is cls
        assert getattr(heinzel, name) is cls
        assert cls.__module__ == facade.__name__
        assert cls.__qualname__ == name
        assert pickle.loads(pickle.dumps(cls)) is cls  # noqa: S301 - our own class references
    assert capabilities.CAPABILITIES["tracker"].protocol is declarations.Tracker
    assert capabilities.CAPABILITIES["documents"].protocol is declarations.Documents
    assert get_type_hints(document.read)["documents"] is declarations.Documents
    assert get_type_hints(document.read)["return"] is declarations.Document
    assert get_args(document.DocumentSearch.model_fields["hits"].annotation) == (declarations.DocumentHit,)
    assert get_type_hints(declarations.Tracker.attach)["return"] is declarations.Attachment


def test_resident_generation_is_used_by_fresh_consumer_registrations(monkeypatch):
    # Independently construct a generation at the historical path before loading the new owner.
    monkeypatch.delitem(sys.modules, facade.__name__)
    spec = importlib.util.spec_from_file_location(facade.__name__, declarations.__file__)
    assert spec is not None
    assert spec.loader is not None
    resident = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(resident)
    for name, value in vars(facade).items():
        if name not in vars(resident):
            setattr(resident, name, value)
    monkeypatch.setitem(sys.modules, facade.__name__, resident)
    fresh = runpy.run_path(declarations.__file__)
    for name in declarations.__all__:
        assert fresh[name] is getattr(resident, name)
    registered = runpy.run_path(capabilities.__file__)["CAPABILITIES"]
    assert registered["tracker"].protocol is fresh["Tracker"]
    assert registered["documents"].protocol is fresh["Documents"]
    assert get_args(fresh["Issue"].model_fields["attachments"].annotation) == (resident.Attachment,)


def test_document_schema_and_validation():
    assert declarations.DocumentHit.model_json_schema() == facade.DocumentHit.model_json_schema()
    with pytest.raises(ValidationError):
        declarations.DocumentHit(ref="x", title="X", updated_at="2026-01-01T00:00:00")
    with pytest.raises(ValidationError):
        declarations.Attachment(name="x", media_type="text/plain", size=-1, ref="x")
    failure = declarations.SourceFailure(source="example", reason="Unavailable")
    gathered = declarations.Gathered([1], [failure])
    assert gathered == [1]
    assert gathered.failures == [failure]
