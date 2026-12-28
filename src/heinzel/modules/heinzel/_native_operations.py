"""The cards on the person's devices: their list, one card, its pictures, and one press on it (ADR 0249).

Only what stands on `device` of a living Heinzel is here; everything else is gone for whoever asks, by the same words. A
press changes the card's own small memory or has hz repeat readings that have a yes for that, and nothing else.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._artifact_journal",
    "heinzel.modules.heinzel._artifact_models",
    "heinzel.modules.heinzel._artifact_view",
    "heinzel.modules.heinzel._job_operations",
    "heinzel.modules.heinzel._native_card",
    "heinzel.modules.heinzel._native_look",
    "heinzel.modules.heinzel._native_memory",
    "heinzel.modules.heinzel._native_pictures",
    "heinzel.modules.heinzel._native_repeat",
]

import base64
import contextlib
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Annotated, Final, Literal

from pydantic import Field
from rich.console import RenderableType
from rich.text import Text

from heinzel import CurrentUser, HeinzelError, Module
from heinzel.kernel import Kernel
from heinzel.modules.heinzel._artifact_journal import ArtifactJournal, Kept
from heinzel.modules.heinzel._artifact_models import Page
from heinzel.modules.heinzel._artifact_view import person_only
from heinzel.modules.heinzel._job_operations import HEADS, owner_only
from heinzel.modules.heinzel._native_card import Cards, DeviceCard, Made
from heinzel.modules.heinzel._native_look import look_again
from heinzel.modules.heinzel._native_memory import after_press, is_new, is_too_often, keep_memory, remembered
from heinzel.modules.heinzel._native_models import Face
from heinzel.modules.heinzel._native_pictures import Pictures
from heinzel.modules.heinzel._native_repeat import note_asked
from heinzel.modules.heinzel._session_crud import SessionCrud
from heinzel.spec._model import BaseModel

if TYPE_CHECKING:
    from pathlib import Path

MAX_CARDS: Final = 60
CHOSEN: Final = 4
"""So many of the newest cards stand where the person lets their Heinzels choose."""
_LOOK_EVERY: Final = timedelta(minutes=1)

CardId = Annotated[str, Field(pattern=r"^[A-Za-z0-9_-]{1,80}$", description="The card, as the list names it.")]
Refusal = Literal["gone", "empty", "changed", "often"]
GONE: Final = "gone"
EMPTY: Final = "empty"
CHANGED: Final = "changed"
OFTEN: Final = "often"


class CardRefusedError(HeinzelError):
    """A card that isn't there, or a press that doesn't count; `why` is all a device hears."""

    def __init__(self, why: Refusal) -> None:
        """Keep the one word."""
        super().__init__(_WORDS[why])
        self.why: Refusal = why


_WORDS: Final[dict[Refusal, str]] = {
    "gone": "There is no such widget on your devices",
    "empty": "Your Heinzels have made no widget for this place yet",
    "changed": "The widget was changed meanwhile; look at it again",
    "often": "That was often; wait a minute",
}


class CardLine(BaseModel):
    """One card in the list that a device offers."""

    id: str = Field(description="Which card it is.")
    title: str = Field(description="What it is called.")
    maker: str = Field(description="The Heinzel that made it.")
    faces: list[Face] = Field(description="The sizes it has.")
    revision: str = Field(description="Another one whenever anything of it is another.")
    private: bool = Field(description="Whether something in it is hidden on a locked device.")
    chosen: bool = Field(description="Whether it stands where the person lets their Heinzels choose.")


class DeviceCards(BaseModel):
    """The cards on the person's devices, the one that came last first."""

    cards: list[CardLine] = Field(default_factory=list[CardLine], description="One line for each.")


class CardPicture(BaseModel):
    """One picture of a card."""

    jpeg: str = Field(description="The picture, in base64.")


class DeviceShelf:
    """The cards that stand on the devices of one owner."""

    def __init__(self, kernel: Kernel, crud: SessionCrud) -> None:
        """Keep the workspace and the store."""
        self._kernel, self._crud, self._cards = kernel, crud, Cards(kernel, crud)
        self._journal = ArtifactJournal(crud)

    @property
    def _state(self) -> "Path":
        return self._kernel.settings.state_dir

    def _standing(self) -> list[tuple[str, Kept]]:
        """Each card with its Heinzel; the journal has none of a retired one."""
        found = list[tuple[str, Kept]]()
        for head in self._crud.repository.heads():
            if head.problem:
                continue
            with contextlib.suppress(HeinzelError, OSError):
                kept = self._journal.kept(head.session)
                found += [(head.session, each) for each in kept if "device" in each.artifact.places]
        came = {each.artifact.artifact_id: each.artifact.device_at or each.artifact.made_at for _, each in found}
        return sorted(found, key=lambda one: came[one[1].artifact.artifact_id], reverse=True)[:MAX_CARDS]

    def _made(self, session: str, kept: Kept) -> Made:
        return self._cards.made(session, self._crud.snapshot(session, limit=1).name[:128], kept)

    def _all(self) -> Iterator[Made]:
        """Every card that can be made; a broken one takes no other with it.

        Yields:
            Each card, the newest first.
        """
        for session, kept in self._standing():
            with contextlib.suppress(HeinzelError, OSError):
                yield self._made(session, kept)

    def listed(self) -> DeviceCards:
        """The list for the picker."""
        lines = [
            CardLine(
                id=each.card.id,
                title=each.card.title,
                maker=each.card.maker,
                faces=list(each.card.faces),
                revision=each.card.revision,
                private=each.card.private,
                chosen=place < CHOSEN,
            )
            for place, each in enumerate(self._all())
        ]
        return DeviceCards(cards=lines)

    def _find(self, artifact_id: str) -> tuple[str, Kept]:
        for session, kept in self._standing():
            if kept.artifact.artifact_id == artifact_id:
                return session, kept
        raise CardRefusedError(GONE)

    def card(self, artifact_id: str, place: int | None) -> DeviceCard:
        """One card, by its id or by its place among the newest.

        Raises:
            CardRefusedError: If there is none.
        """
        standing = self._standing() if place is not None else []
        if place is not None and place > len(standing):
            raise CardRefusedError(EMPTY)
        session, kept = standing[place - 1] if place is not None else self._find(artifact_id)
        note_asked(self._state, session, kept.artifact.artifact_id)
        return self._made(session, kept).card

    def picture(self, name: str) -> bytes:
        """A picture that a card on a device shows now.

        Raises:
            CardRefusedError: If no card does.
        """
        for each in self._all():
            if (path := each.pictures.get(name)) is not None:
                try:
                    return Pictures(self._kernel).drawn(path)
                except (HeinzelError, OSError):
                    break
        raise CardRefusedError(GONE)

    def press(self, artifact_id: str, revision: str, key: str, press: str) -> DeviceCard:
        """Let one press count, once, and give the card back as it is then.

        What the button does is what hz has under this key; a device says only which one. `revision` is what the person
        saw: an older card counts as long as its button does the same, which its key says.

        Raises:
            CardRefusedError: If there is no such card or button, or the card is pressed too often.
        """
        del revision
        session, _ = self._find(artifact_id)
        look = False
        with self._crud.repository.control_writer(session):
            session, kept = self._find(artifact_id)  # again: it may have been taken away meanwhile
            now, memory = datetime.now(UTC), remembered(self._state, session, artifact_id)
            made, before = self._made(session, kept), is_new(memory, press)
            if before is not None:
                if before.key != key:
                    raise CardRefusedError(CHANGED)
                return made.card
            if (effect := made.presses.get(key)) is None:
                raise CardRefusedError(CHANGED)
            if is_too_often(memory, now):
                raise CardRefusedError(OFTEN)
            look = effect.do == "look" and (memory.looked is None or now - memory.looked >= _LOOK_EVERY)
            after = after_press(memory, self._cards.memory_of(kept), effect, press, now, looks=look)
            keep_memory(self._state, session, artifact_id, after)
        if look and isinstance(kept.artifact.shows, Page):
            look_again(self._kernel, self._crud, session, kept)
        return self._made(session, kept).card


def _render(result: DeviceCards) -> RenderableType:
    lines = [f"{each.title}  ({each.maker}; {', '.join(each.faces)})" for each in result.cards]
    return Text(
        "\n".join(lines) or "Nothing stands on your devices yet. Ask a Heinzel: “make a widget for my iPhone …”."
    )


def _render_card(result: DeviceCard) -> RenderableType:
    return Text(f"{result.title}  ({result.maker}; {', '.join(result.faces)})")


def _render_picture(result: CardPicture) -> RenderableType:
    return Text(f"A picture of {len(result.jpeg) * 3 // 4} bytes")


def register_native_operations(module: Module) -> None:
    """Declare what the person's own devices ask for; no agent has it."""

    @module.operation(private=True, heads=HEADS, audience="everyday", render=_render)
    def device_cards(service: SessionCrud, current: CurrentUser, kernel: Kernel) -> DeviceCards:
        """List the widgets your Heinzels made for your iPhone, iPad and the Mac's desktop.

        Raises:
            HeinzelError: If an agent asks.
        """
        person_only(current)
        return DeviceShelf(kernel, service).listed()

    @module.operation(private=True, heads=HEADS, audience="everyday", render=_render_card)
    def device_card(
        service: SessionCrud,
        current: CurrentUser,
        kernel: Kernel,
        card_id: CardId = "none",
        place: Annotated[int | None, Field(ge=1, le=CHOSEN, description="In place of the id: the newest is 1.")] = None,
    ) -> DeviceCard:
        """Show one of these widgets as a device draws it.

        Raises:
            HeinzelError: If an agent asks, or there is no such widget.
        """
        person_only(current)
        return DeviceShelf(kernel, service).card(card_id, place)

    @module.operation(private=True, heads=HEADS, audience="everyday", render=_render_picture)
    def device_picture(service: SessionCrud, current: CurrentUser, kernel: Kernel, picture_id: CardId) -> CardPicture:
        """Show a picture that one of these widgets has.

        Raises:
            HeinzelError: If an agent asks, or no widget has it.
        """
        person_only(current)
        return CardPicture(jpeg=base64.b64encode(DeviceShelf(kernel, service).picture(picture_id)).decode())

    @module.operation(
        private=True, read_only=False, heads=HEADS, audience="everyday", agents="never", render=_render_card
    )
    def press_device_card(  # noqa: PLR0913, PLR0917 - which button of which card, and the id of this press
        service: SessionCrud,
        current: CurrentUser,
        kernel: Kernel,
        card_id: CardId,
        revision: Annotated[str, Field(max_length=80, description="The card as you saw it.")],
        key: Annotated[str, Field(pattern=r"^[A-Za-z0-9_-]{1,80}$", description="The button.")],
        press: Annotated[
            str, Field(pattern=r"^[A-Za-z0-9_-]{8,80}$", description="An id of this press; the same one counts once.")
        ],
    ) -> DeviceCard:
        """Press a button of one of these widgets: it counts on the widget itself, and does nothing else.

        Raises:
            HeinzelError: If it isn't you, or there is no such button any more.
        """
        owner_only(current)
        return DeviceShelf(kernel, service).press(card_id, revision, key, press)


__all__ = ["CardRefusedError", "DeviceShelf", "register_native_operations"]
