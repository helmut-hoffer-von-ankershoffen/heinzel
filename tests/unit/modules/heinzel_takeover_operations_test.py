"""Who sees Claude's scheduled tasks, who suggests one for a Heinzel, and that only a press takes it over (ADR 0250)."""

import pytest

from heinzel import HeinzelError, NoticeKind, Notifications
from heinzel.heads._exposure import exposed
from heinzel.kernel._lets import OperationLet
from tests.unit.modules.heinzel_takeover_test import mac  # noqa: F401 - a fixture

pytestmark = [pytest.mark.unit, pytest.mark.usefixtures("no_disk_waits")]

FOR_AGENTS = {"claude-tasks", "claude-task", "propose-takeover", "offer-scheduled-task"}
FOR_THE_PERSON = {"compare-takeover", "take-over", "put-away-takeover", "old-task-is-off"}


def let(mac, name):  # noqa: F811
    return next(
        each for record, each in mac.kernel.lets(OperationLet) if (record.qualname, each.name) == ("heinzel", name)
    )


@pytest.fixture
def through(mac):  # noqa: F811
    """Call an operation as somebody who comes in one way."""

    def call(name, way, **arguments):
        with mac.user.local(way):
            return mac.kernel.invoke(let(mac, name), **arguments)

    return call


def test_an_agent_over_mcp_has_the_tools_to_look_and_to_suggest_and_no_other(mac):  # noqa: F811
    ours = {f"heinzel-{name}" for name in FOR_AGENTS | FOR_THE_PERSON}
    here, over_http = (
        {each.name.replace("_", "-") for each in exposed(mac.kernel, head)} for head in ("mcp", "mcp-http")
    )
    assert here & ours == {f"heinzel-{name}" for name in FOR_AGENTS}
    assert not over_http & ours


def test_an_agent_suggests_and_the_person_hears_of_it_once_in_hzs_own_words(mac, through):  # noqa: F811
    mac.claude.add("water-the-larch")
    [row] = through("claude-tasks", "mcp-stdio").tasks
    plan = through("claude-task", "mcp-stdio", key=row.key)
    assert plan.job is not None
    for _ in range(2):
        assert through("propose-takeover", "mcp-stdio", key=row.key, agent="Birch").state == "proposed"
    [notice] = [each for each in mac.kernel.resolve(Notifications).recent() if each.kind == NoticeKind.HEINZEL]
    assert "larch" not in (notice.title + notice.body).casefold()
    assert notice.route == "/?settings=from-claude"


def test_an_agent_describes_a_task_with_plain_fields(through):
    row = through(
        "offer-scheduled-task",
        "mcp-stdio",
        agent="Birch",
        title="Far away",
        prompt="Say hello.",
        cron="0 8 * * *",
        tools=["Bash"],
    )
    assert (row.source, row.when, row.proposed_by) == ("told", "every day at 08:00", "Birch")


@pytest.mark.parametrize("way", ["mcp-stdio", "api-bearer", "daemon", "cli"])
def test_only_a_press_in_the_app_takes_over(mac, through, way):  # noqa: F811
    mac.claude.add()
    plan = through("claude-task", "cli", key=mac.key())
    with pytest.raises(HeinzelError):
        through("take-over", way, key=plan.task.key, digest=plan.digest)
    assert mac.crud.repository.heads() == []
    taken = through("take-over", "web-session", key=plan.task.key, digest=plan.digest)
    assert taken.task.state == "trial"


def test_no_agent_sees_the_results_or_says_that_the_old_one_is_off(mac, through):  # noqa: F811
    mac.claude.add()
    for name in ("compare-takeover", "put-away-takeover", "old-task-is-off"):
        with pytest.raises(HeinzelError):
            through(name, "mcp-stdio", key=mac.key())
