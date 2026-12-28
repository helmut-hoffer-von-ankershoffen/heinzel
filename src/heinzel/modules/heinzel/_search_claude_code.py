"""The search that Claude Code brings, on the person's plan (ADR 0213).

A process of its own that has this one tool and hears nothing but the words. It runs under the options every request to
Claude Code runs under: no settings, no plugins, no other server, no session that stays. What it says is thrown away;
the results are what its tool returned.

A file of its own, which no published hz has loaded (ADR 0180).
"""

import json
import tempfile
from collections.abc import Callable
from pathlib import Path
from typing import TYPE_CHECKING, Final, cast

from heinzel.modules.heinzel._search_source import (
    MOST_FOUND,
    NOTHING_MORE,
    SECONDS,
    Found,
    SearchFailedError,
    Wish,
    found_in,
    objects_in,
    request_for,
)
from heinzel.services.core._claude_code import (
    MAX_HELP,
    contract_proven,
    executable_digest,
    prove_contract,
    remember_contract,
    subscription_environment,
    supported_version,
)
from heinzel.services.core._claude_wire import use_of

if TYPE_CHECKING:
    from heinzel.kernel import ProcessOutcome as Outcome
    from heinzel.services.core._claude_wire import ClaudeUse

FLAGS: Final = (
    *("-p", "--output-format", "stream-json", "--verbose"),
    *("--safe-mode", "--restricted", "--strict-mcp-config", "--setting-sources", "", "--disable-slash-commands"),
    *("--no-session-persistence", "--permission-mode", "dontAsk"),
    *("--tools", "WebSearch", "--allowed-tools", "WebSearch"),
    *("--model", "haiku"),
)
GOES_TO: Final = "Anthropic"
_TOOL: Final = "WebSearch"
_MOST_OUTPUT: Final = 2 * 1024 * 1024


class ClaudeCodeSearch:
    """One search by Claude Code, in a conversation of its own."""

    def __init__(
        self,
        program: "Callable[[], tuple[Path, str | None]]",
        execute: "Callable[..., Outcome]",
        still: Callable[[], bool],
        used: "Callable[[ClaudeUse], None]" = lambda _: None,
    ) -> None:
        """`program`: the one that answers this turn, with the digest the turn checked, which takes a while to make.

        `still`: whether the turn's AI access is the same as when it began; `used`: hears what the search used.
        """
        self._program, self._execute, self._still, self._used = program, execute, still, used

    @property
    def goes_to(self) -> str:
        """Who gets the words."""
        return GOES_TO

    def search(self, words: str, wish: Wish = NOTHING_MORE) -> list[Found]:
        """Let Claude Code search once.

        Raises:
            SearchFailedError: If Claude Code is not what the turn began with, or could not search.
        """
        del wish  # its search takes words alone
        if not self._still():
            msg = "the AI access has changed during this answer"
            raise SearchFailedError(msg)
        executable, digest = self._program()
        environment = subscription_environment()
        with tempfile.TemporaryDirectory(prefix="hz-search-") as directory:

            def run(*arguments: str, said: str | None = None, timeout: float = 10, limit: int = MAX_HELP) -> "Outcome":
                try:
                    return self._execute(
                        [str(executable), *arguments],
                        input=said,
                        cwd=Path(directory),
                        env=environment,
                        timeout=timeout,
                        limit=limit,
                    )
                except OSError:  # its words may hold a path of the person
                    msg = "Claude Code could not be started"
                    raise SearchFailedError(msg) from None

            self._admit(executable, digest, run)
            outcome = run(*FLAGS, said=request_for(words), timeout=SECONDS, limit=_MOST_OUTPUT)
        if (use := use_of(outcome.stdout)) is not None:
            self._used(use)
        if outcome.timed_out:
            msg = f"the search took longer than {SECONDS:.0f} seconds"
            raise SearchFailedError(msg)
        if outcome.truncated:
            msg = "Claude Code answered more than hz reads"
            raise SearchFailedError(msg)
        return results(outcome.stdout)

    @staticmethod
    def _admit(executable: Path, digest: str | None, run: "Callable[..., Outcome]") -> None:
        """Hold the program to the one the turn began with, and to the options that keep it to this.

        Raises:
            SearchFailedError: If it is another one, or lacks an option.
        """
        if digest is None or executable_digest(executable) != digest:
            msg = "Claude Code has changed during this answer"
            raise SearchFailedError(msg)
        if not contract_proven(executable, digest):
            version = supported_version(run("--version", limit=1024))
            prove_contract(run("--help"), version)
            remember_contract(executable, digest)


def results(lines: str) -> list[Found]:
    """What its search returned, from the lines it writes: one JSON object each.

    Raises:
        SearchFailedError: If it did not search, or its search failed.
    """
    events = list[dict[str, object]]()
    for line in lines.split("\n"):  # a page's title may hold other line breaks as they are
        try:
            event: object = json.loads(line)
        except ValueError:
            continue
        if isinstance(event, dict):
            events.append(cast("dict[str, object]", event))
    calls = {
        each["id"]
        for event in events
        if event.get("type") == "assistant"
        for each in objects_in(event)
        if each.get("type") == "tool_use" and each.get("name") == _TOOL and isinstance(each.get("id"), str)
    }
    back = [
        (each, event)
        for event in events
        if event.get("type") == "user"
        for each in objects_in(event)
        if each.get("type") == "tool_result" and each.get("tool_use_id") in calls
    ]
    if not back:
        limit = any(event.get("api_error") == "usage_limit_reached" for event in events)
        msg = "your Claude plan has reached its limit for now" if limit else "Claude Code did not search"
        raise SearchFailedError(msg)
    found = dict[str, Found]()
    for result, event in back:
        for each in found_in(event.get("tool_use_result")) or found_in(_links(result.get("content"))):
            found.setdefault(each.address, each)
    if not found and all(result.get("is_error") is True for result, _ in back):
        msg = "the search of Claude Code failed"
        raise SearchFailedError(msg)
    return list(found.values())[:MOST_FOUND]


def _links(content: object) -> object:
    """The lists in the text its tool returned: `Links: [{"title": …, "url": …}]`."""
    texts = [content] if isinstance(content, str) else [each.get("text") for each in objects_in(content)]
    lists = list[object]()
    for text in texts:
        for piece in text.split("Links: ")[1:] if isinstance(text, str) else ():
            try:
                lists.append(json.JSONDecoder().raw_decode(piece)[0])
            except ValueError:
                continue
    return lists
