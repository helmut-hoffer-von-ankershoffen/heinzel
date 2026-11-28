"""Portable mutation gate ordering; physical observations belong to the host (ADR 0117)."""

from pathlib import Path


def installation_mutation_paths(prefix: Path, state: Path, maintenance_gate: Path) -> tuple[Path, ...]:
    """Select unresolved gates in admission order, excluding ordinary daemon handovers."""
    return (
        maintenance_gate,
        state / "auto-update/before-update",
        state / "daemon/mutation-pending.json",
        state / "daemon/standard-install-pending.json",
        prefix / ".heinzel-startup-pending",
    )
