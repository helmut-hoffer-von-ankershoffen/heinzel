"""What your Heinzels made for you, for the app to draw, and what your own hand changes of it (ADR 0238).

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._artifact_journal",
    "heinzel.modules.heinzel._artifact_models",
    "heinzel.modules.heinzel._artifact_pages",
    "heinzel.modules.heinzel._artifact_refresh",
    "heinzel.modules.heinzel._artifact_sources",
    "heinzel.modules.heinzel._artifact_view",
    "heinzel.modules.heinzel._change_models",
    "heinzel.modules.heinzel._job_operations",
    "heinzel.modules.heinzel._session_crud",
]

from typing import Annotated, Any

from pydantic import Field
from rich.console import RenderableType
from rich.text import Text

from heinzel import CurrentUser, HeinzelError, Module
from heinzel.kernel import Kernel
from heinzel.modules.heinzel._artifact_journal import NO_ARTIFACT, ArtifactJournal
from heinzel.modules.heinzel._artifact_models import (
    MAX_TITLE,
    WHERE,
    Artifact,
    ArtifactId,
    ArtifactValue,
    Page,
    Place,
    Where,
)
from heinzel.modules.heinzel._artifact_pages import answered
from heinzel.modules.heinzel._artifact_refresh import keep_page
from heinzel.modules.heinzel._artifact_sources import value_of, words_of_widget
from heinzel.modules.heinzel._artifact_view import Artifacts, artifacts_of, person_only
from heinzel.modules.heinzel._change_models import Author
from heinzel.modules.heinzel._job_operations import HEADS, Identity, owner_only, pressed
from heinzel.modules.heinzel._session_crud import SessionCrud
from heinzel.spec._contributions import Size


def _render(result: Artifacts) -> RenderableType:
    from heinzel.modules.heinzel._artifact_tools import line_of  # noqa: PLC0415 - only a terminal needs it

    lines = [f"{each.name}: {line_of(each.artifact)}" for each in result.artifacts]
    return Text("\n".join(lines) or "Your Heinzels have made nothing yet. Ask one: “create a widget on Today that …”.")


def _render_value(result: ArtifactValue) -> RenderableType:
    return Text(result.problem or (words_of_widget(result.widget) if result.widget else "The app makes this one."))


def register_artifact_operations(module: Module) -> None:  # noqa: C901 - one shared surface of operations
    """Declare the list and the two changes by hand; no agent has them."""

    @module.operation(private=True, heads=HEADS, audience="everyday", render=_render)
    def artifacts(
        service: SessionCrud,
        current: CurrentUser,
        session_id: Annotated[
            Identity | None, Field(description="Only what this Heinzel made; without it all.")
        ] = None,
    ) -> Artifacts:
        """List what your Heinzels made for you, such as widgets on Today, with what each shows now.

        Raises:
            HeinzelError: If an agent asks.
        """
        person_only(current)
        return artifacts_of(service, only=session_id)

    @module.operation(private=True, heads=HEADS, audience="everyday", render=_render_value)
    def artifact_value(
        service: SessionCrud, current: CurrentUser, kernel: Kernel, session_id: Identity, artifact_id: ArtifactId
    ) -> ArtifactValue:
        """Show what one widget of a Heinzel says now; hz reads it, and the Heinzel hears nothing of it.

        Raises:
            HeinzelError: If an agent asks, or there is no such widget.
        """
        person_only(current)
        for each in ArtifactJournal(service).kept(session_id):
            if each.artifact.artifact_id == artifact_id:
                return value_of(kernel, service, session_id, each)
        raise HeinzelError(NO_ARTIFACT)

    @module.operation(private=True, read_only=False, heads=HEADS, audience="everyday", agents="never", render=_render)
    def change_artifact(  # noqa: PLR0913, PLR0917 - each thing your hand can change, and nothing else
        service: SessionCrud,
        kernel: Kernel,
        current: CurrentUser,
        session_id: Identity,
        artifact_id: ArtifactId,
        title: Annotated[str, Field(max_length=MAX_TITLE, description="What stands above it; empty: as it is.")] = "",
        place: Annotated[
            Where | None, Field(description="Where it stands: on Today, in the bar at the top, both, or nowhere.")
        ] = None,
        size: Annotated[Size | None, Field(description="How much room it takes on Today.")] = None,
        order: Annotated[
            float | None, Field(allow_inf_nan=False, description="Its place on Today; the smallest number is first.")
        ] = None,
    ) -> Artifacts:
        """Move, resize, rename or hide something a Heinzel made for you."""
        owner_only(current)
        named: dict[str, Any] = {
            "title": title.strip() or None,
            "places": WHERE[place] if place else None,
            "size": size,
            "order": order,
        }
        update = {name: value for name, value in named.items() if value is not None}

        def change(now: Artifact) -> Artifact:
            stays: list[Place] = [each for each in now.places if each == "chat"]  # its answer goes on showing it
            places = {"places": [*update["places"], *stays]} if "places" in update else {}
            return Artifact.model_validate(now.model_dump() | update | places)

        after = ArtifactJournal(service).change(session_id, artifact_id, change)
        keep_page(kernel, service, session_id, after)
        return artifacts_of(service)

    @module.operation(private=True, read_only=False, heads=HEADS, audience="everyday", agents="never", render=_render)
    def remove_artifact(
        service: SessionCrud, kernel: Kernel, current: CurrentUser, session_id: Identity, artifact_id: ArtifactId
    ) -> Artifacts:
        """Take away something a Heinzel made for you, with all it told you of; Undo brings it back."""
        owner_only(current)
        journal = ArtifactJournal(service)
        gone = [each.artifact for each in journal.kept(session_id) if each.artifact.artifact_id == artifact_id]
        journal.remove(session_id, artifact_id)
        for each in gone:
            keep_page(kernel, service, session_id, each)
        return artifacts_of(service)

    @module.operation(private=True, read_only=False, heads=HEADS, audience="everyday", agents="never", render=_render)
    def answer_artifact(  # noqa: PLR0913, PLR0917 - which page, as you saw it, and the answer
        service: SessionCrud,
        kernel: Kernel,
        current: CurrentUser,
        session_id: Identity,
        artifact_id: ArtifactId,
        version: Annotated[int, Field(ge=1, description="The version of the page you saw.")],
        yes: Annotated[bool, Field(description="Yes, all of it as it stands there; or no.")],
    ) -> Artifacts:
        """Answer what a page of a Heinzel waits for: calls hz repeats, and when it tells you of a number.

        Raises:
            HeinzelError: If it isn't you in the app, or the page was changed meanwhile.
        """
        pressed(current)
        journal = ArtifactJournal(service)
        seen = [each for each in journal.kept(session_id) if each.artifact.artifact_id == artifact_id]
        if not seen or seen[0].version != version or not isinstance(shown := seen[0].artifact.shows, Page):
            msg = "The page was changed meanwhile; look at it again"
            raise HeinzelError(msg)

        def change(now: Artifact) -> Artifact:
            if now != seen[0].artifact or not isinstance(now.shows, Page):
                msg = "The page was changed meanwhile; look at it again"
                raise HeinzelError(msg)
            return now.model_copy(update={"shows": answered(now.shows, yes=yes)})

        after = journal.change(session_id, artifact_id, change)
        asked = [rule for rule in shown.rules if rule.asks] if yes else []
        keep_page(kernel, service, session_id, after, told=asked, author=Author(asked=True))
        return artifacts_of(service)
