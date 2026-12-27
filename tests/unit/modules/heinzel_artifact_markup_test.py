"""A page whose tags came as text is drawn, or refused; code that is shown on purpose stays (ADR 0238)."""

from html import escape

import pytest

from heinzel.modules.heinzel._artifact_markup import is_code, is_empty, real

pytestmark = pytest.mark.unit

CHART = '<hz-chart kind=bar title="Merged & closed" x="start" y="merged: Merged" data=prs></hz-chart>'
PAGE = f'<div class="row"><p>Tom &amp; Ada&nbsp;said “1 &lt; 2”</p></div>{CHART}'


@pytest.mark.parametrize(
    ("came", "drawn"),
    [
        (escape(CHART), CHART),  # as a small model sent it
        (escape(CHART, quote=False), CHART),
        (escape(PAGE), PAGE),  # what was escaped inside of it stays escaped
        (f"\n  {escape(PAGE)}\n", f"\n  {PAGE}\n"),
        (escape("<h1>Seven</h1>"), "<h1>Seven</h1>"),
        (CHART.replace("<", "&#60;").replace(">", "&#x3E;"), CHART),
        (CHART.replace("<", "&LT;").replace(">", "&gt;"), CHART),
        # Half of it: only one of the two signs, or only the first tag.
        (CHART.replace("<", "&lt;"), CHART),
        (CHART.replace(">", "&gt;"), CHART),
        ("&lt;hz-chart data=prs&gt;</hz-chart>", "<hz-chart data=prs></hz-chart>"),
        ("Today: &lt;hz-number data=prs&gt;&lt;/hz-number&gt;", "Today: <hz-number data=prs></hz-number>"),
        # A script comes out as one, and the frame takes no script from HTML.
        (escape(f"{CHART}<script>fetch('/api')</script>"), f"{CHART}<script>fetch('/api')</script>"),
    ],
)
def test_tags_that_came_as_text_are_made_real_once(came, drawn):
    assert real(came) == drawn
    assert real(drawn) == drawn
    assert not is_code(drawn)


@pytest.mark.parametrize(
    "page",
    [
        CHART,
        PAGE,
        "",
        "Hello",
        "1 &lt; 2 &amp;&amp; 3 &gt; 2",
        "&lt;3 to all of you",
        "&lt;b&gt; makes a word bold",
        f"<p>How to draw a chart:</p><pre>{escape(CHART)}</pre>",
        f"<code>{escape(CHART)}</code>",
        f"<p>Write {escape(CHART)} for a chart.</p>",
        f"<pre><b>1</b><br>{escape(CHART)}</pre>",
        f"{CHART}<script>const part = '<hz-chart>';</script>",
    ],
)
def test_a_page_with_elements_of_its_own_stays_as_it_is(page):
    assert real(page) == page
    assert not is_code(page)


@pytest.mark.parametrize(
    "page",
    [
        escape(escape(CHART)),
        escape(escape(escape(CHART))),
        escape(escape("<h1>Seven</h1>")),
        f"<h1>Merged</h1>{escape(CHART)}",  # a real title, and below it the chart as text
        f"<p>Merged</p><br>{escape(CHART)}<hr>",
        "<hz-chart data=prs title=&quot;x&gt;&lt;/hz-chart>",
        "<hz-chart data=prs",
    ],
)
def test_what_is_still_code_is_none(page):
    assert is_code(real(page))


@pytest.mark.parametrize(
    ("page", "empty"),
    [
        ("", True),
        (" \n", True),
        (escape("<script>show(1)</script><!-- hz -->"), True),
        ("<style>p { margin: 0 }</style>", True),
        ("Hello", False),
        ("<div id=box></div>", False),  # its script fills it
        (escape(CHART), False),
    ],
)
def test_a_page_nobody_sees_anything_of(page, empty):
    assert is_empty(real(page)) is empty
