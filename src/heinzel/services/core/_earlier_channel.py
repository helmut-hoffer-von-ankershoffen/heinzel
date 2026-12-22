"""The one place that knows the name under which hz stored the channel Dev up to 0.9.99: `edge`.

A computer that followed it keeps its channel: every read translates the word, and the first web server of a newer hz,
or the next `hz system update`, writes `dev` into the user's settings file. That happens only once the newer hz runs for
good: an update that is put back leaves the file as the older hz wrote it. The environment variable
`HZ_UPDATE_CHANNEL` and files hz does not write are translated and stay as they are.

End: an update can start from any version since 0.9.66 (ADR 0180), so such a file can turn up at any time until then.
Delete this file and what calls it in the release that raises that floor to 0.9.100 or later.
"""

from collections.abc import Callable, Mapping

from heinzel.services.core._config import Config
from heinzel.spec._config import KERNEL_SECTION

EARLIER = "edge"
NAME = "dev"
KEY = "update_channel"


def channel(value: object) -> object:
    """`value`, or Dev's name now when it is the earlier one."""
    return NAME if value == EARLIER else value


def rewrite(config: Config, write: Callable[[str, object], object]) -> bool:
    """Store Dev under its name now when the user's own file still has the earlier one; whether it did.

    `write` is `ConfigEditor.write`, which locks the file and keeps its comments; what it raises passes through.
    """
    user = next((content for file, content in config.reread().layers if file.scope == "user"), None)
    table = {} if user is None else Config(files=(), data=user).section(KERNEL_SECTION)
    if table.get(KEY) != EARLIER:
        return False
    write(f"{KERNEL_SECTION}.{KEY}", NAME)
    return True


def seen(plan: Mapping[str, object], key: str) -> str | None:
    """`key` of the updater's saved plan (`seen_version`, `seen_digest`), also as earlier versions named it.

    Forgetting it would turn a release wheel that hz itself chose on Dev into a person's pin, which never updates.
    """
    value = plan.get(key, plan.get({"seen_version": "edge_seen", "seen_digest": "edge_seen_digest"}[key]))
    return value if isinstance(value, str) else None


__all__ = ["channel", "rewrite", "seen"]
