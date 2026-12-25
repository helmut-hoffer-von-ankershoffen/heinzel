"""What `hz system doctor fix` repairs: the installation, the daemon and the web service, in one guided order.

The doctor walks the checks a provider lists, in order. Each check looks at the machine and answers with what is
wrong now (a `RepairFinding`), or None when that part is healthy. A finding says in plain words what is wrong, what
its fix does, and either does it (`apply`) or tells the person where only they can act (`person`). The doctor asks
before each change, runs it and looks again; it never claims a fix it did not observe.

Only the module that owns these parts provides the port; the doctor resolves it by type, so neither imports the
other. `heinzel.kernel._lifecycle_repair` is the published path of this very module.
"""

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field

from heinzel.spec._errors import HeinzelError
from heinzel.spec._published import publish_namespace as _publish_namespace


@dataclass(frozen=True, slots=True)
class PersonAction:
    """A step only the person can take, such as a switch in System Settings: where to click, and what opens it."""

    instructions: str
    open_url: str | None = None
    """A settings pane the doctor may open for them (`x-apple.systempreferences:...`); None when there is none."""


@dataclass(frozen=True, slots=True)
class RepairFinding:
    """What one check found wrong now, and its fix."""

    check: str
    """The check's name, as the report shows it: `installation continuity`."""
    problem: str
    """What is wrong, in plain words."""
    action: str
    """What the fix does, in plain words: `Remove the marker`."""
    apply: Callable[[], str] | None = None
    """Does the fix and says what it did; raises `HeinzelError` (or `NeedsPersonError`) when it can't."""
    automatic: bool = False
    """Safe to apply without a person (`--yes`, or no terminal): it only removes doubt, never changes software."""
    person: PersonAction | None = None
    """Where only the person can act; the doctor then waits for them and looks again."""
    goes_on: str = ""
    """When hz itself is at work on it, so nothing is broken: that it ends by itself, and when, in plain words. A fix
    is then at most a wait. After one that worked, the same finding is the next step of that work and no repair that
    failed; a wait in vain is one, for nobody knows then whether hz still works or hangs."""


class NeedsPersonError(HeinzelError):
    """A fix stopped where only the person can act, such as a background item that macOS blocks by policy."""

    def __init__(self, message: str, person: PersonAction) -> None:
        """`message` says what stopped; `person` where they act."""
        super().__init__(message)
        self.person = person


@dataclass(frozen=True, slots=True)
class LifecycleRepair:
    """The ordered checks of the parts the doctor can repair, each with its name and a look at the machine."""

    checks: tuple[tuple[str, Callable[[], RepairFinding | None]], ...]
    needs: Mapping[str, tuple[str, ...]] = field(default_factory=dict[str, tuple[str, ...]])
    """For a check, the earlier checks that must end healthy or fixed first; else it is `blocked-by` them."""
    watch: Callable[[], list[str]] | None = None
    """What the background watcher looks at every few minutes (`hz system doctor heal`): the problems, in plain words,
    that warrant the automatic repairs; empty when the background services are healthy. None: nothing to watch."""
    left: Callable[[], bool] | None = None
    """Whether an installation change ended half way, its process provably gone: then the repair need not wait."""


# The kernel path stays the home of every class and function (pickles, resident processes).
_publish_namespace(globals(), "heinzel.kernel._lifecycle_repair")
