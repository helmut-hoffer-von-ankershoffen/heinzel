"""Describe an existing page for an edit, only after the caller has checked its privacy (ADR 0238)."""

import json
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from heinzel.modules.heinzel._artifact_models import Page


def page_text(page: "Page", title: str, look: str) -> str:
    """Keep the rendered page, its script and its inputs together."""
    script = f"<script>\n{page.script}\n</script>" if page.script else ""
    return "\n".join(filter(None, (title, page.drawn, script, f"data: {_data_of(page)}", look)))


def _data_of(page: "Page") -> str:
    """The values and rules of a page as the tool takes them, for the model to change."""
    data = [
        {"name": each.name, "tool": each.read.tool, "args": each.read.args, "pick": each.read.pick}
        if each.read is not None
        else {"name": each.name, **({"rows": each.rows} if each.rows is not None else {"own": True})}
        for each in page.data
    ]
    rules = [{"value": each.value, each.way: each.limit, "do": each.do} for each in page.rules]
    return json.dumps({"data": data, "rules": rules}, ensure_ascii=False)
