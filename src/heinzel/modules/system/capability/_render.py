"""How the CLI head presents the capability report."""

__lazy_modules__ = [
    "heinzel.modules.system.capability._models",
]

from rich.console import Group, RenderableType
from rich.table import Table
from rich.text import Text

from heinzel.modules.system.capability._models import CapabilityReport


def render_report(report: CapabilityReport) -> RenderableType:
    """The bindings, the adapters and the matrix of requester → capability:modes → adapter → hosts."""
    capabilities = Table(title="Capabilities")
    for column in ("Capability", "Modes", "Bound to", "Summary"):
        capabilities.add_column(column, overflow="fold")
    for capability in report.capabilities:
        capabilities.add_row(
            capability.name,
            ",".join(capability.modes),
            Text(", ".join(capability.adapters) or capability.bound or "-"),
            Text(capability.summary),
        )
    adapters = Table(title="Adapters")
    for column in ("Adapter", "Capability", "Modes", "Hosts", "Module"):
        adapters.add_column(column, overflow="fold")
    for adapter in report.adapters:
        hosts = ", ".join(adapter.hosts)
        adapters.add_row(
            Text(adapter.adapter), adapter.capability, ",".join(adapter.modes), Text(hosts), Text(adapter.module)
        )
    uses = Table(title="Who reads and writes what")
    for column in ("Requester", "Needs", "Adapter", "Hosts", "Problem"):
        uses.add_column(column, overflow="fold")
    for use in report.uses:
        problem = Text(use.problem or "", style="yellow")
        uses.add_row(
            Text(use.requester), Text(use.requirement), Text(use.adapter or "-"), Text(", ".join(use.hosts)), problem
        )
    return Group(capabilities, adapters, uses)
