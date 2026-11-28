"""Pure host-manager settlement policy; kernel owns observation and physical actions (ADR 0133)."""


def manager_quiescent(platform: str, loaded: bool, pid: int | None, active: bool) -> bool:
    """Require no execution, and on launchd require the job to be unloaded as well.

    Callers must verify manager identity and file ownership before passing observations.
    This predicate grants no authority to stop a process or delete a definition.
    """
    return not active and pid is None and (platform == "linux" or (platform == "darwin" and not loaded))
