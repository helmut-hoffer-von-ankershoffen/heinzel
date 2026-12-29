"""“With a sound”: what the person asks of a job, an entry of its schedule or an alert, in one yes or no.

There is no tool that plays anything. The wish goes along with the notification, and hz makes the one short sound of a
notification when it shows it, also while the switch for all notifications is off.

A file of its own, which no published hz has loaded (ADR 0180).
"""

from typing import TYPE_CHECKING, Final

from heinzel import HeinzelError

if TYPE_CHECKING:
    from collections.abc import Mapping

    from pydantic import JsonValue

SOUND: Final["JsonValue"] = {
    "type": "boolean",
    "description": "Only if they spoke of it, like “with a sound”: true makes a sound with each notification it sends, "
    "false makes none any more.",
}
"""How a model sees it at a job."""
WITH: Final = "with a sound"
WITHOUT: Final = "without a sound"


def rings(what: object) -> bool:
    """Whether a job or an entry makes a sound: it was asked for, and there is a notification it can go with.

    An hz in memory may hold one from before there were any.
    """
    return getattr(what, "with_sound", False) is True and getattr(what, "tell", "") != "never"


def refuse_unheard(before: object, fields: "Mapping[str, object]") -> None:
    """Keep nobody waiting for a sound that can't come: `fields` are what changes about `before`.

    Raises:
        HeinzelError: If a sound is asked for and no notification is sent.
    """
    if fields.get("with_sound") is True and (fields.get("tell") or getattr(before, "tell", "")) == "never":
        msg = "It sends no notifications, so no sound can go with them: name tell too, such as every-time"
        raise HeinzelError(msg)


def hearable[T](job: T) -> T:
    """A new job, refused as a changed one is when it would have a sound and no notification to go with it."""
    refuse_unheard(job, {"with_sound": getattr(job, "with_sound", False)})
    return job


__all__ = ["SOUND", "WITH", "WITHOUT", "hearable", "refuse_unheard", "rings"]
