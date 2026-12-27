"""The line to the AI opens while a turn is prepared, and never outlives the turn."""

import asyncio
from types import SimpleNamespace

import pytest

from heinzel import HeinzelError
from heinzel.modules.heinzel import _model_ready
from heinzel.modules.heinzel._model_ready import ready_model
from heinzel.modules.heinzel._stop_now import run_answer

pytestmark = pytest.mark.unit

PLUGIN = SimpleNamespace(source=SimpleNamespace(distribution="heinzel-test"), offer=None)


class Line:
    """A model whose line stays open until its turn ends."""

    def __init__(self, *, broken: bool = False) -> None:
        self.broken, self.said = broken, []

    async def open_line(self) -> None:
        self.said.append("opens")
        if self.broken:
            raise OSError
        try:
            await asyncio.Event().wait()
        finally:
            self.said.append("closes")


async def turn(seconds: float = 5.0) -> object:
    model = await ready_model(PLUGIN, seconds)
    await asyncio.sleep(0)  # what else a turn needs
    return model


def test_the_line_opens_beside_the_turn_and_closes_with_it(monkeypatch):
    line = Line()
    monkeypatch.setattr(_model_ready, "build_model", lambda *_: line)
    assert run_answer(turn()) is line
    assert line.said == ["opens", "closes"]
    assert not _model_ready._OPENING


def test_a_line_that_cannot_be_opened_costs_nothing(monkeypatch, caplog):
    line = Line(broken=True)
    monkeypatch.setattr(_model_ready, "build_model", lambda *_: line)
    assert run_answer(turn()) is line
    assert line.said == ["opens"]
    assert not caplog.records


def test_a_model_without_a_line_is_ready_all_the_same(monkeypatch):
    model = object()
    monkeypatch.setattr(_model_ready, "build_model", lambda *_: model)
    assert run_answer(turn()) is model


def test_a_plugin_that_never_gets_done_is_named(monkeypatch):
    held = asyncio.Event()

    async def never(*_args: object) -> None:
        await held.wait()

    monkeypatch.setattr(asyncio, "to_thread", never)
    with pytest.raises(HeinzelError, match=r"heinzel-test took longer than 0\.01s"):
        run_answer(turn(0.01))
