"""Which tasks run on a trigger, for the lists of other modules: what one is called, and which Heinzels have some.

When such a task ran says that something turned, such as that somebody came home (ADR 0264). So the file of costs holds
no title of one, and the background service tells no agent when it woke such a Heinzel.

A file of its own, which no published hz has loaded (ADR 0180).
"""


class TriggerTasks:
    """The tasks on a trigger; the module with the Heinzels provides it.

    A base class rather than a protocol, so the kernel injects it by type like any other service.
    """

    def sessions(self) -> frozenset[str] | None:
        """The Heinzels that have such a task, or once had a run of one; None when nobody can tell now."""
        raise NotImplementedError

    def titles(self) -> dict[str, str]:
        """What these tasks are called, by the id of the Heinzel's chat, `/` and that of the task: for the person."""
        raise NotImplementedError


__all__ = ["TriggerTasks"]
