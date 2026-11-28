"""Which installed distributions require which: plugins that depend on plugins, read without running any of them."""

from collections.abc import Iterable
from importlib.metadata import Distribution

from packaging.markers import UndefinedComparison, UndefinedEnvironmentName
from packaging.requirements import InvalidRequirement, Requirement
from packaging.utils import canonicalize_name
from packaging.version import InvalidVersion


def required_by(installed: Iterable[Distribution]) -> dict[str, set[str]]:
    """Which installed distributions require each one, by canonical name: plugins that depend on plugins.

    Read from each distribution's `Requires-Dist`, without running it; a requirement only for an extra, or whose
    marker doesn't hold here, doesn't count. An unreadable requirement counts as nothing rather than failing the read.
    """
    result: dict[str, set[str]] = {}
    for distribution in installed:
        name = canonicalize_name(distribution.metadata["Name"] or "")
        for line in distribution.requires or ():
            try:
                requirement = Requirement(line)
            except InvalidRequirement:
                continue
            try:
                if requirement.marker is not None and not requirement.marker.evaluate({"extra": ""}):
                    continue
            except (UndefinedComparison, UndefinedEnvironmentName, InvalidVersion):
                continue
            result.setdefault(canonicalize_name(requirement.name), set()).add(name)
    return result


def dependents(name: str, graph: dict[str, set[str]]) -> set[str]:
    """Every distribution that requires `name`, directly or through others, from `required_by`."""
    found: set[str] = set()
    todo: list[str] = [canonicalize_name(name)]
    while todo:
        for requirer in graph.get(todo.pop(), set()) - found:
            found.add(requirer)
            todo.append(requirer)
    found.discard(canonicalize_name(name))
    return found
