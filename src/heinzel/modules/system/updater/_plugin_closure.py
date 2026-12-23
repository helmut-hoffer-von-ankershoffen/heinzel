"""Which plugin releases can move together (ADR 0137): what one needs of another, and of hz, decides.

Read from metadata, never by running a plugin. A plugin moves only together with the plugins its new release needs
newer; when one of them can't move, an older release of it may, and else it waits, in one line.
"""

from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass

from packaging.markers import UndefinedEnvironmentName
from packaging.requirements import InvalidRequirement, Requirement
from packaging.specifiers import SpecifierSet
from packaging.utils import canonicalize_name

CORE = "heinzel"


def needed_core(lines: Iterable[str], core: str) -> str | None:
    """What `lines` (`Requires-Dist`) ask of hz when `core` is not it; None when `core` fits.

    uv decides the same way, but for the whole update at once: one plugin that doesn't fit would undo all of it.
    """
    wanted = _edges(lines, {CORE}).get(CORE, SpecifierSet())
    return None if wanted.contains(core, prereleases=True) else str(wanted)


def closure(
    installed: dict[str, str],
    requires: dict[str, list[str]],
    moving: dict[str, str],
    needs: dict[str, list[str]],
    known: dict[str, str],
) -> tuple[list[str], list[str]]:
    """Which of the `moving` plugin releases can move together, dependencies first, and a line for each that waits.

    `installed` and `requires` are the plugins as they are; `moving` maps each candidate to its new version and `needs`
    to what that version requires; `known` holds every newer release found, also those too new to move. A candidate
    waits when it needs another plugin at a version that won't be there, or when a plugin that stays doesn't allow it.
    Only plugins in the graph count: hz itself and other packages are left to uv.
    """
    return choose(installed, requires, dict(moving), needs, known, lambda _name: None)


def choose(  # noqa: PLR0913, PLR0917 - the graph, and where another release comes from
    installed: dict[str, str],
    requires: dict[str, list[str]],
    moving: dict[str, str],
    needs: Mapping[str, list[str]],
    known: dict[str, str],
    older: Callable[[str], tuple[str, list[str]] | None],
) -> tuple[list[str], list[str]]:
    """`closure`, where a release that can't move makes room for the next `older` one of its plugin.

    `older` answers that release's version and needs, None when there is no other; `moving` ends as what was chosen.
    One plugin steps back at a time, the one that waits first: what needs it may then move as it is.
    """
    needs, held = dict(needs), list[str]()
    graph = _Graph(installed, requires, moving, needs, known)
    while (waits := graph.one_waits()) is not None:
        name, line = waits
        held.append(line)
        if (other := older(name)) is not None:
            moving[name], needs[name] = other
    order: list[str] = []
    seen: set[str] = set()

    def visit(name: str) -> None:
        if name in seen:
            return
        seen.add(name)
        for dependency in sorted(_edges(needs.get(name, []), set(graph.moving) - {name})):
            visit(dependency)
        order.append(name)

    for name in sorted(graph.moving):
        visit(name)
    return order, held


@dataclass
class _Graph:
    """The installed plugins and the releases that may still move, for `closure`."""

    installed: dict[str, str]
    requires: dict[str, list[str]]
    moving: dict[str, str]
    needs: dict[str, list[str]]
    known: dict[str, str]

    def one_waits(self) -> tuple[str, str] | None:
        """Take the first release that can't move out of `moving`, with its name and why; None when all of them can."""
        plugins = set(self.installed) | set(self.moving)
        for name in sorted(plugins):
            lines = self.needs.get(name, []) if name in self.moving else self.requires.get(name, [])
            for dependency, specifier in sorted(_edges(lines, plugins - {name}).items()):
                version = self.moving.get(dependency) or self.installed.get(dependency)
                if version is None or specifier.contains(version, prereleases=True):
                    continue
                if name in self.moving:
                    why, new = self._why(dependency, specifier), self.moving.pop(name)
                    return name, f"{name} {new} waits for {dependency}: it needs {dependency}{specifier}, {why}."
                if dependency in self.moving:
                    new = self.moving.pop(dependency)
                    needed = f"{name} {self.installed[name]} needs {dependency}{specifier}"
                    return dependency, f"{dependency} {new} waits: {needed}."
        return None

    def _why(self, dependency: str, specifier: SpecifierSet) -> str:
        if dependency in self.moving:
            return f"which would move to {self.moving[dependency]}"
        if dependency in self.known and specifier.contains(self.known[dependency], prereleases=True):
            return f"whose update to {self.known[dependency]} can't be installed yet"
        return "and no release of it that does is known yet"


def _edges(lines: Iterable[str], plugins: set[str]) -> dict[str, SpecifierSet]:
    """What `lines` (`Requires-Dist`) require of `plugins`, by name; extras and other platforms left out."""
    edges: dict[str, SpecifierSet] = {}
    for line in lines:
        try:
            requirement = Requirement(line)
            if requirement.marker is not None and not requirement.marker.evaluate({"extra": ""}):
                continue
        except (InvalidRequirement, UndefinedEnvironmentName):
            continue
        name = canonicalize_name(requirement.name)
        if name in plugins:
            edges[name] = edges.get(name, SpecifierSet()) & requirement.specifier
    return edges
