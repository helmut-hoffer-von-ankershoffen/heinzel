"""The operations no chat may do, even with the person's confirmation (ADR 0045); they run them in a terminal.

The chat's cards refuse them (`heinzel.modules.system.runner.chat._policy`), and a Heinzel's run is not offered them in
the first place: nobody is there to be told what to type instead (ADR 0197).

A file of its own, which no published hz has loaded (ADR 0180).
"""

from heinzel.services.core._guarded_settings import canonical

NOT_FROM_A_CHAT = frozenset(
    {
        ("org", "sync"),
        ("system", "channel"),
        ("system", "keep"),
        ("system", "update"),
        ("team", "adopt"),
        ("team", "join"),
        ("team", "new"),
        ("ui", "install"),
        ("ui", "restart"),
        ("ui", "uninstall"),
        ("system.agent", "install"),
        ("system.agent", "uninstall"),
        ("system.config", "init"),
        ("system.credential", "remove"),
        ("system.credential", "set"),
        ("system.daemon", "install"),
        ("system.daemon", "resume"),
        ("system.daemon", "uninstall"),
        ("system.plugin", "add"),
        ("system.plugin", "add-extra"),
        ("system.plugin", "bind"),
        ("system.plugin", "disable"),
        ("system.plugin", "enable"),
        ("system.plugin", "new"),
        ("system.plugin", "refresh"),
        ("system.plugin", "remove"),
        ("system.plugin", "repair"),
        ("system.plugin", "restore"),
        ("system.plugin", "unbind"),
    }
)
"""Operations that install code, store secrets, schedule runs or write a guarded setting under another name. A new write
an agent head offers is either here or reviewed as harmless in `tests/unit/modules/runner_chat_limits_test.py`."""
NEVER = frozenset((canonical(module), canonical(operation)) for module, operation in NOT_FROM_A_CHAT)

__all__ = ["NEVER", "NOT_FROM_A_CHAT"]
