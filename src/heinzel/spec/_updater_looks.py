"""What the updater knows of each plugin's releases, and the way to ask it for a look now.

Only the running web server looks for releases and knows when it does so next. `system.plugin` lists this beside each
plugin; `system` provides the service, which asks the verified web server over its private control socket, and the web
server itself puts its own schedule in its place. Asking changes only when the next look is: what it finds installs, or
waits, by the updater's own rules (channel, waiting time, pins, a calm moment), as after every other look.
"""

import json
from collections.abc import Callable, Mapping
from typing import Annotated, Final

from pydantic import AfterValidator, AwareDatetime, Field, JsonValue, ValidationError

from heinzel.spec._errors import HeinzelError
from heinzel.spec._model import BaseModel

READ: Final = "plugin-looks"
"""The control command that only reads."""
ASK: Final = "plugin-look"
"""The control command that asks for a look now."""
UNKNOWN: Final = "The web server, which looks for new releases, did not answer. `hz ui status` says how it is."
_ROOM: Final = 12 * 1024
"""An answer larger than this leaves out why releases wait: the control socket carries 16 KiB."""
_LINE: Final = 1024
_PLUGINS: Final = 1000


def _plain(text: str) -> str:
    if not text or not text.isprintable():
        msg = "not one plain line"
        raise ValueError(msg)
    return text


def _here(moment: AwareDatetime) -> AwareDatetime:
    try:
        moment.astimezone()  # past this computer's calendar it can't be printed, so it is never trusted
    except OSError as exc:  # OverflowError and ValueError are told by themselves
        raise ValueError(str(exc)) from exc
    except OverflowError as exc:
        raise ValueError(str(exc)) from exc
    return moment


Line = Annotated[str, Field(max_length=_LINE), AfterValidator(_plain)]
Moment = Annotated[AwareDatetime, AfterValidator(_here)]


class PluginOffer(BaseModel):
    """What the last look found for one plugin."""

    offered: Line | None = Field(default=None, description="The newest version found on this channel, if it is newer.")
    waits: Line | None = Field(default=None, description="Why it is not installed yet, in plain words.")


class PluginLooks(BaseModel):
    """The updater's looks for plugin releases: when, with what outcome, and what they found."""

    last_look: Moment | None = Field(default=None, description="When it last looked; none before the first look.")
    look_error: Line | None = Field(default=None, description="Why the last look failed; none when it went well.")
    next_look: Moment | None = Field(default=None, description="When it looks next.")
    no_look: Line | None = Field(default=None, description="Why no next look is known.")
    asked: bool = Field(default=False, description="Whether this request brought the next look forward.")
    plugins: dict[str, PluginOffer] = Field(
        default_factory=dict[str, PluginOffer], max_length=_PLUGINS, description="Each plugin with something to say."
    )

    def answer(self) -> dict[str, JsonValue]:
        """This as the control socket carries it."""
        said = self.model_dump(mode="json", exclude_none=True)
        if len(json.dumps(said)) > _ROOM:
            offers = {name: PluginOffer(offered=one.offered) for name, one in self.plugins.items() if one.offered}
            said = self.model_copy(update={"plugins": offers}).model_dump(mode="json", exclude_none=True)
        return said


class UpdaterLooks:
    """Reads what the updater knows of plugin releases and asks it to look now; it never installs anything itself."""

    def __init__(self, send: Callable[[str], Mapping[str, JsonValue] | None]) -> None:
        """`send` gives `READ` or `ASK` to the running web server and returns its answer; None when there is none."""
        self._send = send

    def read(self) -> PluginLooks:
        """What the updater knows now; `no_look` says so when it can't be asked."""
        return self._answered(READ) or PluginLooks(no_look=UNKNOWN)

    def look(self) -> PluginLooks:
        """Bring the next look forward to now; `asked` is false when the last one was a moment ago.

        Raises:
            HeinzelError: If the updater can't be asked, or does not look at all here.
        """
        answer = self._answered(ASK)
        if answer is None:
            raise HeinzelError(UNKNOWN)
        if answer.no_look is not None and not answer.asked:
            msg = f"hz does not look for releases now. {answer.no_look}"
            raise HeinzelError(msg)
        return answer

    def _answered(self, command: str) -> PluginLooks | None:
        said = self._send(command)
        if said is None:
            return None
        try:
            return PluginLooks.model_validate(said)
        except ValidationError:
            return None
