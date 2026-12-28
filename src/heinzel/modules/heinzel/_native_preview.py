"""What a widget will look like on the person's devices, and the press that puts it there or takes it off (ADR 0249).

The press counts for the very design that was shown: its digest comes back with it, and another design asks again.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._artifact_journal",
    "heinzel.modules.heinzel._artifact_refresh",
    "heinzel.modules.heinzel._artifact_view",
    "heinzel.modules.heinzel._job_operations",
    "heinzel.modules.heinzel._native_card",
    "heinzel.modules.heinzel._native_pictures",
    "heinzel.modules.heinzel._native_repeat",
    "heinzel.modules.heinzel._native_tree",
]

import base64
import contextlib
import hashlib
import json
from datetime import UTC, datetime
from typing import Annotated, Final, get_args

from pydantic import Field
from rich.console import RenderableType
from rich.text import Text

from heinzel import CurrentUser, HeinzelError, Module
from heinzel.kernel import Kernel
from heinzel.modules.heinzel._artifact_journal import NO_ARTIFACT, ArtifactJournal, Kept
from heinzel.modules.heinzel._artifact_models import Artifact, ArtifactId, Given, Place
from heinzel.modules.heinzel._artifact_refresh import keep_page
from heinzel.modules.heinzel._artifact_view import person_only
from heinzel.modules.heinzel._job_operations import HEADS, Identity
from heinzel.modules.heinzel._job_operations import _pressed as pressed  # pyright: ignore[reportPrivateUsage] - an older hz that updates itself lacks a public name
from heinzel.modules.heinzel._native_card import Cards, DeviceCard, is_german
from heinzel.modules.heinzel._native_pictures import Pictures
from heinzel.modules.heinzel._native_repeat import FEATURE, stopped
from heinzel.modules.heinzel._native_tree import walk
from heinzel.modules.heinzel._session_crud import SessionCrud
from heinzel.services.core._user_features import users_feature_enabled
from heinzel.spec._model import BaseModel

_CHANGED: Final = "The widget was changed meanwhile; look at it again"
_OFF: Final = "Widgets from your Heinzels are switched off. The switch is in Settings, under Heinzels"


_LOCKED: Final = {
    False: "On the Lock Screen this widget hides private values. Swiping right on a locked iPhone can still show it: "
    "turn that off in Settings, Face ID & Passcode, Allow Access When Locked, Today View.",
    True: "Auf dem Sperrbildschirm verbirgt dieses Widget private Werte. Wer auf einem gesperrten iPhone nach rechts "
    "wischt, sieht es trotzdem: Das schaltest du aus in den Einstellungen, Face ID & Code, Im Sperrzustand Zugriff "
    "erlauben, Heute-Ansicht.",
}


class CardPreview(BaseModel):
    """A widget as the devices draw it, for the page to draw."""

    card: DeviceCard = Field(description="What a device gets.")
    design: str = Field(description="The design you see; your press counts for this one alone.")
    addresses: list[str] = Field(default_factory=list[str], description="Every address a press on it opens.")
    on_devices: bool = Field(description="Whether it is on your devices now.")
    note: str = Field(default="", description="What to know of a widget with something private on it.")
    pictures: dict[str, str] = Field(default_factory=dict[str, str], description="Its pictures, in base64.")


def design_of(artifact: Artifact) -> str:
    """The digest of everything a press agrees to; a value that is said anew is no other design."""
    shows = artifact.shows.kind if isinstance(artifact.shows, Given) else artifact.shows.model_dump(mode="json")
    native = artifact.native.model_dump(mode="json") if artifact.native is not None else None
    return hashlib.sha256(json.dumps([artifact.title, shows, native], sort_keys=True).encode()).hexdigest()


def addresses_of(card: DeviceCard) -> list[str]:
    """Every address the card leads to, now and later, each once."""
    found = list[str]()
    for faces in (card.faces, *(each.faces for each in card.later)):
        for face in faces.values():
            if not isinstance(face, dict):
                continue
            root = face.get("root")
            leads = [each.get("to") for each in walk({**root})] if isinstance(root, dict) else []
            found += [str(each) for each in (face.get("opens"), *leads) if str(each).startswith("https://")]
    return list(dict.fromkeys(found))


def _find(service: SessionCrud, session_id: str, artifact_id: str) -> Kept:
    for each in ArtifactJournal(service).kept(session_id):
        if each.artifact.artifact_id == artifact_id:
            return each
    raise HeinzelError(NO_ARTIFACT)


def _preview(service: SessionCrud, kernel: Kernel, session_id: str, artifact_id: str) -> CardPreview:
    kept = _find(service, session_id, artifact_id)
    name = service.snapshot(session_id, limit=1).name[:128]
    made, drawn = Cards(kernel, service).made(session_id, name, kept), dict[str, str]()
    card = made.card
    for each, path in made.pictures.items():
        with contextlib.suppress(HeinzelError, OSError):  # then its words stand there
            drawn[each] = base64.b64encode(Pictures(kernel).drawn(path)).decode()
    return CardPreview(
        card=card,
        note=_LOCKED[is_german(kept.artifact)] if card.private else "",
        pictures=drawn,
        design=design_of(kept.artifact),
        addresses=addresses_of(card),
        on_devices="device" in kept.artifact.places,
    )


def _render(result: CardPreview) -> RenderableType:
    where = "on your devices" if result.on_devices else "not on your devices"
    return Text(f"{result.card.title}: {', '.join(result.card.faces)}; {where}")


def register_native_preview(module: Module) -> None:
    """Declare the look at a widget and the press for the devices; no agent has them."""

    @module.operation(private=True, heads=HEADS, audience="everyday", render=_render)
    def device_preview(
        service: SessionCrud, kernel: Kernel, current: CurrentUser, session_id: Identity, artifact_id: ArtifactId
    ) -> CardPreview:
        """Show how a widget looks on your iPhone, iPad and the Mac's desktop.

        Raises:
            HeinzelError: If an agent asks, or there is no such widget.
        """
        person_only(current)
        return _preview(service, kernel, session_id, artifact_id)

    @module.operation(private=True, read_only=False, heads=HEADS, audience="everyday", agents="never", render=_render)
    def put_on_devices(  # noqa: PLR0913, PLR0917 - which widget, as you saw it, and whether it shall be there
        service: SessionCrud,
        kernel: Kernel,
        current: CurrentUser,
        session_id: Identity,
        artifact_id: ArtifactId,
        design: Annotated[str, Field(max_length=80, description="The design you saw in the preview.")],
        on: Annotated[bool, Field(description="Yes, onto your devices; or off them.")],
    ) -> CardPreview:
        """Put a widget on your iPhone, iPad and the Mac's desktop as you see it, or take it off them.

        Raises:
            HeinzelError: If it isn't you in the app, widgets are switched off, or this one was changed meanwhile.
        """
        pressed(current)
        if on and not users_feature_enabled(FEATURE):
            raise HeinzelError(_OFF)

        def change(now: Artifact) -> Artifact:
            if on and design_of(now) != design:
                raise HeinzelError(_CHANGED)
            there: set[Place] = {*now.places, "device"} if on else {each for each in now.places if each != "device"}
            came = datetime.now(UTC) if on and "device" not in now.places else now.device_at
            places = [each for each in get_args(Place) if each in there]
            return now.model_copy(update={"places": places, "device_at": came})

        ArtifactJournal(service).change(session_id, artifact_id, change)
        return _preview(service, kernel, session_id, artifact_id)

    @module.operation(private=True, read_only=False, heads=HEADS, audience="everyday", agents="never", render=_render)
    def stop_device_readings(
        service: SessionCrud, kernel: Kernel, current: CurrentUser, session_id: Identity, artifact_id: ArtifactId
    ) -> CardPreview:
        """Stop what hz reads again by itself for a widget on your devices; it stays there as it is.

        Raises:
            HeinzelError: If it isn't you in the app, or there is no such widget.
        """
        pressed(current)
        after = ArtifactJournal(service).change(session_id, artifact_id, stopped)
        keep_page(kernel, service, session_id, after)
        return _preview(service, kernel, session_id, artifact_id)


__all__ = ["CardPreview", "addresses_of", "design_of", "register_native_preview"]
