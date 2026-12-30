"""`hz system tools` and the generated references share one renderer, and the committed Markdown matches it."""

import json
import re
from pathlib import Path
from types import SimpleNamespace
from typing import Annotated

import pytest
import yaml

from heinzel import Config, HeinzelError, Kernel, Settings
from heinzel.heads._served_tools import bind_served_tools
from heinzel.kernel import discover
from heinzel.modules.system._tools import _result, _shape, mcp_reference, render, served_mcp_tools, tools
from heinzel.testing import ISOLATED

pytestmark = pytest.mark.unit

DOCS = Path(__file__).resolve().parents[2] / "docs"


@pytest.fixture(scope="module")
def built_ins(tmp_path_factory) -> Kernel:
    # A module-scoped fixture is built before the per-test `hz_isolation`, so it would read the developer's HZ_*
    # variables (a disabled module, a log level) and list other operations than the committed references: scrub them.
    with pytest.MonkeyPatch.context() as env:
        for name in ISOLATED:
            env.delenv(name, raising=False)
        config = Config.empty()
        kernel = Kernel(config.settings(Settings, "hz"), discover(plugins=False)[0], config=config)
        bind_served_tools(kernel)
        # The first list of the tools reads the skills as the person, whose identity is a file: not outside a test.
        env.setenv("HZ_STATE_DIR", str(tmp_path_factory.mktemp("state")))
        served_mcp_tools(kernel)
    return kernel


@pytest.fixture(scope="module")
def all_entries(built_ins):
    # The catalog describes every result with Pydantic. Build each shared view once per isolated kernel.
    return tuple(tools(built_ins))


@pytest.fixture(scope="module")
def mcp_entries(built_ins):
    return tuple(tools(built_ins, head="mcp"))


@pytest.fixture(scope="module")
def mcp_document(built_ins, mcp_entries):
    return mcp_reference(list(mcp_entries), served_mcp_tools(built_ins))


def test_every_format_renders_the_same_operations(built_ins):
    entries = tools(built_ins, modules=["system.config"])
    assert {e.module for e in entries} == {"system.config"}
    names = [e.name for e in entries]
    assert "show" in names
    assert [d["name"] for d in yaml.safe_load(render(entries, "yaml"))] == names
    assert [d["name"] for d in json.loads(render(entries, "json"))] == names
    assert "CLI:  hz system config show" in render(entries, "text")
    assert "### `system.config` show" in render(entries, "markdown")


def test_head_columns_say_where_an_operation_runs(all_entries):
    by_name = {(e.module, e.name): e for e in all_entries}
    show = by_name["system.config", "show"]
    assert show.heads.cli == "hz system config show"
    assert show.heads.mcp == "system_config_show"
    assert show.heads.rest == "GET /system/config/show"
    assert show.heads.web == "GET /api/system/config/show"
    init = by_name["system.config", "init"]
    assert init.heads.rest == "POST /system/config/init"
    assert not init.read_only
    calendar = by_name["org", "calendar"]
    assert calendar.heads.web == "GET /api/org/calendar"
    selection = by_name["org", "calendar-selection"]
    assert selection.heads.web == "POST /api/org/calendar-selection"
    assert selection.read_only
    # An operation only the web app reaches has no CLI command, no MCP tool and no REST endpoint.
    web_only = [e for e in all_entries if e.heads.web and not (e.heads.cli or e.heads.mcp or e.heads.rest)]
    assert web_only


@pytest.mark.parametrize("head", ["cli", "rest", "web"])
def test_head_filter_keeps_only_that_heads_operations(built_ins, all_entries, head):
    entries = tools(built_ins, head=head)
    assert entries
    assert all(getattr(e.heads, head) for e in entries)
    assert entries == [e for e in all_entries if getattr(e.heads, head)]


def test_a_shape_is_kept_as_it_was_written_and_a_failure_is_not():
    def item(name, returns):
        record, operation = SimpleNamespace(qualname="x"), SimpleNamespace(name=name)
        return SimpleNamespace(record=record, operation=operation, returns=returns)

    returns = int | str
    assert _result(item("a", returns)) == "integer | string"
    hits = _shape.cache_info().hits
    assert _result(item("b", returns)) == "integer | string"
    assert _shape.cache_info().hits == hits + 1
    assert _result(item("b", str | int)) == "string | integer"
    assert _result(item("c", Annotated[int, []])) == "integer"  # its note can't be a key
    before = _shape.cache_info().currsize
    assert _result(item("d", object())) == "any"
    assert _shape.cache_info().currsize == before


def test_mcp_filter_includes_only_its_head_and_each_input_schema(mcp_entries):
    assert mcp_entries
    assert all(e.heads.mcp for e in mcp_entries)
    data = yaml.safe_load(render(list(mcp_entries), "yaml", "mcp"))
    assert [d["heads"]["mcp"] for d in data] == [e.heads.mcp for e in mcp_entries]
    assert all(set(d["heads"]) == {"mcp"} and d["input_schema"]["type"] == "object" for d in data)


def test_parameters_carry_type_default_and_description(built_ins):
    init = next(e for e in tools(built_ins, modules=["system.config"]) if e.name == "init")
    force = next(p for p in init.parameters if p.name == "force")
    assert (force.type, force.required, force.default) == ("boolean", False, False)
    assert force.description
    assert init.result == "string"


def test_the_operation_runs_through_the_kernel(built_ins):
    from heinzel.modules.system import tools as operation

    result = operation(built_ins, output="yaml", head="all", module=["system.config"])
    assert result.format == "yaml"
    assert result.count == len(yaml.safe_load(result.text))


def test_committed_mcp_reference_is_current(mcp_document):
    assert (DOCS / "MCP_REFERENCE.md").read_text(encoding="utf-8") == mcp_document


def test_the_mcp_reference_is_what_the_served_server_lists(built_ins, mcp_entries, mcp_document):
    served = served_mcp_tools(built_ins)
    text = mcp_document
    assert [m for m in re.findall(r"^## `([^`]+)`", text, re.MULTILINE) if m not in served] == []
    assert re.findall(r"^## `([^`]+)`", text, re.MULTILINE) == list(served)
    assert "system_runner_chat_confirm_authorized_mcp" not in served  # chat only, so not in the reference
    assert "system_runner_chat_confirm_authorized_mcp" not in text
    assert "approval_proof" not in json.dumps(served["heinzel_schedule_control"].input_schema)
    assert "approval_proof" not in text.split("## `heinzel_schedule_control`")[1].split("\n## `")[0]
    # Every served name that is no current tool is a deprecated alias, and every alias is in the reference. ADR 0180
    # removed the last built-in aliases (the `workflow` names); tests/integration/renamed_module_test.py keeps one.
    current = {t.heads.mcp for t in mcp_entries}
    deprecated = [n for n, t in served.items() if t.description.startswith("Deprecated")]
    assert sorted(deprecated) == sorted(set(served) - current)
    assert all(f"## `{n}`" in text for n in deprecated)


def test_an_unknown_module_is_an_error(built_ins):
    with pytest.raises(HeinzelError, match="nosuch"):
        tools(built_ins, modules=["nosuch"])


def test_the_mcp_reference_lists_each_tool_with_its_input_schema(mcp_document):
    assert "## `system_config_show`" in mcp_document
    assert '"properties"' in mcp_document


def test_the_four_generated_references_are_named_for_the_generator(tmp_path):
    import sys

    sys.path.insert(0, str(DOCS.parent))
    try:
        from scripts import generate_docs
    finally:
        sys.path.remove(str(DOCS.parent))
    assert set(generate_docs.REFERENCE_FILES) == {
        "MODULES.md",
        "CLI_REFERENCE.md",
        "MCP_REFERENCE.md",
        "CONFIGURATION.md",
    }


def test_no_operation_is_listed_that_no_head_serves(all_entries):
    """An operation the MCP server leaves to a chat's own pipe has no column at all, so it is not listed."""
    assert all(any(e.heads.model_dump().values()) for e in all_entries)
    assert "confirm-authorized-mcp" not in {e.name for e in all_entries if e.module == "system.runner.chat"}
