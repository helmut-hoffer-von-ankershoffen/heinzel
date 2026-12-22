"""The one place that knows the name under which hz stored the channel Dev up to 0.9.99: `edge`.

A computer that followed it keeps its channel: every read translates the word, in the settings file, in
`HZ_UPDATE_CHANNEL` and in the updater's saved plan. Only an hz that is installed for good writes `dev` into the user's
settings file and drops the plan's earlier names (`updater._earlier_names`). Until then the older hz can still come
back by itself, and it knows only the earlier ones. The variable and files hz does not write stay as they are.

End: an update can start from any version since 0.9.66 (ADR 0180), so such a file can turn up at any time until then.
Delete this file and what calls it in the release that raises that floor to 0.9.100 or later.
"""

from collections.abc import Mapping

from heinzel.services.core._config import Config
from heinzel.spec._config import KERNEL_SECTION

EARLIER = "edge"
NAME = "dev"
KEY = "update_channel"
_PLAN = {"seen_version": "edge_seen", "seen_digest": "edge_seen_digest"}
"""The updater's saved plan: each key that was renamed, with its earlier name."""


def channel(value: object) -> object:
    """`value`, or Dev's name now when it is the earlier one."""
    return NAME if value == EARLIER else value


def stored(config: Config) -> bool:
    """Whether the user's own settings file, read again now, still has the earlier name."""
    user = next((content for file, content in config.reread().layers if file.scope == "user"), None)
    return user is not None and Config(files=(), data=user).section(KERNEL_SECTION).get(KEY) == EARLIER


def seen(plan: Mapping[str, object], key: str) -> str | None:
    """`key` of the updater's saved plan (`seen_version`, `seen_digest`), also as earlier versions named it.

    Forgetting it would turn a release wheel that hz itself chose on Dev into a person's pin, which never updates.
    """
    value = plan.get(key, plan.get(_PLAN[key]))
    return value if isinstance(value, str) else None


def in_plan(plan: Mapping[str, object]) -> bool:
    """Whether a saved plan has the earlier names, so an earlier hz wrote it or can still come back to read it."""
    return any(name in plan for name in _PLAN.values())


def beside(plan: Mapping[str, object]) -> dict[str, object]:
    """`plan` with the earlier names beside the ones now, for an earlier hz that is put back."""
    return {**plan, **{earlier: plan[now] for now, earlier in _PLAN.items()}}


__all__ = ["EARLIER", "KEY", "NAME", "beside", "channel", "in_plan", "seen", "stored"]
