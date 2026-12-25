"""A built-in module's own setting names its connector, whatever is bound; a plugin's never does (ADR 0141)."""

import re
from collections.abc import Mapping
from typing import ClassVar

import pytest

from heinzel import Config, Document, Documents, HeinzelError, Kernel, Module, ModuleSettings, SectionReplacement
from heinzel.kernel import CAPABILITIES, CapabilityView, ModuleRecord, Origin, Requirement, SettingsLet, discover

pytestmark = pytest.mark.unit

READ, WRITE = Requirement.parse("documents:read"), Requirement.parse("documents:write")


class Shelf:
    """A documents adapter that says its name and notes what it was asked."""

    name: ClassVar[str]
    asked: ClassVar[list[str]] = []

    def read(self, ref: str) -> Document:
        self.asked.append(f"{self.name} read")
        return Document(ref=ref, title=self.name, text="")

    def replace_section(self, ref: str, marker: str, text: str) -> SectionReplacement:
        self.asked.append(f"{self.name} write")
        return SectionReplacement(ref=ref, marker=marker)


def shelf(called: str, *modes: str) -> Module:
    module = Module(called, "Documents for tests.")
    module.provides("documents", modes=set(modes or ("read", "write")), hosts=[f"{called}.invalid"])(
        type(called.title(), (Shelf,), {"name": called})
    )
    return module


class BoxSettings(ModuleSettings):
    own_adapters: ClassVar[Mapping[str, str]] = {"documents": "shelf"}
    ignored_in_project: ClassVar[frozenset[str]] = frozenset({"shelf", "size"})

    shelf: str | None = None
    size: int = 1


def box() -> Module:
    module = Module("box", "Keeps its documents apart.")
    module.settings(BoxSettings)

    @module.operation(requires=["documents:read"])
    def show(documents: Documents) -> str:
        """Read one."""
        return documents.read("x").title

    @module.operation(requires=["documents:read"], optional=True)
    def maybe(documents: Documents) -> str:
        """Read one, or do without."""
        return documents.read("x").title

    @module.operation(read_only=False, requires=["documents:write"])
    def keep(documents: Documents) -> str:
        """Write one."""
        return documents.replace_section("x", "y", "z").ref

    @module.job(every="1h", requires=["documents:read"])
    def tidy(documents: Documents) -> str:
        """Read one in the background."""
        return documents.read("x").title

    return module


@pytest.fixture
def boxed(settings):
    """A kernel with `box`, built in or a plugin, beside the shelves `work` (bound), `mine` and `poster` (read only)."""
    Shelf.asked.clear()

    def make(*, builtin: bool = True, bound: object = "work", **box_settings: object) -> Kernel:
        def record(name: str, module: Module, *, core: bool = False) -> ModuleRecord:
            return ModuleRecord(name, module, Origin("heinzel" if core else f"heinzel-{name}", "1.0.0", builtin=core))

        shelves = [shelf("work"), shelf("mine"), shelf("poster", "read")]
        records = [record("box", box(), core=builtin), *(record(module.name, module) for module in shelves)]
        data = {"capabilities": {"documents": bound}, "box": box_settings}
        return Kernel(settings, records, config=Config(files=(), data=data))

    return make


def run(kernel: Kernel, name: str) -> object:
    [func] = [let.func for let in kernel.module("box").module.lets if getattr(let, "name", "") == name]
    return kernel.call(func)


ALL = ("show", "maybe", "keep", "tidy")


@pytest.mark.parametrize("bound", ["work", ["work", "poster"], "none"], ids=["one-bound", "several-bound", "off"])
def test_everything_the_module_asks_goes_to_the_connector_its_setting_names(boxed, bound):
    kernel = boxed(bound=bound, shelf="mine")
    for name in ALL:
        run(kernel, name)
    assert Shelf.asked == ["mine read", "mine read", "mine write", "mine read"]
    view = kernel.resolve(CapabilityView)
    assert view.serves(WRITE, "box") == ("mine", None)
    uses = {use.requester: (use.adapter, use.hosts, use.setting, use.chosen, use.problem) for use in view.matrix()}
    assert uses == {f"box {name}": ("mine", ("mine.invalid",), "box.shelf", "mine", None) for name in ALL}


@pytest.mark.parametrize("nothing", [{}, {"shelf": ""}, {"shelf": "none"}, {"shelf": "mine", "size": "wrong"}])
def test_while_the_setting_names_none_nothing_serves_the_module(boxed, nothing):
    kernel = boxed(**nothing)
    command = "`hz system config set box.shelf NAME`"
    sentence = f"No documents is chosen for box: choose mine or work (your work is in it) with {command}."
    for name in ALL:
        with pytest.raises(HeinzelError, match=f"^{re.escape(sentence)}$"):
            run(kernel, name)
    assert Shelf.asked == []
    view = kernel.resolve(CapabilityView)
    assert view.serves(READ, "box") == (None, "no documents is chosen for box")
    assert {(use.adapter, use.chosen) for use in view.matrix()} == {(None, None)}
    assert view.serves(READ) == ("work", None)  # whoever has no setting of its own is served by the binding


def test_a_connector_that_only_reads_or_is_gone_is_refused_and_never_replaced(boxed):
    kernel = boxed(shelf="poster")
    assert run(kernel, "show") == "poster"
    with pytest.raises(HeinzelError, match=r"^`box\.shelf` names poster, which can only be read: choose mine or work"):
        run(kernel, "keep")
    with pytest.raises(HeinzelError, match=r"^`box\.shelf` names gone, which is not installed: choose mine or work"):
        run(boxed(shelf="gone"), "keep")
    assert Shelf.asked == ["poster read"]


def test_a_plugin_cannot_choose_a_connector_for_itself(boxed):
    kernel = boxed(builtin=False, shelf="mine")
    for name in ALL:
        run(kernel, name)
    assert {asked.split()[0] for asked in Shelf.asked} == {"work"}
    view = kernel.resolve(CapabilityView)
    assert view.serves(WRITE, "box") == ("work", None)
    assert {(use.adapter, use.setting) for use in view.matrix()} == {("work", None)}
    assert kernel.errors["box"] == (
        "Setting skipped: only a built-in module may choose a connector of its own (`own_adapters`)"
    )


def test_a_built_in_module_names_a_field_no_repository_can_set():
    """The connector says where the person's data goes, so only they choose it."""
    declared = [
        (record.qualname, let.model, capability, field)
        for record in discover(plugins=False)[0]
        for let in record.module.lets
        if isinstance(let, SettingsLet)
        for capability, field in let.model.own_adapters.items()
    ]
    assert [(module, capability, field) for module, _, capability, field in declared] == [
        ("suggest", "tracker", "tracker")
    ]
    for _, model, capability, field in declared:
        assert capability in CAPABILITIES
        assert model.model_fields[field].default is None, "nobody is asked until the person chose"
        assert field in model.user_only_fields()
