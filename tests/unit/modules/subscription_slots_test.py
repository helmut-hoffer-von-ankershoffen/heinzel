"""Slots fence uncertain subscription launches; fake CLI only, never a paid call."""

import asyncio
import threading
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path

import pytest
from pydantic_ai.messages import ModelRequest, ToolReturnPart, UserPromptPart

from heinzel import CurrentUser, HeinzelError
from heinzel.kernel import ProcessOutcome, run_bounded_process
from heinzel.modules.heinzel._claude_subscription_model import ClaudeSubscriptionModel
from heinzel.modules.heinzel._session_crud import SessionCrud
from heinzel.modules.heinzel._session_models import SessionCosts
from heinzel.modules.heinzel._session_repository import PersonalSessionRepository
from heinzel.modules.heinzel._subscription_slots import SubscriptionSlots
from heinzel.testing import process_hang, scaled
from tests.unit.modules.claude_subscription_model_test import FixtureVerifier, admission, fake_cli, parameters

pytestmark = pytest.mark.unit


def _launched(marker: Path) -> bool:
    # Opening for append creates an empty file. Stopping the child at that point can lose its first write.
    return marker.exists() and marker.stat().st_size > 0


def test_launch_waits_for_the_first_write(tmp_path):
    marker = tmp_path / "launched"
    assert not _launched(marker)
    with marker.open("a") as output:
        assert not _launched(marker)
        output.write("x")
        output.flush()
        assert _launched(marker)


class _Limit:
    """The end of a run: the turn's cancel, or `over`."""

    def __init__(self, cancel: threading.Event, over: Callable[[], bool]) -> None:
        self.cancel, self.over = cancel, over

    def is_set(self) -> bool:
        return self.cancel.is_set() or self.over()


def patient(
    over: Callable[[], bool] = lambda: False, limits: list[float] | None = None
) -> Callable[..., ProcessOutcome]:
    """Runs the fake CLI for real, with time to start on a busy machine: its limit passes when `over` says so.

    A run that passed its limit and one that was cancelled end the same way. `limits` gets the limits asked for.
    """

    def execute(command, *, timeout, cancel, **options):
        if limits is not None:
            limits.append(timeout)
        asks = "--version" in command or "--help" in command  # which CLI it is, before any turn
        end = cancel if asks else _Limit(cancel, over)
        return run_bounded_process(command, timeout=process_hang(), cancel=end, **options)

    return execute


def test_real_fake_cli_restart_refuses_replay(tmp_path):
    current = CurrentUser(tmp_path / "identity")
    with current.local("cli"):
        repo = PersonalSessionRepository(current)
        session = (
            SessionCrud(repo, lambda: SessionCosts(session_max_usd=2, message_max_usd=1)).new_chat("new").session_id
        )
        policy = replace(admission(), owner=repo.principal_id, session=session)
        executable = fake_cli(tmp_path)
        first = [ModelRequest(parts=[UserPromptPart(content="hello")])]

        def model():
            return ClaudeSubscriptionModel(
                executable,
                policy,
                FixtureVerifier(),
                lambda: policy,
                slots=SubscriptionSlots(PersonalSessionRepository(current)),
                turn_id="turn",
                execute=patient(),
            )

        running = model()
        answer = asyncio.run(running.request(first, None, parameters()))
        followup = [*first, answer, ModelRequest(parts=[ToolReturnPart(tool_name="use_tool", content="result")])]
        asyncio.run(running.request(followup, None, parameters()))
        restarted = model()
        with pytest.raises(HeinzelError, match="safely admitted"):
            asyncio.run(restarted.request(first, None, parameters()))
        # A denied replay cannot advance to the next ordinal.
        with pytest.raises(HeinzelError, match="safely admitted"):
            asyncio.run(restarted.request(first, None, parameters()))
        assert len(repo.subscription_read(session).events) == 2


def test_concurrent_same_slot_and_cap(tmp_path):
    current = CurrentUser(tmp_path / "identity")
    with current.local("cli"):
        repo = PersonalSessionRepository(current)
        session = (
            SessionCrud(repo, lambda: SessionCosts(session_max_usd=2, message_max_usd=1)).new_chat("new").session_id
        )
        owner = repo.principal_id

    def reserve():
        with current.local("cli"):
            try:
                SubscriptionSlots(PersonalSessionRepository(current)).reserve(owner, session, "turn", 1, 1, 1)
            except HeinzelError:
                return "denied"
            return "reserved"

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(lambda _: reserve(), range(2))) == ["denied", "reserved"]
    with current.local("cli"), pytest.raises(HeinzelError):
        SubscriptionSlots(repo).reserve(owner, session, "turn", 1, 1, 2)


def test_cancelled_fake_cli_keeps_slot_and_never_replays(tmp_path):
    current = CurrentUser(tmp_path / "identity")
    with current.local("cli"):
        repo = PersonalSessionRepository(current)
        session = (
            SessionCrud(repo, lambda: SessionCosts(session_max_usd=2, message_max_usd=1)).new_chat("new").session_id
        )
        policy = replace(admission(), owner=repo.principal_id, session=session)
        marker = tmp_path / "launched"
        executable = fake_cli(
            tmp_path,
            extra=(
                f"import time\nopen({str(marker)!r}, 'a').write('x')\ntime.sleep(60)\n"
                f"open({str(marker)!r}, 'a').write('late')"
            ),
        )
        first = [ModelRequest(parts=[UserPromptPart(content="hello")])]

        def model():
            return ClaudeSubscriptionModel(
                executable,
                policy,
                FixtureVerifier(),
                lambda: policy,
                slots=SubscriptionSlots(PersonalSessionRepository(current)),
                turn_id="turn",
                execute=patient(),
            )

        async def cancel():
            task = asyncio.create_task(model().request(first, None, parameters()))
            for _ in range(5000):  # it starts a process: a busy machine takes seconds
                if _launched(marker):
                    break
                await asyncio.sleep(0.01)
            assert _launched(marker)
            start = time.monotonic()
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
            assert time.monotonic() - start < scaled(30)  # the CLI itself runs for a minute

        asyncio.run(cancel())
        with pytest.raises(HeinzelError):
            asyncio.run(model().request(first, None, parameters()))
        assert marker.read_text() == "x"
        assert len(repo.subscription_read(session).events) == 1


def test_slots_reject_another_owner_and_policy_change(tmp_path):
    from heinzel import CallIdentity, Principal

    current = CurrentUser(tmp_path / "identity")
    with current.local("cli"):
        repo = PersonalSessionRepository(current)
        session = (
            SessionCrud(repo, lambda: SessionCosts(session_max_usd=2, message_max_usd=1)).new_chat("new").session_id
        )
        owner = repo.principal_id
        SubscriptionSlots(repo).reserve(owner, session, "turn", 1, 2, 1)
        with pytest.raises(HeinzelError):
            SubscriptionSlots(repo).reserve(owner, session, "turn", 2, 2, 2)
    stranger = CallIdentity(Principal("u-" + "a" * 32), "api-bearer", "other", "private", frozenset({"private:read"}))
    with current.using(stranger), pytest.raises(HeinzelError):
        SubscriptionSlots(repo).reserve(owner, session, "turn", 1, 2, 2)


def test_timed_out_fake_cli_keeps_slot(tmp_path):
    current = CurrentUser(tmp_path / "identity")
    with current.local("cli"):
        repo = PersonalSessionRepository(current)
        session = (
            SessionCrud(repo, lambda: SessionCosts(session_max_usd=2, message_max_usd=1)).new_chat("new").session_id
        )
        policy = replace(admission(), owner=repo.principal_id, session=session, timeout_seconds=0.5)
        marker = tmp_path / "launched"
        executable = fake_cli(tmp_path, extra=f"import time\nopen({str(marker)!r}, 'a').write('x')\ntime.sleep(60)")
        limits: list[float] = []
        first = [ModelRequest(parts=[UserPromptPart(content="hello")])]

        def model():
            return ClaudeSubscriptionModel(
                executable,
                policy,
                FixtureVerifier(),
                lambda: policy,
                slots=SubscriptionSlots(PersonalSessionRepository(current)),
                turn_id="turn",
                execute=patient(over=lambda: _launched(marker), limits=limits),
            )

        with pytest.raises(HeinzelError):
            asyncio.run(model().request(first, None, parameters()))
        with pytest.raises(HeinzelError):
            asyncio.run(model().request(first, None, parameters()))
        assert limits.count(0.5) == 1  # the turn's own limit, for one run of the CLI only
        assert marker.read_text() == "x"
        assert len(repo.subscription_read(session).events) == 1
        assert repo.budget_read(session).events == []


def test_released_real_turn_fence_prevents_subscription_launch(tmp_path):
    from heinzel.modules.heinzel._turn_authority_fence import TurnAuthorityFence

    current = CurrentUser(tmp_path / "identity")
    with current.local("cli"):
        repo = PersonalSessionRepository(current)
        session = (
            SessionCrud(repo, lambda: SessionCosts(session_max_usd=2, message_max_usd=1)).new_chat("new").session_id
        )
        policy = replace(admission(), owner=repo.principal_id, session=session)
        marker = tmp_path / "launched"
        model = ClaudeSubscriptionModel(
            fake_cli(tmp_path, extra=f"open({str(marker)!r}, 'w').write('x')"),
            policy,
            FixtureVerifier(),
            lambda: policy,
            slots=SubscriptionSlots(repo),
            turn_id="turn",
        )
        with repo.main_writer(session) as writer:
            model.bind_fence(TurnAuthorityFence(repo, session, writer))
        with pytest.raises(HeinzelError):
            asyncio.run(model.request([ModelRequest(parts=[UserPromptPart(content="hello")])], None, parameters()))
        assert not marker.exists()
        assert not repo.subscription_read(session).events
