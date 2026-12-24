"""In-memory module inventory for head fixtures, independent of Kernel registration."""

from collections.abc import Collection, Mapping, Sequence

from heinzel.kernel import Module, ModuleRecord, Origin
from heinzel.kernel._lets import Let
from heinzel.services.core._module_names import ModuleNames


def fixture_records(lets: Mapping[str, Sequence[Let]]) -> tuple[ModuleRecord, ...]:
    """Build explicit module records from qualified names and existing declarations.

    Parents are explicit: no synthetic ancestor modules are inserted.
    """
    records: list[ModuleRecord] = []
    for name, declarations in lets.items():
        module = Module(name.rsplit(".", 1)[-1], "Head fixture.")
        for declaration in declarations:
            module.add(declaration)
        records.append(ModuleRecord(name, module, Origin("head-fixture", "0", builtin=False)))
    return tuple(records)


class HeadRegistry:
    """Register names and traverse declarations without discovery, services or IO.

    Service and capability validation remain the invocation backend's responsibility.
    """

    def __init__(self, records: Sequence[ModuleRecord], disabled: Collection[str] = ()) -> None:
        self._records: dict[str, ModuleRecord] = {}
        self.errors: dict[str, str] = {}
        names = ModuleNames(self._records, self.errors)
        for record in sorted(records, key=lambda item: (not item.origin.builtin, item.path)):
            if names.refuses(record):
                continue
            if not record.module.essential and any(
                record.qualname == name or record.qualname.startswith(name + ".") for name in disabled
            ):
                continue
            self._records[record.qualname] = record
        self._records = dict(sorted(self._records.items(), key=lambda pair: pair[1].path))

    @property
    def modules(self) -> tuple[ModuleRecord, ...]:
        """Return records in qualified path order."""
        return tuple(self._records.values())

    def module(self, qualname: str) -> ModuleRecord:
        """Look up a registered name, raising KeyError when absent."""
        return self._records[qualname]

    def children(self, qualname: str | None) -> tuple[ModuleRecord, ...]:
        """Return direct children, including roots when the name is None."""
        return tuple(record for record in self.modules if record.parent == qualname)

    def lets[L: Let](self, kind: type[L]) -> list[tuple[ModuleRecord, L]]:
        """Collect declarations in module order, retaining declaration order."""
        return [
            (record, let) for record in self.modules for let in record.module.heinzel_lets() if isinstance(let, kind)
        ]
