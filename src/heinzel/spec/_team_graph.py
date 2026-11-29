"""Team graph provider contract (ADR 0054)."""

from typing import Any, Protocol

from heinzel.spec._published import published_provider

__all__ = ["TeamGraph"]


@published_provider
class TeamGraph(Protocol):
    """The team's graph of kept promises (capability `team-graph`, ADR 0054), as a JSON Graph Format document.

    Served by the core's `hz-graph` adapter (`graph`), which builds it from the team's contracts and the telemetry its
    Heinzelmännchen report. It is how a contract reads the graph: the team graph keeper's input. The document follows
    `docs/schemas/team-graph-1.json`; it is metadata only, and the packet builder drops its email addresses like every
    other input's.
    """

    def snapshot(self) -> dict[str, Any]:
        """The current graph: nodes, edges, each promise's state, kept-on-time per week and where the flow waits."""
        ...
