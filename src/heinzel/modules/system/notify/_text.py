"""Small helpers that shape a notice for a route or a notifier."""

from heinzel import Notice
from heinzel.services.core._calendar_reminders import UNREAD


def event_route(notice: Notice) -> str:
    """The notice's route with its id, so the app can open on the notice (`?event=<id>`)."""
    return f"{notice.route}{'&' if '?' in notice.route else '?'}event={notice.id}"


def silent(notice: Notice) -> bool:
    """Whether it makes no sound anywhere: that a calendar can't be read."""
    return notice.key.startswith(UNREAD)


def no_url(route: str) -> str | None:  # noqa: ARG001 - the web app has no stable address yet
    return None


def with_command(body: str, command: str) -> str:
    """The body, ending with the command that shows the notice, for notifiers whose click opens nothing useful."""
    return f"{body} Run: {command}".strip() if body else f"Run: {command}"
