"""What the updater knows of each installed plugin's releases, beside the inventory, and a look asked for now."""

from collections.abc import Callable
from datetime import datetime, timedelta

from packaging.utils import canonicalize_name
from pydantic import Field

from heinzel.modules.system.plugin._models import PluginInfo
from heinzel.spec._model import BaseModel
from heinzel.spec._updater_looks import PluginLooks, PluginOffer, UpdaterLooks

WAIT = timedelta(seconds=60)
"""How long `hz system plugin look` waits for the look it asked for; the look itself goes on in the web server."""
STEP_SECONDS = 0.5


class PluginLook(BaseModel):
    """What came of asking the updater to look for plugin releases now."""

    looked: bool = Field(description="Whether the look asked for is over; if not, it goes on in the web server.")
    message: str = Field(description="What happened, in one plain message.")
    last_look: datetime | None = Field(default=None, description="When the updater last looked for plugin releases.")
    next_look: datetime | None = Field(default=None, description="When it looks next by itself.")
    look_error: str | None = Field(default=None, description="Why the last look failed; none when it went well.")
    offered: dict[str, str] = Field(
        default_factory=dict[str, str], description="Each plugin with a newer version on this channel, mapped to it."
    )
    waits: dict[str, str] = Field(
        default_factory=dict[str, str], description="Why a plugin's newer version is not installed yet, in plain words."
    )


def with_looks(plugins: list[PluginInfo], looks: UpdaterLooks) -> list[PluginInfo]:
    """`plugins`, each with the version offered to it and the updater's last and next look."""
    if not plugins:
        return plugins
    known = looks.read()
    told: list[PluginInfo] = []
    for plugin in plugins:
        offer = known.plugins.get(canonicalize_name(plugin.distribution), PluginOffer())
        told.append(
            plugin.model_copy(
                update={
                    "offered": offer.offered,
                    "waits": offer.waits,
                    "last_look": known.last_look,
                    "next_look": known.next_look,
                    "look_error": known.look_error,
                    "no_look": known.no_look,
                }
            )
        )
    return told


def look(looks: UpdaterLooks, sleep: Callable[[float], None], wait: timedelta = WAIT) -> PluginLook:
    """Ask the updater for a look now and wait until it is over; what it found installs by the updater's own rules.

    Raises:
        HeinzelError: If the updater can't be asked, or does not look at all here.
    """
    before = looks.read().last_look
    known = looks.look()
    if not known.asked:
        return _told(known, looked=True, message="hz looked less than a minute ago, so it did not look again.")
    for _ in range(round(wait.total_seconds() / STEP_SECONDS)):
        sleep(STEP_SECONDS)
        now = looks.read()
        if now.last_look is not None and now.last_look != before:
            return _told(now, looked=True, message=_found(now))
    return _told(
        known, looked=False, message="hz still looks. `hz system plugin list` says what it found once it is done."
    )


def _found(known: PluginLooks) -> str:
    if known.look_error is not None:
        return f"The look failed: {known.look_error}"
    offered = sum(offer.offered is not None for offer in known.plugins.values())
    if not offered:
        return "hz looked: every plugin has the newest version of this channel."
    news = "one plugin has a newer version" if offered == 1 else f"{offered} plugins have a newer version"
    return f"hz looked: {news}. Nothing was installed by this; hz installs it by itself when its rules allow."


def _told(known: PluginLooks, *, looked: bool, message: str) -> PluginLook:
    return PluginLook(
        looked=looked,
        message=message,
        last_look=known.last_look,
        next_look=known.next_look,
        look_error=known.look_error,
        offered={name: offer.offered for name, offer in known.plugins.items() if offer.offered is not None},
        waits={name: offer.waits for name, offer in known.plugins.items() if offer.offered and offer.waits},
    )
