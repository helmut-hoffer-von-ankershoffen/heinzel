"""A widget card opens its detail page: the one it names, else its module's own page; a view may name its own.

The conformance tests enumerate every registered widget and fail when a widget whose detail page exists gets no Open
button, or when an Open button goes to a page the app does not have (owner report of 2026-12-09, bead mkzdb).
"""

import re
from datetime import timedelta
from pathlib import Path

import pytest

from heinzel import MetricWidget, Module, Navigate, WidgetView, WidgetViews
from heinzel.modules.system.ui import UiService
from heinzel.modules.system.ui._pages import CORE_PAGE_PREFIXES, CORE_PAGES, page_problem
from heinzel.spec._look_lets import WidgetLet

ROOT = Path(__file__).resolve().parents[3]

pytestmark = pytest.mark.unit


def sample() -> Module:
    module = Module("sampled", "Sampled.")

    @module.operation
    def value() -> int:
        """The value."""
        return 42

    @module.widget(source="value", detail="/?panel=notifications")
    def opens(number: int) -> MetricWidget:
        return MetricWidget(label="Opens", value=str(number))

    @module.widget(source="value", name="views", detail=Navigate(path="/doctor"))
    def views(number: int) -> WidgetViews:
        first = WidgetView(id="one", label="One", widget=MetricWidget(label="One", value=str(number)))
        own = WidgetView(
            id="two",
            label="Two",
            widget=MetricWidget(label="Two", value=str(number)),
            detail=Navigate(path="/doctor/activity?show=compute"),
        )
        return WidgetViews(views=[first, own])

    @module.widget(source="value", name="closed")
    def closed(number: int) -> MetricWidget:
        return MetricWidget(label="Closed", value=str(number))

    return module


def test_the_detail_page_reaches_the_entry_and_a_view_keeps_its_own(make_kernel) -> None:
    ui = make_kernel(builtins=True, sampled=sample()).resolve(UiService)
    entries = {e.id: e for e in ui.widgets() if e.module == "sampled"}
    assert entries["sampled:opens"].detail == Navigate(path="/?panel=notifications")
    assert entries["sampled:closed"].detail is None
    card = entries["sampled:views"]
    assert card.detail == Navigate(path="/doctor")
    assert card.views is not None
    assert [view.detail for view in card.views] == [None, Navigate(path="/doctor/activity?show=compute")]


@pytest.mark.parametrize("bad", ["https://example.com", "doctor", "/../etc", "//evil", 3])
def test_a_detail_that_is_no_in_app_path_is_refused(bad: object) -> None:
    with pytest.raises(ValueError, match="detail is an in-app path"):
        WidgetLet(name="bad", source="x", view=lambda result: None, refresh=timedelta(minutes=5), detail=bad)  # type: ignore[arg-type]


def test_the_process_activity_card_opens_the_doctor_activity_page(make_kernel) -> None:
    ui = make_kernel(builtins=True).resolve(UiService)
    let = next(c.let for c in ui.contributions(WidgetLet) if c.id == "system.doctor:process-activity")
    assert isinstance(let, WidgetLet)
    assert let.detail == Navigate(path="/doctor/activity")


def paged(tmp_path: Path, *, sidebar: str | None, page: bool) -> Module:
    """A plugin-like module with a widget that names no detail page, and a sidebar entry or a page view."""
    module = Module("paged", "Paged.")

    @module.operation
    def value() -> int:
        """The value."""
        return 7

    @module.widget(source="value", name="card")
    def card(number: int) -> MetricWidget:
        return MetricWidget(label="Card", value=str(number))

    (tmp_path / "index.js").write_text("export default sdk => () => null;")
    if page:
        module.view(
            tmp_path,
            abi=1,
            name="page",
            source="value",
            title="Page",
            fallback="Use the CLI.",
            slot="page",
            route="/plugins/paged/page",
        )
    module.view(tmp_path, abi=1, name="panel", source="value", title="Panel", fallback="Use the CLI.")
    if sidebar is not None:
        module.nav("paged", title="Paged", icon="star", sidebar=Navigate(path=sidebar))
    return module


@pytest.mark.parametrize(
    ("sidebar", "page", "opens"),
    [
        ("/plugins/paged/page", True, "/plugins/paged/page"),  # weather: the page in the main area
        ("/?panel=paged:panel", False, "/?panel=paged:panel"),  # the world clock: a panel beside the page
        (None, True, "/plugins/paged/page"),  # a page view and no sidebar entry
    ],
)
def test_a_widget_opens_its_modules_own_page_without_declaring_it(make_kernel, tmp_path, sidebar, page, opens) -> None:
    ui = make_kernel(builtins=True, paged=paged(tmp_path, sidebar=sidebar, page=page)).resolve(UiService)
    entry = next(e for e in ui.widgets() if e.id == "paged:card")
    assert entry.detail == Navigate(path=opens)
    assert not [problem for key, problem in ui.problems() if key == "paged:card"]


def test_a_widget_of_a_module_without_a_page_has_no_open_button(make_kernel, tmp_path) -> None:
    ui = make_kernel(builtins=True, paged=paged(tmp_path, sidebar=None, page=False)).resolve(UiService)
    assert next(e for e in ui.widgets() if e.id == "paged:card").detail is None


@pytest.mark.parametrize("missing", ["/plugins/paged/gone", "/?panel=paged:gone", "/nowhere"])
def test_an_open_button_to_a_missing_page_is_left_out_and_named(make_kernel, missing) -> None:
    module = Module("lost", "Lost.")

    @module.operation
    def value() -> int:
        """The value."""
        return 1

    @module.widget(source="value", name="card", detail=missing)
    def card(number: int) -> MetricWidget:
        return MetricWidget(label="Card", value=str(number))

    ui = make_kernel(builtins=True, lost=module).resolve(UiService)
    assert next(e for e in ui.widgets() if e.id == "lost:card").detail is None
    assert ("lost:card", ui.page_problem(missing)) in ui.problems()
    assert "detail page" in (ui.page_problem(missing) or "")


def test_every_registered_widget_with_a_detail_page_opens_it_and_every_open_button_has_its_page(
    make_kernel, tmp_path
) -> None:
    """Conformance: Core's widgets and the plugin-shaped fixtures, each enumerated, none missing its Open button."""
    kernel = make_kernel(
        builtins=True, sampled=sample(), paged=paged(tmp_path, sidebar="/plugins/paged/page", page=True)
    )
    ui = kernel.resolve(UiService)
    entries = {entry.id: entry for entry in ui.widgets()}
    contributions = ui.contributions(WidgetLet)
    assert contributions, "no widget is registered"
    for contribution in contributions:
        let = contribution.let
        assert isinstance(let, WidgetLet)
        page = let.detail or ui.own_page(contribution.record)
        entry = entries[contribution.id]
        if page is not None:
            assert entry.detail == page, f"{contribution.id}: its detail page {page.path} exists, but no Open button"
        for view in entry.views or []:
            if view.detail is not None:
                assert ui.page_problem(view.detail.path) is None, f"{contribution.id}/{view.id}: {view.detail.path}"
        if entry.detail is not None:
            assert ui.page_problem(entry.detail.path) is None, f"{contribution.id}: {entry.detail.path}"
    assert entries["system.doctor:process-activity"].detail == Navigate(path="/doctor/activity")
    assert entries["paged:card"].detail == Navigate(path="/plugins/paged/page")
    listed = {info.id: info.detail for info in ui.listing() if info.kind == "widget"}
    assert listed == {key: entry.detail for key, entry in entries.items()}, "the listing names the same pages"


def test_the_pages_a_detail_may_open_are_the_web_apps_routes() -> None:
    """`CORE_PAGES` and `web/src/App.tsx` name the same routes; a renamed page would leave Open buttons dangling."""
    app = (ROOT / "web" / "src" / "App.tsx").read_text(encoding="utf-8")
    paths = set(re.findall(r'\{ path: "([^"]+)"', app))
    fixed = {f"/{path}" for path in paths if ":" not in path and "*" not in path} | {"/"}
    prefixes = {f"/{path.split(':')[0]}" for path in paths if ":" in path}
    assert fixed == set(CORE_PAGES)
    assert prefixes == set(CORE_PAGE_PREFIXES)
    assert page_problem("/doctor/activity?show=compute", [], []) is None
    assert page_problem("/?panel=world", [], ["clock:world-clock"]) is not None
