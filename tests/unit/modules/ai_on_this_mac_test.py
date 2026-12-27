"""How the two models on this Mac are told to a person, and the download the terminal waits for."""

from contextlib import contextmanager
from types import SimpleNamespace

import pytest

from heinzel import HeinzelError, LocalModelNow
from heinzel.modules.ai import _on_this_mac as shown
from heinzel.modules.ai._usage import AiSettings
from heinzel.services.ai import _local_mind as mind_module
from heinzel.services.ai._local_mind import LocalMind
from heinzel.services.ai._local_ways import Way
from heinzel.spec._local_model import LocalModelSource

pytestmark = pytest.mark.unit


def model(stage="absent", **more):
    return LocalModelNow(
        title="Small open model",
        model="Larch 2B",
        good_for="Headings.",
        licence="Apache-2.0",
        page="https://example.com/larch",
        size=2_000_000_000,
        stage=stage,
        **more,
    )


def told(monkeypatch, small, apple):
    monkeypatch.setattr(mind_module, "_THE_ONE", mind_module._shared())

    def way(name, problem):
        return Way(
            name, SimpleNamespace(ask=lambda *_a, **_k: {"problem": problem} if problem else {}, close=lambda: 0)
        )

    small_one = SimpleNamespace(now=lambda: model(small or "ready"))
    kernel = SimpleNamespace(local_model=lambda: LocalModelSource("heinzel-larch", small_one))
    mind = LocalMind(ways=lambda: (way("open", small), way("apple", apple)))
    return shown.on_this_mac(kernel, mind, AiSettings())


def test_apples_line_does_not_contradict_the_model_that_works(monkeypatch):
    now = told(monkeypatch, "", "not-ready")
    assert now.ready
    assert now.says.startswith("The small open model makes")
    assert "Apple's model" in now.apple.says
    assert "rules" not in now.apple.says


def test_nothing_is_said_twice(monkeypatch):
    now = told(monkeypatch, "absent", "switched-off")
    assert "System Settings" in now.says
    assert now.apple.says == ""


class Bar:
    """The terminal's progress, as numbers."""

    def __init__(self):
        self.far = 0.0

    @contextmanager
    def task(self, _name, total):
        self.total = total
        yield self.advance

    def advance(self, more):
        self.far += more


def test_the_terminal_waits_for_the_download_and_shows_how_far_it_is(monkeypatch):
    monkeypatch.setattr(shown, "_LOOK", 0)
    steps = iter([model("checking", got=2_000_000_000), model("ready", got=2_000_000_000)])
    small = SimpleNamespace(fetch=lambda *, metered: model("fetching", got=500_000_000), now=lambda: next(steps))
    bar = Bar()
    assert shown.fetch_and_wait(small, bar).stage == "ready"
    assert (bar.far, bar.total) == (2_000_000_000, 2_000_000_000)


@pytest.mark.parametrize(
    ("now", "why"),
    [(model("failed", problem="It is damaged. Try again."), "damaged"), (model(metered=True), "--metered")],
)
def test_a_download_that_does_not_work_out_says_why(now, why):
    with pytest.raises(HeinzelError, match=why):
        shown.fetch_and_wait(SimpleNamespace(fetch=lambda *, metered: now), Bar())


def test_without_the_plugin_the_command_says_where_to_get_it():
    with pytest.raises(HeinzelError, match="heinzel-on-this-mac"):
        shown.the_open_model(SimpleNamespace(local_model=lambda: None))
