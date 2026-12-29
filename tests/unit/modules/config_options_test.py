"""Known values a module offers for a setting reach Settings through the config report (hlhg)."""

import threading

import pytest
from pydantic import BaseModel, Field

from heinzel import Config, Kernel, Module, ModuleSettings, OptionsLet
from heinzel.kernel import CapabilityView
from heinzel.modules.system.config import ConfigService
from heinzel.modules.system.config import _options as options
from heinzel.testing import scaled

pytestmark = pytest.mark.unit


class Beads(BaseModel):
    label: str = "hz"


class Release(BaseModel):
    ref: str = "origin/main"


class PickSettings(ModuleSettings):
    """Settings whose values a lookup knows."""

    tracker: str = Field(default="none", json_schema_extra={"x-options": {"source": "provider", "free": False}})
    flavour: str | None = Field(default=None, json_schema_extra={"x-options": {"source": "provider"}})
    words: list[str] = Field(default_factory=list[str], json_schema_extra={"x-options": {"source": "provider"}})
    runner: str | None = Field(default=None, json_schema_extra={"x-options": {"source": "adapters"}})
    beads: Beads = Field(default_factory=Beads)
    releases: list[Release] = Field(default_factory=list[Release])
    plain: str = "x"


def _schema(service: ConfigService, key: str, *, lookups: bool = True) -> dict:
    report = service.report(options=lookups)
    found = next(s for s in report.settings if f"{s.section}.{s.key}" == key)
    assert found.json_schema is not None
    return found.json_schema


@pytest.fixture
def module() -> Module:
    module = Module("pick", "x")
    module.settings(PickSettings)
    return module


@pytest.fixture
def service(make_kernel, module) -> ConfigService:
    @module.options("pick.tracker")
    def trackers() -> dict[str, str]:
        return {"none": "Off", "beads": "Beads (local)"}

    @module.options("pick.flavour")
    def flavours() -> list[str]:
        return ["sweet", "sour", "sweet"]

    @module.options("pick.words")
    def words() -> list[str]:
        return ["Read", "Grep"]

    @module.options("pick.runner")
    def runners() -> list[str]:
        return ["never-used"]

    @module.options("pick.beads.label")
    def labels() -> list[str]:
        return ["hz", "bug"]

    @module.options("pick.releases.ref")
    def refs() -> list[str]:
        return ["origin/main", "origin/release"]

    @module.options("pick.plain")
    def broken() -> list[str]:
        msg = "the lookup failed"
        raise RuntimeError(msg)

    return ConfigService(make_kernel(pick=module, config=Config(files=(), data={"pick": {"tracker": "my-tracker"}})))


def test_module_options_declares_a_let_by_setting(module):
    @module.options("pick.tracker")
    def trackers() -> list[str]:
        return []

    assert [let.name for let in module.lets if isinstance(let, OptionsLet)] == ["pick.tracker"]


def test_values_and_labels_are_written_as_a_values_source(service):
    assert _schema(service, "pick.tracker")["x-options"] == {
        "source": "values",
        "values": ["none", "beads"],
        "labels": {"none": "Off", "beads": "Beads (local)"},
        "free": False,
    }
    assert _schema(service, "pick.flavour")["x-options"] == {
        "source": "values",
        "values": ["sweet", "sour"],
        "labels": {},
        "free": True,
    }
    assert _schema(service, "pick.words")["x-options"]["values"] == ["Read", "Grep"]


def test_nested_properties_and_table_columns_get_their_values(service):
    beads = _schema(service, "pick.beads")
    assert beads["properties"]["label"]["x-options"]["values"] == ["hz", "bug"]
    releases = _schema(service, "pick.releases")
    assert releases["items"]["properties"]["ref"]["x-options"]["values"] == ["origin/main", "origin/release"]


def test_a_stored_value_not_offered_is_kept_and_still_in_effect(service):
    report = service.report(options=True)
    tracker = next(s for s in report.settings if (s.section, s.key) == ("pick", "tracker"))
    assert tracker.value == "my-tracker"
    assert "my-tracker" not in tracker.json_schema["x-options"]["values"]


def test_a_failing_lookup_and_an_installed_source_leave_the_schema_as_declared(service):
    assert "x-options" not in _schema(service, "pick.plain")
    assert _schema(service, "pick.runner")["x-options"] == {"source": "adapters"}


def test_without_lookups_the_declared_source_stays(service):
    assert _schema(service, "pick.tracker", lookups=False)["x-options"] == {"source": "provider", "free": False}


def test_show_looks_up_values(service, make_kernel):
    from heinzel.modules.system import config

    report = config.show(service)
    tracker = next(s for s in report.settings if (s.section, s.key) == ("pick", "tracker"))
    assert tracker.json_schema["x-options"]["source"] == "values"


def test_a_slow_lookup_is_left_out_within_the_budget(make_kernel, module):
    release = threading.Event()

    @module.options("pick.flavour")
    def slow() -> list[str]:
        release.wait(scaled(5))
        return ["late"]

    kernel = make_kernel(pick=module)
    try:
        assert options.lookup(kernel, budget=0.05) == {}
    finally:
        release.set()


def test_a_slow_service_lookup_does_not_starve_one_that_needs_no_service(make_kernel, module):
    release = threading.Event()

    @module.options("pick.tracker")
    def slow(settings: PickSettings) -> list[str]:
        release.wait(scaled(5))
        return [settings.plain]

    @module.options("pick.flavour")
    def in_memory(kernel: Kernel) -> list[str]:
        return ["sweet"]

    @module.options("pick.words")
    def of_what_is_installed(kernel: Kernel, view: CapabilityView) -> list[str]:
        return ["Read"]

    kernel = make_kernel(pick=module)
    try:
        found = options.lookup(kernel, budget=scaled(0.5))
        assert found == {"pick.flavour": (["sweet"], {}), "pick.words": (["Read"], {})}
    finally:
        release.set()


def test_a_lookup_receives_injected_services(make_kernel, module):
    @module.options("pick.flavour")
    def from_settings(settings: PickSettings) -> list[str]:
        return [settings.plain]

    assert options.lookup(make_kernel(pick=module)) == {"pick.flavour": (["x"], {})}


def test_core_settings_offer_what_this_machine_has(make_kernel):
    report = ConfigService(make_kernel(builtins=True)).report(options=True)
    schemas = {f"{s.section}.{s.key}": s.json_schema or {} for s in report.settings}
    # Pydantic AI's current defaults are always known; a typed vendor:model stays possible.
    model = schemas["ai.access.model"]["x-options"]
    assert model["source"] == "values"
    assert model["values"]
    assert model["free"] is True
    # No layer is installed here: the setting stays as declared, so the app shows text and the value stays.
    assert schemas["team.layer"]["x-options"] == {"source": "provider", "free": False}
    assert schemas["ai.access.gateway_runner"]["x-options"]["source"] == "adapters"
