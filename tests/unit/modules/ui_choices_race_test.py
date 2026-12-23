"""Two choices saved at the same instant are both kept: each reads the table inside the lock, not before it."""

import threading
import time
from collections.abc import Callable
from typing import Any

import pytest

from heinzel import Config, MetricWidget, Module, WidgetView, WidgetViews
from heinzel.modules.system.ui import UiService
from heinzel.modules.system.ui._service import SECTION, UiSettings
from heinzel.testing import scaled

pytestmark = pytest.mark.unit


def sample() -> Module:
    module = Module("sampled", "Sampled.")

    @module.operation
    def value() -> int:
        """The value."""
        return 42

    @module.widget(source="value")
    def first(number: int) -> MetricWidget:
        return MetricWidget(label="First", value=str(number))

    @module.widget(source="value")
    def second(number: int) -> MetricWidget:
        return MetricWidget(label="Second", value=str(number))

    @module.widget(source="value", name="views")
    def views(number: int) -> WidgetViews:
        one = WidgetView(id="one", label="One", widget=MetricWidget(label="One", value=str(number)))
        two = WidgetView(id="two", label="Two", widget=MetricWidget(label="Two", value=str(number)))
        return WidgetViews(views=[one, two])

    @module.widget(source="value", name="more")
    def more(number: int) -> WidgetViews:
        one = WidgetView(id="one", label="One", widget=MetricWidget(label="One", value=str(number)))
        two = WidgetView(id="two", label="Two", widget=MetricWidget(label="Two", value=str(number)))
        return WidgetViews(views=[one, two])

    return module


def _slowly(service: UiService) -> None:
    """Each write takes a moment after it was decided, so a second reader that did not wait sees the old table."""
    real: Callable[..., Any] = service._editor.write

    def write(key: str, value: object, scope: str = "user") -> object:
        time.sleep(scaled(0.3))
        return real(key, value, scope)

    service._editor.write = write  # type: ignore[method-assign]


def _both(first: Callable[[], object], second: Callable[[], object]) -> None:
    threads = [threading.Thread(target=first), threading.Thread(target=second)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()


def test_two_cards_hidden_at_once_are_both_hidden(make_kernel):
    kernel = make_kernel(builtins=True, sampled=sample())
    service = kernel.resolve(UiService)
    _slowly(service)
    _both(
        lambda: service.show("sampled:first", None, shown=False),
        lambda: service.show("sampled:second", None, shown=False),
    )
    chosen = service.chosen()
    assert chosen.get("sampled:first")
    assert chosen.get("sampled:second")
    assert not any(chosen["sampled:first"].values())
    assert not any(chosen["sampled:second"].values())


def test_two_views_chosen_at_once_are_both_chosen(make_kernel):
    kernel = make_kernel(builtins=True, sampled=sample())
    service = kernel.resolve(UiService)
    _slowly(service)
    _both(lambda: service.select("sampled:views", "two"), lambda: service.select("sampled:more", "two"))
    assert dict(Config.load().settings(UiSettings, SECTION).views) == {"sampled:views": "two", "sampled:more": "two"}
