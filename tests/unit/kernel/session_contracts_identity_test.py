"""The session leaves moved out of the kernel keep one identity beneath a published process (ADR 0045, 0081, 0160).

A 0.9.52 or 0.9.53 process holds the chat gate, presence and their errors and identity in the flat kernel files. After
a wheel swap it loads `heinzel.kernel.session.*` fresh: those facades must hand it the classes it holds, and loading
them must not define `HeinzelError` or `CurrentUser` a second time.
"""

import builtins
import importlib
import pickle
import sys
from types import ModuleType

import pytest

import heinzel.kernel.session
import heinzel.services.session
import heinzel.spec
from heinzel.kernel.session import _chat, _presence, _presence_marks, _self_chat
from heinzel.services.session import _self_chat as self_chat_service
from heinzel.spec import _session_contracts

pytestmark = pytest.mark.unit

CONTRACTS = [(_chat, "ProposedCall", "heinzel.kernel._chat"), (_chat, "ActionGate", "heinzel.kernel._chat")]
CONTRACTS += [(_presence, "Presence", "heinzel.kernel._presence")]
FRESH = (
    "heinzel.kernel.session._chat",
    "heinzel.kernel.session._presence",
    "heinzel.kernel.session._presence_marks",
    "heinzel.services.session._presence_marks",
    "heinzel.spec._session_contracts",
)


@pytest.mark.parametrize(("facade", "name", "flat"), CONTRACTS, ids=[name for _, name, _ in CONTRACTS])
def test_a_contract_keeps_its_published_path_and_pickles_to_one_class(facade: ModuleType, name: str, flat: str) -> None:
    held = getattr(facade, name)
    assert held is getattr(_session_contracts, name)
    assert (held.__module__, held.__qualname__) == (facade.__name__, name)
    assert pickle.loads(pickle.dumps(held)) is held  # noqa: S301 - generated in this test
    assert flat.rpartition(".")[2] == facade.__name__.rpartition(".")[2]


def test_a_proposed_call_pickles_through_the_published_path() -> None:
    call = _chat.ProposedCall(session="s", module="system.config", operation="set", tool="t", command="hz")
    assert pickle.loads(pickle.dumps(call)) == call  # noqa: S301 - generated in this test


def _forget_fresh(monkeypatch: pytest.MonkeyPatch) -> None:
    """Drop the leaves a published 0.9.52 process doesn't hold, restoring them and their package attributes after."""
    for package in (heinzel.kernel.session, heinzel.services.session, heinzel.spec):
        for child, value in tuple(vars(package).items()):
            if isinstance(value, ModuleType) and f"{package.__name__}.{child}" in FRESH:
                monkeypatch.setattr(package, child, value)
    for name in FRESH:
        monkeypatch.delitem(sys.modules, name)


def test_a_pre_054_process_keeps_its_flat_chat_and_presence_classes(monkeypatch: pytest.MonkeyPatch) -> None:
    flat_chat, flat_presence = ModuleType("heinzel.kernel._chat"), ModuleType("heinzel.kernel._presence")
    for module, names in ((flat_chat, ("ProposedCall", "ActionGate")), (flat_presence, ("Presence",))):
        for name in names:
            setattr(module, name, type(name, (), {"__module__": module.__name__}))
        monkeypatch.setitem(sys.modules, module.__name__, module)
    _forget_fresh(monkeypatch)
    chat, presence = importlib.import_module(_chat.__name__), importlib.import_module(_presence.__name__)
    assert chat is not _chat
    assert (chat.ProposedCall, chat.ActionGate) == (flat_chat.ProposedCall, flat_chat.ActionGate)
    assert presence.Presence is flat_presence.Presence
    marks = importlib.import_module(_presence_marks.__name__)
    assert marks.Presence is flat_presence.Presence


def test_loading_the_session_facades_fresh_defines_no_error_or_identity_again(monkeypatch: pytest.MonkeyPatch) -> None:
    """The fresh chain reaches errors and identity only through the kernel paths a published process holds."""
    _forget_fresh(monkeypatch)
    held = ("heinzel.spec._errors", "heinzel.services.core._identity")
    monkeypatch.delitem(sys.modules, held[0])
    monkeypatch.delitem(sys.modules, held[1])
    real_import = builtins.__import__

    def published_import(name: str, *args: object, **kwargs: object) -> object:
        if name in held:
            raise AssertionError(name)
        return real_import(name, *args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(builtins, "__import__", published_import)
    for name in FRESH[:3]:
        importlib.import_module(name)
    monkeypatch.undo()
    assert all(name in sys.modules for name in held)


class _Recorder:
    def __init__(self) -> None:
        self.seen: list[str] = []

    def mark(self, module: str) -> None:
        self.seen.append(module)


class _Kernel:
    """Resolves only what a published process registered, by the types it holds."""

    def __init__(self, registrations: dict[type, object]) -> None:
        self.registrations = registrations

    def provides(self, contract: type) -> bool:
        return contract in self.registrations

    def resolve(self, contract: type) -> object:
        found = self.registrations[contract]
        if isinstance(found, BaseException):
            raise found
        return found


def test_presence_marks_resolve_and_catch_the_published_paths_types(monkeypatch: pytest.MonkeyPatch) -> None:
    """Setting `Presence`, `CurrentUser` or `HeinzelError` on the published path changes what both functions use."""
    resident_presence, resident_user = type("Presence", (), {}), type("CurrentUser", (), {})
    resident_error = type("HeinzelError", (Exception,), {})
    monkeypatch.setattr(_presence_marks, "Presence", resident_presence)
    monkeypatch.setattr(_presence_marks, "CurrentUser", resident_user)
    monkeypatch.setattr(_presence_marks, "HeinzelError", resident_error)
    recorder = _Recorder()
    kernel = _Kernel({resident_presence: recorder, resident_user: resident_error("no caller")})
    _presence_marks.mark_authenticated_presence(kernel, "quiet")  # type: ignore[arg-type]
    _presence_marks.mark_presence(kernel, "graph")  # type: ignore[arg-type]
    assert recorder.seen == ["graph"]

    marked: list[str] = []
    monkeypatch.setattr(_presence_marks, "mark_presence", lambda _kernel, module: marked.append(module))
    user = type("User", (), {"context": lambda _self: type("Context", (), {"authentication": "cli"})()})()
    kernel.registrations[resident_user] = user
    _presence_marks.mark_authenticated_presence(kernel, "human")  # type: ignore[arg-type]
    assert marked == ["human"]


def test_the_self_chat_path_is_the_service_module() -> None:
    assert _self_chat is self_chat_service
    assert _self_chat.SelfChat.__module__ == "heinzel.kernel.session._self_chat"
    assert pickle.loads(pickle.dumps(_self_chat.SelfChat)) is _self_chat.SelfChat  # noqa: S301 - generated in this test
    assert _self_chat.logger.name == "heinzel.kernel.session._self_chat"


def test_a_self_chat_service_loaded_after_a_swap_serves_the_resident_module(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(heinzel.services.session, "_self_chat", self_chat_service)
    monkeypatch.delitem(sys.modules, self_chat_service.__name__)
    assert importlib.import_module(self_chat_service.__name__) is self_chat_service
