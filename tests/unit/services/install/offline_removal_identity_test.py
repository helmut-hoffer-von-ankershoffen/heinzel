"""The offline remover, the uninstall journal and the metadata verifier keep paths, identities and seams (K2d)."""

import pickle
import sys
from pathlib import Path
from types import ModuleType

import pytest

import heinzel.kernel
from heinzel.kernel.install import _metadata_verifier as published_verifier
from heinzel.kernel.install import _offline_uv as published_remover
from heinzel.kernel.install import _uninstall_journal as published_journal
from heinzel.services import _resident
from heinzel.services.install import _metadata_verifier as verifier_service
from heinzel.services.install import _offline_remover as remover_service
from heinzel.services.install import _removal_journal as journal_service
from heinzel.services.install import _tool_uninstall

pytestmark = pytest.mark.unit


def test_each_historical_path_is_its_service_module():
    assert published_remover is remover_service
    assert published_journal is journal_service
    assert published_verifier is verifier_service
    assert heinzel.kernel.CoreMetadataVerifier is verifier_service.CoreMetadataVerifier
    assert journal_service.VerifiedUV is remover_service.VerifiedUV
    assert remover_service.HeinzelError is heinzel.kernel.HeinzelError


@pytest.mark.parametrize(
    ("module", "name"),
    [
        ("heinzel.kernel.install._offline_uv", "VerifiedUV"),
        ("heinzel.kernel.install._uninstall_journal", "RemovalCapture"),
        ("heinzel.kernel.install._uninstall_journal", "RemovalJournal"),
        ("heinzel.kernel.install._metadata_verifier", "CoreMetadataVerifier"),
    ],
)
def test_moved_classes_keep_their_published_module_and_pickle_path(module, name):
    cls = getattr(sys.modules[module], name)
    assert (cls.__module__, cls.__qualname__) == (module, name)
    reference = f"c{module}\n{name}\np0\n.".encode()
    assert pickle.dumps(cls, protocol=0) == reference
    assert pickle.loads(reference) is cls  # noqa: S301 - fixed class reference in test


def test_a_verified_remover_round_trips_through_pickle(tmp_path: Path):
    verified = published_remover.VerifiedUV(tmp_path / "uv", "a" * 64, (1, 2, 3))
    assert pickle.loads(pickle.dumps(verified)) == verified  # noqa: S301 - own object


def test_the_unimplemented_verifier_still_refuses():
    with pytest.raises(heinzel.kernel.HeinzelError, match="unavailable"):
        published_verifier.CoreMetadataVerifier()(object())


def test_a_patch_at_the_historical_remover_path_reaches_the_staging_check(monkeypatch, tmp_path: Path):
    seen: list[Path] = []
    monkeypatch.setattr(published_remover, "physical_directory", seen.append)
    directory = tmp_path / "private"
    directory.mkdir()
    remover_service.fsync_directory(directory)
    assert seen == [directory]
    monkeypatch.undo()
    assert remover_service.physical_directory is _tool_uninstall.physical_directory


def test_a_patch_at_the_historical_journal_path_reaches_the_gate_check(monkeypatch, tmp_path: Path):
    seen: list[tuple[Path, bool]] = []

    def private(path: Path, *, create: bool = True) -> None:
        seen.append((path, create))

    monkeypatch.setattr(published_journal, "private_directory", private)
    (tmp_path / "gate").write_text("x")
    with pytest.raises(ValueError, match="compatibility gate"):
        journal_service.RemovalJournal._gate(tmp_path / "gate")
    assert seen == [(tmp_path, False)]


def test_a_fresh_service_module_serves_a_complete_resident_namespace(monkeypatch):
    namespace = {"__name__": "heinzel.services.install._fixture"}
    exec("class Thing:\n    pass\n", namespace)  # noqa: S102 - fixed fixture source
    resident = ModuleType("heinzel.kernel.install._fixture")
    resident.Thing = object()
    monkeypatch.setitem(sys.modules, resident.__name__, resident)
    monkeypatch.setitem(sys.modules, namespace["__name__"], ModuleType(namespace["__name__"]))
    _resident.publish(namespace, resident.__name__)
    assert namespace["Thing"].__module__ == resident.__name__
    assert sys.modules[namespace["__name__"]] is resident


def test_a_partial_resident_is_never_adopted(monkeypatch):
    namespace = {"__name__": "heinzel.services.install._fixture"}
    exec("class Thing:\n    pass\n\ndef other():\n    pass\n", namespace)  # noqa: S102 - fixed fixture source
    fresh = ModuleType(namespace["__name__"])
    partial = ModuleType("heinzel.kernel.install._fixture")
    partial.Thing = object()
    monkeypatch.setitem(sys.modules, partial.__name__, partial)
    monkeypatch.setitem(sys.modules, fresh.__name__, fresh)
    _resident.publish(namespace, partial.__name__)
    assert sys.modules[fresh.__name__] is fresh
