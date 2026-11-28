"""Durable mutation gates sampled before a supervised cold start or restart (ADR 0117), observed on the host."""

from pathlib import Path

from heinzel.services import _resident
from heinzel.services.install import _installation_mutations
from heinzel.services.install._host_maintenance import host_maintenance_gate


def installation_mutation_paths(prefix: Path, state: Path) -> tuple[Path, ...]:
    """Return unresolved package-mutation gates, excluding ordinary verified daemon handover requests."""
    return _installation_mutations.installation_mutation_paths(prefix, state, host_maintenance_gate(prefix))


def installation_mutation_pending(prefix: Path, state: Path) -> bool:
    """Refuse an observed pending entry, dangling link or unreadable gate; this sample is not an atomic fence."""
    for path in installation_mutation_paths(prefix, state):
        try:
            path.lstat()
        except FileNotFoundError:
            continue
        except OSError:
            return True
        return True
    return False


# The kernel path stays these functions' home and patch point (K2e); the portable ordering is `_installation_mutations`.
_resident.publish(globals(), "heinzel.kernel.install._installation_mutations")
