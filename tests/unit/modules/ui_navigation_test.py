"""UI projection comes from active provider declarations and actual owned Settings lets."""

from typing import Annotated

import pytest
from pydantic import Field

from heinzel import Module, ModuleRecord, ModuleSettings, Navigate, NavSettings, RunOperation, Settings
from heinzel.kernel import Origin
from heinzel.modules.system.ui import UiService

pytestmark = pytest.mark.unit


class HarborSettings(ModuleSettings):
    section_title = "Harbor preferences"
    limit: int = 3


def provider(*, explicit=True):
    module = Module("harbor", "Harbor tools.")
    module.settings(HarborSettings)
    if explicit:
        module.nav(
            title="Harbor",
            icon="cloud-sun",
            order=11,
            settings=NavSettings(sections=("harbor",), group="customize"),
            sidebar=Navigate(path="/?settings=harbor"),
        )
    return module


def harbor_entries(kernel):
    return [entry for entry in kernel.resolve(UiService).navigation() if entry.module.startswith("harbor")]


def test_arbitrary_provider_supplies_semantics_and_replaces_legacy_fallback(make_kernel):
    (entry,) = harbor_entries(make_kernel(builtins=True, harbor=provider()))
    assert (entry.id, entry.title, entry.icon, entry.order) == ("harbor:main", "Harbor", "cloud-sun", 11)
    assert (entry.plugin, entry.settings.sections, entry.settings.group) == ("heinzel-test", ("harbor",), "customize")
    assert entry.sidebar.path == "/?settings=harbor"
    assert entry.problem is None
    assert entry.declared is True


def test_legacy_settings_keep_a_generic_entry_without_any_sidebar_guess(make_kernel):
    (entry,) = harbor_entries(make_kernel(builtins=True, harbor=provider(explicit=False)))
    assert (entry.id, entry.title, entry.icon) == ("harbor:@settings", "Harbor preferences", "code")
    assert entry.sidebar is None
    assert entry.declared is False
    assert entry.settings.sections == ("harbor",)


def test_disabled_and_uninstalled_providers_have_no_navigation(make_kernel):
    assert harbor_entries(make_kernel(builtins=True)) == []
    assert (
        harbor_entries(make_kernel(builtins=True, harbor=provider(), settings_=Settings(disabled_modules={"harbor"})))
        == []
    )


def test_owned_descendant_prefixes_replace_descendant_legacy_fallback(make_kernel):
    parent = Module("harbor", "Harbor tools.")
    child = Module("alerts", "Alert tools.")
    child.settings(HarborSettings)
    parent.nav(title="Harbor", icon="bell", settings=NavSettings(sections=("harbor",)))
    entries = harbor_entries(make_kernel(builtins=True, harbor=parent, harbor__alerts=child))
    assert [entry.id for entry in entries] == ["harbor:main"]


@pytest.mark.parametrize("prefix", ["elsewhere", "hz", "harbor.missing"])
def test_foreign_kernel_and_missing_sections_have_no_executable_target(make_kernel, prefix):
    module = provider(explicit=False)
    module.nav(title="Broken", icon="code", settings=NavSettings(sections=(prefix,)), sidebar=Navigate(path="/"))
    kernel = make_kernel(builtins=True, harbor=module)
    entries = harbor_entries(kernel)
    broken = next(entry for entry in entries if entry.id == "harbor:main")
    assert broken.problem is not None
    assert broken.settings is broken.sidebar is None
    assert (broken.id, broken.problem) in kernel.resolve(UiService).problems()
    assert any(entry.id == "harbor:@settings" for entry in entries)


def test_navigation_builds_its_own_operation_call_without_running_it(make_kernel):
    module = Module("harbor", "Harbor tools.")
    calls = []

    @module.operation(read_only=False)
    def change(limit: int) -> int:
        """Change the limit."""
        calls.append(limit)
        return limit

    module.nav(title="Harbor", icon="code", sidebar=RunOperation(operation="change", arguments={"limit": 4}))
    (entry,) = harbor_entries(make_kernel(builtins=True, harbor=module))
    assert calls == []
    assert entry.sidebar.call.path == "/harbor/change"
    assert entry.sidebar.call.query == {"limit": 4}
    assert entry.sidebar.call.body is None
    assert entry.sidebar.call.read_only is False


@pytest.mark.parametrize("owns_parent", [False, True])
def test_a_parent_cannot_claim_a_descendant_from_another_distribution(make_kernel, owns_parent):
    parent = Module("harbor", "Harbor tools.")
    if owns_parent:
        parent.settings(HarborSettings)
    prefix = "harbor" if owns_parent else "harbor.extra"
    parent.nav(title="Harbor", icon="code", settings=NavSettings(sections=(prefix,)))
    kernel = make_kernel(builtins=True, harbor=parent)
    child = Module("extra", "Another provider.")
    child.settings(HarborSettings)
    records = [
        *kernel.modules,
        ModuleRecord(
            qualname="harbor.extra",
            module=child,
            origin=Origin(distribution="heinzel-other", version="1.0", builtin=False),
        ),
    ]
    from heinzel import Kernel

    combined = Kernel(records=records)
    assert any(record.qualname == "harbor.extra" for record in combined.modules)
    entries = harbor_entries(combined)
    parent_entry = next(entry for entry in entries if entry.id == "harbor:main")
    assert parent_entry.settings is None
    assert parent_entry.problem is not None


def test_private_operation_arguments_must_match_the_strict_json_body_type(make_kernel):
    module = Module("harbor", "Harbor tools.")

    @module.operation(private=True, read_only=False)
    def change(limit: Annotated[int, Field(strict=True)]) -> int:
        """Change the limit."""
        return limit

    module.nav(title="Harbor", icon="code", sidebar=RunOperation(operation="change", arguments={"limit": "4"}))
    (entry,) = harbor_entries(make_kernel(builtins=True, harbor=module))
    assert entry.sidebar is None
    assert "limit" in entry.problem


@pytest.mark.parametrize("invalid_settings", [False, True])
def test_explicit_settings_name_cannot_collide_with_reserved_legacy_settings_identity(make_kernel, invalid_settings):
    module = provider(explicit=False)
    module.nav(
        "settings",
        title="Harbor",
        icon="code",
        sidebar=Navigate(path="/"),
        settings=NavSettings(sections=("elsewhere",)) if invalid_settings else None,
    )
    entries = harbor_entries(make_kernel(builtins=True, harbor=module))
    assert {entry.id for entry in entries} == {"harbor:settings", "harbor:@settings"}
    assert len(entries) == 2
    explicit = next(entry for entry in entries if entry.declared)
    fallback = next(entry for entry in entries if not entry.declared)
    assert fallback.settings.sections == ("harbor",)
    assert (explicit.sidebar is None) is invalid_settings


@pytest.mark.parametrize(
    ("name", "summary", "title"),
    [
        ("acme-lisbon", "Acme Lisbon, a made-up site.", "ACME Lisbon"),
        ("slack", "Ask for approval in their own Slack DM.", "Slack"),
        ("example", "Show how a plugin is built.", "Example"),
        ("heinzel-github", "Read GitHub pull requests.", "GitHub"),
        ("mcp-tools", "", "MCP Tools"),
    ],
)
def test_legacy_settings_entries_are_named_properly_never_in_lowercase(make_kernel, name, summary, title):
    module = Module(name, summary)
    module.settings(type("S", (ModuleSettings,), {"__annotations__": {"limit": int}, "limit": 3}))
    entries = make_kernel(builtins=True, **{name: module}).resolve(UiService).navigation()
    (entry,) = [item for item in entries if item.module == name]
    assert entry.title == title
    assert entry.title[0].isupper()


def drafts_provider(count, *, requires=(), read_only=True):
    """A plugin whose sidebar entry says how many drafts wait; `count` answers, or raises."""
    module = Module("harbor", "Harbor tools.")

    @module.operation(heads={"cli", "mcp", "web"}, requires=list(requires), read_only=read_only)
    def drafts() -> int:
        """Count the drafts this plugin keeps."""
        return count() if callable(count) else count

    module.nav(
        title="Harbor",
        icon="inbox",
        sidebar=Navigate(path="/doctor"),
        source="drafts",
        waiting=lambda found: found,
        waiting_label="to read",
    )
    return module


def waiting_of(kernel):
    (entry,) = [entry for entry in kernel.resolve(UiService).waiting() if entry.id == "harbor:main"]
    return entry


def test_the_number_is_read_on_its_own_and_listing_the_navigation_runs_nothing(make_kernel):
    calls = []

    def count():
        calls.append(1)
        return 7

    kernel = make_kernel(builtins=True, harbor=drafts_provider(count))
    (entry,) = [found for found in harbor_entries(kernel) if found.id == "harbor:main"]
    assert (entry.waiting_label, calls) == ("to read", [])
    assert waiting_of(kernel).count == 7
    assert len(calls) == 1


def test_an_entry_without_a_number_is_not_asked(make_kernel):
    kernel = make_kernel(builtins=True, harbor=provider())
    (entry,) = harbor_entries(kernel)
    assert entry.waiting_label is None
    assert [found.id for found in kernel.resolve(UiService).waiting() if found.id.startswith("harbor")] == []


@pytest.mark.parametrize("wrong", [-1, 1.5, "7", True])
def test_only_a_whole_number_shows(make_kernel, wrong):
    entry = waiting_of(make_kernel(builtins=True, harbor=drafts_provider(lambda: wrong)))
    assert entry.count is None
    assert entry.problem is not None


def test_a_count_that_fails_is_a_problem_without_its_text(make_kernel):
    def broken():
        msg = "secret path"
        raise OSError(msg)

    entry = waiting_of(make_kernel(builtins=True, harbor=drafts_provider(broken)))
    assert (entry.count, entry.problem) == (None, "harbor:main failed: OSError")


@pytest.mark.parametrize(
    ("options", "words"),
    [({"requires": ["mail:read"]}, "from what the plugin keeps"), ({"read_only": False}, "writes")],
)
def test_a_number_comes_from_kept_state_only_and_doctor_names_one_that_does_not(make_kernel, options, words):
    ran = []
    kernel = make_kernel(builtins=True, harbor=drafts_provider(lambda: ran.append(1) or 1, **options))
    entry = waiting_of(kernel)
    assert entry.count is None
    assert words in entry.problem
    assert ran == []
    assert any(item == "harbor:main" and words in why for item, why in kernel.resolve(UiService).problems())
