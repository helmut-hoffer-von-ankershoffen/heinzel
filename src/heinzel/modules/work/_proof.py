"""No proof, no session (ADR 0192, 5): what hz tries before it starts a program, and when it asks again."""

import threading
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from pydantic import Field

from heinzel import HeinzelError, __version__
from heinzel.kernel._logging import get_logger, step
from heinzel.modules.work import _adapter_macos as macos
from heinzel.modules.work._adapter_scene import FIX, Launch, Scene
from heinzel.modules.work._boundary import Boundary, require
from heinzel.modules.work._promises import ALL, SEEN, Finding, judge
from heinzel.spec._model import BaseModel

log = get_logger("work")


class Report(BaseModel):
    """What the proof of the boundary found, and what it was made for."""

    holds: bool = Field(description="Whether a work session may start.")
    findings: list[Finding] = Field(description="Promise by promise.")
    fix: str = Field(default="", description="What to do, when it doesn't hold.")
    system: str = Field(description="The macOS it was tried on.")
    version: str = Field(description="The hz that tried it.")
    rules: str = Field(description="The digest of the boundary's rules.")


@dataclass(frozen=True, slots=True)
class Facts:
    """What a proof was made for. When one of them changes, it counts no more."""

    hz: str
    system: str
    rules: str
    toolchains: tuple[Path, ...]
    program: macos.Measured | None


class Boundaries:
    """Starts programs inside a boundary that was proven on this Mac by this very process.

    A pass is kept in memory only, never in a file: whatever could write such a file could write itself a pass. So a
    new hz process proves again, which takes about two seconds.
    """

    def __init__(self, private: Sequence[Path], own: Mapping[str, str], launch: Launch = macos.launch) -> None:
        """Take hz's own folders, which no session may read, and the environment hz runs in."""
        self._private = tuple(private)
        self._own = dict(own)
        self._launch = launch
        self._passed: set[Facts] = set()
        self._lock = threading.Lock()

    def prove(self, toolchains: Sequence[Path] = (), program: macos.Program | None = None) -> Report:
        """Try every way out and every kind of work now, for these toolchains and this program.

        Raises:
            HeinzelError: If the proof can't run on this Mac.
        """
        return self._proven(_facts(toolchains, program))

    def start(self, boundary: Boundary, program: macos.Program, arguments: Sequence[str]) -> macos.Session:
        """Start a program inside a boundary, after a proof for exactly this hz, macOS, rules, tools and program.

        Raises:
            HeinzelError: If the boundary is not proven or can't be one: nothing was started then.
        """
        checked = boundary.checked(self._private)
        facts = _facts(checked.toolchains, program)
        with self._lock:
            known = facts in self._passed
        if not known:
            report = self._proven(facts)
            broken = "; ".join(finding.detail for finding in report.findings if not finding.holds)
            require(report.holds, f"the boundary does not hold on this Mac: {broken}. {report.fix}")
        measured = program.measured()
        require(measured == facts.program, f"{program.path} changed while hz proved the boundary. Try again.")
        return self._launch(checked, measured.path, arguments, own=self._own)

    def _proven(self, facts: Facts) -> Report:
        """Run the stand-in without the boundary, then inside, each in a scene of its own.

        Raises:
            HeinzelError: If it can't run.
        """
        with step(log, "work.boundary.proof", system=facts.system, rules=facts.rules) as running:
            try:
                with Scene(facts.toolchains) as scene:
                    outside = scene.outside(SEEN)
                with Scene(facts.toolchains) as scene:
                    inside = scene.inside(ALL, self._own, self._launch)
            except OSError as exc:
                msg = f"No work session: the proof of its boundary could not run on this Mac ({exc}). {FIX}"
                raise HeinzelError(msg) from exc
            findings = judge(outside, inside)
            holds = all(finding.holds for finding in findings)
            running.note(holds=holds, broken=[finding.name for finding in findings if not finding.holds])
        with self._lock:
            (self._passed.add if holds else self._passed.discard)(facts)
        return Report(
            holds=holds,
            findings=findings,
            fix="" if holds else FIX,
            system=facts.system,
            version=facts.hz,
            rules=facts.rules,
        )


def _facts(toolchains: Sequence[Path], program: macos.Program | None) -> Facts:
    """What is true now of everything a proof depends on."""
    measured = program.measured() if program else None
    system = macos.system_version()
    return Facts(__version__, system, macos.rules_digest(len(toolchains)), tuple(toolchains), measured)
