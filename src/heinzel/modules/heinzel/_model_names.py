"""What a model and an effort are called for a person: “Sonnet 5.6”, “Extra high” (ADR 0227).

Claude Code takes the family alone, `sonnet`, and runs the newest model it knows of it. Which one that was, hz reads
from its answers and keeps, so that the number stands beside the name before the next question.

A file of its own, which no published hz has loaded (ADR 0180).
"""

import contextlib
import json
import re
from pathlib import Path
from typing import TYPE_CHECKING, Final, cast

from pydantic import Field

from heinzel.kernel import Effort
from heinzel.spec._model import BaseModel

if TYPE_CHECKING:
    from heinzel.modules.heinzel._session_models import BackendBinding, SessionMessage
    from heinzel.modules.heinzel._turn_use import TurnUse

EFFORT_TITLES: Final[dict[Effort, str]] = {
    "low": "Low",
    "medium": "Medium",
    "high": "High",
    "xhigh": "Extra high",
    "max": "Max",
}
_CLAUDE: Final = re.compile(r"claude-(?P<family>[a-z]+)-(?P<major>\d{1,2})(?:-(?P<minor>\d{1,2}))?(?:-\d{8})?")
_SEEN: Final = "claude-models.json"


class RanOn(BaseModel):
    """What an answer ran on, or the next one runs on, in the words of a person."""

    model: str = Field(description="The model, as the AI calls it.")
    title: str = Field(description="Its name for a person, e.g. `Sonnet 5.6`.")
    effort: Effort | None = Field(default=None, description="How hard it thinks; none when it takes no effort.")
    effort_title: str | None = Field(default=None, description="That in words, e.g. `Extra high`.")


class TalkAsk(BaseModel):
    """What a Heinzel asks about the talk: another model, or to think harder than High."""

    would: RanOn = Field(description="What its answers would run on after a yes.")
    today: RanOn | None = Field(default=None, description="What they run on today, when that was known.")
    line: str = Field(default="", description="One plain line on what the other model is good for.")


def ran_on(model: str, title: str, effort: Effort | None) -> RanOn:
    """The model and the effort, each with its words."""
    return RanOn(
        model=model, title=title, effort=effort, effort_title=EFFORT_TITLES[effort] if effort is not None else None
    )


def of_reply(binding: "BackendBinding | None", used: "TurnUse | None") -> RanOn | None:
    """What an answer ran on, from its record: the model that wrote it, which its AI may have taken for another one."""
    asked = binding.model if binding is not None else None
    wrote = used.model if used is not None else None
    model = wrote or asked
    if model is None:
        return None
    own = binding.title if binding is not None and asked is not None and model.startswith(asked) else None
    return ran_on(model, own or title_of(model), binding.effort if binding is not None else None)


def with_run(message: "SessionMessage", seq: int) -> "SessionMessage":
    """A stored answer at its place in the journal, with what it ran on."""
    # In an hz that has just updated itself the message is still of the class it started with, without `used`.
    ran = of_reply(message.backend_binding, getattr(message, "used", None))
    return type(message).model_validate({**message.model_dump(), "seq": seq, "ran_on": ran})


def short(title: str) -> str:
    """The name of a model without the name of its house, which stands in Settings: “Sonnet 5.6”."""
    return title.removeprefix("Claude ") or title


def title_of(model: str) -> str:
    """The name of a model that comes without one: `claude-haiku-5-5-20261007` and `haiku` are “Haiku 5.5”, “Haiku”."""
    if (said := _CLAUDE.fullmatch(model)) is None:
        return model.title() if model.isalpha() else model
    number = said["major"] + (f".{said['minor']}" if said["minor"] else "")
    return f"{said['family'].title()} {number}"


def _family(model: str) -> str | None:
    said = _CLAUDE.fullmatch(model)
    return said["family"] if said is not None else None


def seen(folder: Path) -> dict[str, str]:
    """The model that answered last of each family through Claude Code; nothing where none has yet."""
    try:
        kept: object = json.loads((folder / _SEEN).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    pairs = cast("dict[object, object]", kept).items() if isinstance(kept, dict) else ()
    return {str(family): model for family, model in pairs if isinstance(model, str) and _family(model) == family}


def remember(folder: Path, model: str | None) -> None:
    """Keep which model of its family answered; the answer never suffers from it."""
    if model is None or (family := _family(model)) is None:
        return
    known = seen(folder)
    if known.get(family) == model:
        return
    with contextlib.suppress(OSError):
        folder.mkdir(parents=True, exist_ok=True, mode=0o700)
        fresh = folder / f".{_SEEN}.new"
        fresh.write_text(json.dumps({**known, family: model}), encoding="utf-8")
        fresh.replace(folder / _SEEN)
