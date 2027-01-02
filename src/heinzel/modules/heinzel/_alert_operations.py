"""What a person sees and answers of the alerts they asked for (ADR 0245).

Only the person reads and presses here, no agent: an answer on this screen is their own press. Nothing here brings an
alert up.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._alert_board",
    "heinzel.modules.heinzel._alert_controls",
    "heinzel.modules.heinzel._alert_models",
    "heinzel.modules.heinzel._alerts",
    "heinzel.modules.heinzel._job_operations",
    "heinzel.modules.heinzel._session_crud",
]

from typing import Annotated, Final

from pydantic import Field

from heinzel import CurrentUser, Kernel, Module, NothingDue
from heinzel.modules.heinzel._alert_board import FOLDER
from heinzel.modules.heinzel._alert_controls import SnoozeMinutes
from heinzel.modules.heinzel._alert_models import AlertRights, AlertsUp, Answer
from heinzel.modules.heinzel._alerts import Alerts
from heinzel.modules.heinzel._job_operations import Identity, owner_only
from heinzel.modules.heinzel._session_crud import SessionCrud

HEADS: Final = frozenset({"cli", "web", "api-private"})
AlertIds = Annotated[list[str], Field(min_length=1, max_length=50, description="The alerts, as `alerts` names them.")]


def register_alert_operations(module: Module) -> None:
    """Declare the screen, its answers, the list of rights, and the minute that brings back what was put off."""

    @module.operation(private=True, heads=HEADS, audience="everyday")
    def alerts(kernel: Kernel, service: SessionCrud, current: CurrentUser) -> AlertsUp:
        """Show the alerts on your screen now: what you asked a Heinzel to bring up at once."""
        owner_only(current)
        return Alerts(kernel, service).up()

    @module.operation(private=True, read_only=False, heads=HEADS, audience="everyday", agents="never")
    def answer_alerts(  # noqa: PLR0913, PLR0917 - the alert and its selected duration
        kernel: Kernel,
        service: SessionCrud,
        current: CurrentUser,
        alert_ids: AlertIds,
        answer: Annotated[Answer, Field(description="`later` brings them back in ten minutes by default.")],
        minutes: Annotated[SnoozeMinutes | None, Field(description="The snooze selected on one alert.")] = None,
        also_later: Annotated[
            list[str] | None, Field(max_length=50, description="Displayed siblings to snooze with Open.")
        ] = None,
    ) -> AlertsUp:
        """Dismiss alerts or snooze them for ten minutes or the duration you selected."""
        owner_only(current)
        return Alerts(kernel, service).answer(alert_ids, answer, minutes, also_later=also_later or ())

    @module.operation(private=True, read_only=False, heads=HEADS, audience="everyday", agents="never")
    def press_alert_button(  # noqa: PLR0913, PLR0917 - a press names just the displayed button and version
        kernel: Kernel,
        service: SessionCrud,
        current: CurrentUser,
        alert_id: Annotated[str, Field(description="The alert as displayed.")],
        counter: Annotated[int, Field(ge=0, le=3, description="Counter number, starting at zero.")],
        button: Annotated[int, Field(ge=0, le=3, description="Button number, starting at zero.")],
        version: Annotated[int, Field(ge=0, description="The version of the numbers on the screen.")],
    ) -> AlertsUp:
        """Change a counter on a visible alert without dismissing or snoozing it."""
        owner_only(current)
        return Alerts(kernel, service).press(alert_id, counter, button, version)

    @module.operation(private=True, heads=HEADS, audience="everyday")
    def alert_rights(kernel: Kernel, service: SessionCrud, current: CurrentUser, session_id: Identity) -> AlertRights:
        """Show what a Heinzel may alert you to."""
        owner_only(current)
        return Alerts(kernel, service).rights(session_id)

    @module.operation(private=True, read_only=False, heads=HEADS, audience="everyday", agents="never")
    def end_alert_right(
        kernel: Kernel,
        service: SessionCrud,
        current: CurrentUser,
        session_id: Identity,
        right_id: Annotated[str, Field(max_length=60, description="The right, as `alert-rights` names it.")],
    ) -> AlertRights:
        """Take back that a Heinzel may alert you to something; what is on the screen for it goes, too."""
        owner_only(current)
        Alerts(kernel, service).end_right(session_id, right_id)
        return Alerts(kernel, service).rights(session_id)

    @module.operation(private=True, read_only=False, heads=HEADS, audience="everyday", agents="never")
    def sound_alert_right(  # noqa: PLR0913, PLR0917 - which right, and yes or no
        kernel: Kernel,
        service: SessionCrud,
        current: CurrentUser,
        session_id: Identity,
        right_id: Annotated[str, Field(max_length=60, description="The right, as `alert-rights` names it.")],
        on: Annotated[bool, Field(description="Whether it makes a sound.")] = True,
    ) -> AlertRights:
        """Let what a Heinzel alerts you to make a sound, or none again."""
        owner_only(current)
        Alerts(kernel, service).sound(session_id, right_id, on=on)
        return Alerts(kernel, service).rights(session_id)

    @module.job(schedule="* * * * *", name="alerts-later", timeout="1m")
    def alerts_later(kernel: Kernel, service: SessionCrud) -> NothingDue | dict[str, int]:
        """Send the notice of an alert that was put off and is due again."""
        back = Alerts(kernel, service).come_back()
        if back or any(kernel.settings.state_dir.glob(f"{FOLDER}/*.json")):
            return {"back": back}
        return NothingDue(result={"back": 0}, unless=(kernel.settings.state_dir.absolute() / FOLDER,))


__all__ = ["register_alert_operations"]
