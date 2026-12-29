"""What a Heinzel says a new job runs on, for tests about something else (ADR 0256)."""

from typing import Any

JUDGED = {"model": "Sonnet", "version": "newest", "effort": "medium", "why_model": "It writes a little"}


def judged(tool: str, arguments: dict[str, Any]) -> dict[str, Any]:
    """The `arguments` of a call that makes a job, with a model where the test names none."""
    if tool == "heinzel_make":
        return arguments | {"heinzels": [JUDGED | each for each in arguments["heinzels"]]}
    makes = (tool == "heinzel_change" and arguments.get("job_is") == "new") or (
        tool == "wake_me" and arguments.get("do") == "add"
    )
    return JUDGED | arguments if makes else arguments
