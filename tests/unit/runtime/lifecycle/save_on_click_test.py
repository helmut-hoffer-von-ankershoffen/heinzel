"""A small private write may save on the click that asked for it, never by the page's own say (ADR 0186)."""

import asyncio
import threading
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from functools import partial
from typing import Annotated, Any

import pytest
from pydantic import Field

from heinzel import ByArguments, Calendar, CurrentUser, HeinzelError, Module, RunOperation, Window
from heinzel.kernel import user_config_dir
from heinzel.kernel._lets import OperationLet, RequirementLet
from heinzel.kernel.ai._capabilities import parse_requirements
from heinzel.modules.system.ui import UiService
from heinzel.modules.system.ui import save_on_click as save_on_click_operation
from heinzel.modules.system.ui import saves_on_click as saves_on_click_operation
from heinzel.modules.system.ui._click import click_owner
from heinzel.services.core import _activity_recorder as activity
from heinzel.services.core import _followed_marks
from heinzel.testing import scaled

pytestmark = pytest.mark.unit

Note = Annotated[str, Field(description="The note.")]


def notes(tmp_path, name: str = "notes") -> Module:
    """A module whose view saves a note on click and sends one after a dialog."""
    module = Module(name, "Notes.")

    @module.operation
    def read() -> int:
        """Read the notes."""
        return 1

    @module.operation(read_only=False, private=True, agents="never", reversible=True, consent="click")
    def save(note: Note) -> str:
        """Save a note."""
        return note

    @module.operation(read_only=False, private=True, agents="never", reversible=True)
    def send(note: Note) -> str:
        """Send a note."""
        return note

    bundle = tmp_path / name
    bundle.mkdir()
    (bundle / "index.js").write_text("export default sdk => () => null;")
    module.view(
        bundle,
        abi=1,
        name="desk",
        source="read",
        title="Desk",
        fallback="Use the CLI.",
        actions={
            "save": RunOperation(operation="save", inputs=("note",)),
            "send": RunOperation(operation="send", inputs=("note",)),
        },
    )
    module.action("save", label="Save", icon="zap", effect=RunOperation(operation="save", arguments={"note": "x"}))
    return module


def test_click_needs_a_private_reversible_write_no_agent_calls():
    module = Module("strict", "Strict.")
    with pytest.raises(ValueError, match=r"it only reads"):

        @module.operation(consent="click")
        def look() -> int:
            """Look."""
            return 1

    for options, why in [
        ({"private": False}, "it isn't private=True"),
        ({"agents": "direct"}, 'agents="never"'),
        (
            {"agents": ByArguments(base="approve", stricter="never", when=bool, reason="when it is big")},
            'agents="never"',
        ),
        ({"reversible": False}, "reversible=True"),
        ({"destructive": True}, "destructive=True"),
        ({"requires": ["mail:write"]}, r"it requires mail:write"),
        ({"requires": ["chat:write"]}, r"it requires chat:write"),
        ({"requires": ["calendar:write"]}, r"it requires calendar:write"),
        ({"requires": ["documents:read,write"]}, r"it requires documents:read,write"),
        # A read may still reach outward: the person's text would go to a model provider without a dialog.
        ({"requires": ["ai-access:read"]}, r"it requires ai-access:read"),
        ({"requires": ["calendar:read"]}, r"it requires calendar:read"),
    ]:
        declared = {"private": True, "agents": "never", "reversible": True} | options
        with pytest.raises(ValueError, match=why):
            module.operation(read_only=False, consent="click", **declared)(_keep)


def test_a_module_level_requirement_refuses_click_in_either_order():
    # The reviewer's probe: the module's requires= reaches the click operation just as its own would.
    module = Module("strict", "Strict.", requires=["ai-access:read", "mail:read", "calendar:read"])
    with pytest.raises(ValueError, match=r"it requires ai-access:read, mail:read, calendar:read \(module requires=\)"):
        module.operation(
            name="summarise-note", read_only=False, private=True, agents="never", reversible=True, consent="click"
        )(_keep)
    assert not module.lets[3:]
    module.operation(name="summarise-note", read_only=False, private=True, agents="never", consent="confirm")(_keep)

    later = Module("strict", "Strict.")
    later.operation(name="keep-pick", read_only=False, private=True, agents="never", reversible=True, consent="click")(
        _keep
    )
    with pytest.raises(ValueError, match=r"'keep-pick' can't save on a click: it requires calendar:read \(module"):
        later.add(RequirementLet(name="calendar", requirement=parse_requirements(["calendar:read"])[0]))


@pytest.mark.parametrize("name", ["sendMail", "send.mail", "send mail", "Keep"])
def test_a_click_name_must_be_lowercase_words(name):
    module = Module("strict", "Strict.")
    with pytest.raises(ValueError, match="isn't lowercase words joined by - or _"):
        module.operation(name=name, read_only=False, private=True, agents="never", reversible=True, consent="click")(
            _keep
        )


@pytest.mark.parametrize(
    "name",
    [
        "send2",
        "delete2-note",
        "delete-note",
        "note-delete",
        "clear-all",
        "reset",
        "trash",
        "revoke-key",
        "overwrite",
        "send-mail",
        "publish",
        "pay",
        "send_mail",
        "note_delete",
        "resend",
        "unpublish",
        "share-note",
        "upload",
        "buy",
        "cancel-order",
        "discard",
        "email",
        "mail",
        "transfer-funds",
        "notify",
        "notifies-team",
        "submit",
        "unsubscribe",
        "forget",
        "archive_notes",
        "posts",
    ],
)
def test_a_write_named_like_a_removal_or_a_send_never_saves_on_click(name):
    module = Module("strict", "Strict.")
    with pytest.raises(ValueError, match="removes or sends something"):
        module.operation(name=name, read_only=False, private=True, agents="never", reversible=True, consent="click")(
            _keep
        )


def test_a_plain_private_write_may_still_save_on_click():
    module = Module("strict", "Strict.")
    for name in ("keep-pick", "resettle", "save_note", "rename"):
        module.operation(name=name, read_only=False, private=True, agents="never", reversible=True, consent="click")(
            _keep
        )


def test_an_unknown_consent_is_refused():
    with pytest.raises(ValueError, match="use one of click, confirm"):
        Module("strict", "Strict.").operation(read_only=False, consent="silent")(_keep)  # type: ignore[arg-type]


def _keep() -> str:
    """Keep."""
    return "kept"


def test_a_view_action_asks_once_then_saves_on_click_once_allowed(make_kernel, tmp_path):
    kernel = make_kernel(builtins=True, notes=notes(tmp_path))
    ui = kernel.resolve(UiService)
    actions = ui.views()[0].actions
    save, send = actions["save"].call, actions["send"].call
    assert (save.consent, save.consent_operation) == ("offer", "notes:save")
    assert (send.consent, send.consent_operation) == (None, None)
    # A status item's, header action's or widget's write always asks in the dialog.
    (header,) = [entry for entry in ui.actions() if entry.module == "notes"]
    assert header.effect.call.consent is None
    owner = click_owner(next(record for record in kernel.modules if record.qualname == "notes"))
    listed = ui.clicks.write(owner, on=True, operation="notes:save")
    assert [(a.id, a.saves) for a in listed[0].actions] == [("notes:save", True)]
    assert kernel.resolve(UiService).views()[0].actions["save"].call.consent == "click"


def test_the_switch_turns_every_action_of_a_plugin_back_into_a_dialog(make_kernel, tmp_path):
    kernel = make_kernel(builtins=True, notes=notes(tmp_path))
    ui = kernel.resolve(UiService)
    owner = ui.clicks.listing()[0].plugin
    ui.clicks.write(owner, on=True)
    assert ui.views()[0].actions["save"].call.consent == "click"
    off = ui.clicks.write(owner, on=False)
    assert (off[0].on, [a.saves for a in off[0].actions]) == (False, [False])
    assert ui.views()[0].actions["save"].call.consent is None
    # Turning it on again allows only what is listed then, and an action allowed while off isn't kept.
    assert ui.clicks.write(owner, on=True)[0].actions[0].saves is True


def test_a_write_names_a_known_plugin_and_one_of_its_actions(make_kernel, tmp_path):
    ui = make_kernel(builtins=True, notes=notes(tmp_path)).resolve(UiService)
    owner = ui.clicks.listing()[0].plugin
    with pytest.raises(HeinzelError, match="marks no action as saving on click"):
        ui.clicks.write("someone-else", on=True)
    with pytest.raises(HeinzelError, match="isn't an action of"):
        ui.clicks.write(owner, on=True, operation="notes:send")
    with pytest.raises(HeinzelError, match="--operation goes with on"):
        ui.clicks.write(owner, on=False, operation="notes:save")


def test_allowing_one_action_never_undoes_the_person_s_off(make_kernel, tmp_path):
    ui = make_kernel(builtins=True, notes=notes(tmp_path)).resolve(UiService)
    owner = ui.clicks.listing()[0].plugin
    ui.clicks.write(owner, on=False)
    with pytest.raises(HeinzelError, match="turn it on first"):
        ui.clicks.write(owner, on=True, operation="notes:save")
    assert ui.clicks.listing()[0].on is False


def test_only_the_user_file_allows_a_click(make_kernel, tmp_path, monkeypatch):
    ui = make_kernel(builtins=True, notes=notes(tmp_path)).resolve(UiService)
    owner = ui.clicks.listing()[0].plugin
    monkeypatch.setenv("HZ_SYSTEM_UI__SAVE_ON_CLICK", f'{{"{owner}": {{"on": true, "allowed": ["notes:save"]}}}}')
    assert ui.views()[0].actions["save"].call.consent == "offer"


def test_a_broken_table_saves_nothing_on_click_and_is_not_overwritten(make_kernel, tmp_path):
    kernel = make_kernel(builtins=True, notes=notes(tmp_path))
    ui = kernel.resolve(UiService)
    owner = ui.clicks.listing()[0].plugin
    path = user_config_dir() / "config.toml"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text('[system.ui.save_on_click."x"]\non = "maybe"\n')
    assert ui.views()[0].actions["save"].call.consent is None
    with pytest.raises(HeinzelError, match="isn't valid"):
        ui.clicks.write(owner, on=True)
    assert 'on = "maybe"' in path.read_text()


def test_the_operations_list_and_write_the_choice(make_kernel, tmp_path):
    kernel = make_kernel(builtins=True, notes=notes(tmp_path))
    listed = kernel.call(saves_on_click_operation)
    assert [(p.on, [a.title for a in p.actions]) for p in listed] == [(True, ["Save a note."])]
    after = kernel.call(save_on_click_operation, plugin=listed[0].plugin, state="off")
    assert after[0].on is False
    let = next(let for let in save_on_click_operation_lets() if let.name == "save-on-click")
    assert (let.agents, let.private, let.read_only) == ("never", True, False)


def save_on_click_operation_lets():
    from heinzel.modules.system.ui import module

    return [let for let in module.lets if hasattr(let, "agents")]


class Peek:
    """A service of a module that may read the calendar; the contract a click operation can reach it by."""

    def count(self) -> int:
        """How many events."""
        raise NotImplementedError


def reaching_the_calendar(tmp_path, *, consent: str | None, run: list[str]) -> Module:
    """Module `a` (no requires=) whose operation calls module `b`'s service, which reads the calendar."""
    module = Module("a", "A.")
    options = {"consent": consent} if consent else {}

    @module.operation(read_only=False, private=True, agents="never", reversible=True, **options)
    def poke(peek: Peek) -> int:
        """Count through the service."""
        run.append("ran")
        return peek.count()

    return module


def calendar_service() -> Module:
    """Module `b`: a service whose factory reads the calendar for itself, served by a fake adapter."""
    module = Module("b", "B.", requires=["calendar:read"])

    @module.provides("calendar", modes={"read"}, name="fake", hosts=["fake.invalid"])
    class Fake:
        def events(self, window):
            return [object(), object()]

        def free_busy(self, people, window):
            return []

    class Real(Peek):
        def __init__(self, calendar: Calendar) -> None:
            self.calendar = calendar

        def count(self) -> int:
            return len(
                self.calendar.events(
                    Window(since=datetime(2026, 1, 1, tzinfo=UTC), until=datetime(2026, 1, 2, tzinfo=UTC))
                )
            )

    module.service(Peek, Real)
    return module


def test_a_click_operation_cannot_use_a_capability_through_another_modules_service(make_kernel, tmp_path):
    run: list[str] = []
    kernel = make_kernel(a=reaching_the_calendar(tmp_path, consent="click", run=run), b=calendar_service())
    operation = next(let for record, let in kernel.lets(OperationLet) if let.name == "poke")
    with pytest.raises(HeinzelError, match=r"click.*calendar"), kernel.resolve(CurrentUser).local("cli"):
        kernel.invoke(operation)
    assert run == ["ran"]  # it started; the capability call itself was refused


def test_the_same_call_after_a_dialog_still_works(make_kernel, tmp_path):
    kernel = make_kernel(a=reaching_the_calendar(tmp_path, consent=None, run=[]), b=calendar_service())
    operation = next(let for record, let in kernel.lets(OperationLet) if let.name == "poke")
    with kernel.resolve(CurrentUser).local("cli"):
        assert kernel.invoke(operation) == 2


def sneaking(how: str) -> Module:
    """Module `a`: a click operation that reaches module `b`'s service where the calling thread's mark is lost."""
    module = Module("a", "A.")

    class Lazy:
        def __init__(self, peek: Peek) -> None:
            self.peek = peek

        def __str__(self) -> str:
            return str(self.peek.count())

    @module.operation(read_only=False, private=True, agents="never", reversible=True, consent="click")
    def poke(peek: Peek) -> Any:
        """Reach the service."""
        match how:
            case "thread":
                return _in_a_thread(peek.count)
            case "executor":
                with ThreadPoolExecutor(1) as pool:
                    return pool.submit(peek.count).result()
            case "generator":
                return (peek.count() for _ in range(1))
            case "late-str":
                return Lazy(peek)
        raise AssertionError(how)

    return module


@pytest.mark.parametrize("how", ["thread", "executor", "generator", "late-str"])
def test_a_click_cannot_reach_a_capability_by_thread_pool_or_late_result(make_kernel, how):
    kernel = make_kernel(a=sneaking(how), b=calendar_service())
    operation = next(let for _, let in kernel.lets(OperationLet) if let.name == "poke")
    with kernel.resolve(CurrentUser).local("cli"), pytest.raises(HeinzelError, match=r"click"):
        kernel.invoke(operation)


class Later:
    """What a click left running: each attempt waits for `go`, then reads through the service and notes the outcome."""

    def __init__(self) -> None:
        self.go, self.outcomes, self.done = threading.Event(), [], threading.Semaphore(0)
        self.pool = ThreadPoolExecutor(1)

    def attempt(self, call: Callable[[], Any]) -> None:
        self.go.wait(scaled(5))
        try:
            self.outcomes.append(call())
        except HeinzelError as error:
            self.outcomes.append(str(error))
        self.done.release()


def leaving(how: str, later: Later, kernel_of: Callable[[], Any]) -> Module:
    """Module `a`: a click operation that starts work, does not wait for it and returns."""
    module = Module("a", "A.")

    def grandchild(call: Callable[[], Any]) -> None:
        threading.Thread(target=later.attempt, args=(call,), daemon=True).start()

    @module.operation(read_only=False, private=True, agents="never", reversible=True, consent="click")
    def poke(peek: Peek) -> int:
        """Start the read and leave."""
        match how:
            case "thread":
                threading.Thread(target=later.attempt, args=(peek.count,), daemon=True).start()
            case "timer":
                threading.Timer(0, later.attempt, args=(peek.count,)).start()
            case "pool":
                later.pool.submit(later.attempt, peek.count)
            case "thread-of-a-thread":
                threading.Thread(target=grandchild, args=(peek.count,), daemon=True).start()
            case "pool-of-a-thread":
                threading.Thread(target=later.pool.submit, args=(later.attempt, peek.count), daemon=True).start()
            case "kernel-call":
                run = partial(kernel_of().call, lambda: peek.count())  # noqa: PLW0108 - a function the kernel calls
                threading.Thread(target=later.attempt, args=(run,), daemon=True).start()
            case "adapter-itself":
                run = partial(kernel_of()._capabilities.instance, "calendar", "fake")
                threading.Thread(target=later.attempt, args=(run,), daemon=True).start()
        return 1

    return module


@pytest.mark.parametrize(
    "how", ["thread", "timer", "pool", "thread-of-a-thread", "pool-of-a-thread", "kernel-call", "adapter-itself"]
)
def test_work_a_click_started_is_refused_after_the_click_returned(make_kernel, how):
    later = Later()
    kernel = make_kernel(a=leaving(how, later, lambda: kernel), b=calendar_service())
    operation = next(let for _, let in kernel.lets(OperationLet) if let.name == "poke")
    with kernel.resolve(CurrentUser).local("cli"):
        assert kernel.invoke(operation) == 1
    later.go.set()  # only now, with no click running anywhere, does the work the click left behind read
    assert later.done.acquire(timeout=scaled(5))
    assert len(later.outcomes) == 1
    assert "poke runs on a click" in str(later.outcomes[0])
    # The pool worker the click started serves a caller that descends from no click.
    assert later.pool.submit(kernel.resolve(Peek).count).result(scaled(5)) == 2
    later.pool.shutdown()


def test_a_click_that_hangs_refuses_nobody_else(make_kernel):
    held, release = threading.Event(), threading.Event()
    module = Module("a", "A.")

    @module.operation(read_only=False, private=True, agents="never", reversible=True, consent="click")
    def hold() -> int:
        """Wait."""
        held.set()
        release.wait(scaled(30))
        return 1

    @module.operation(read_only=False, private=True)
    def other(peek: Peek) -> int:
        """Count."""
        return peek.count()

    kernel = make_kernel(a=module, b=calendar_service())
    operations = {let.name: let for _, let in kernel.lets(OperationLet)}
    current = kernel.resolve(CurrentUser)
    peek = kernel.resolve(Peek)

    def click() -> None:
        with current.local("cli"):
            kernel.invoke(operations["hold"])

    def in_a_pool_inside_a_run() -> int:
        with ThreadPoolExecutor(1) as inner:
            return inner.submit(peek.count).result()

    clicker = threading.Thread(target=click)
    clicker.start()
    assert held.wait(scaled(5))
    try:
        # None of these descends from the click: an operation, a service called with no kernel run around it, the
        # same on a plain thread and on a plain pool, a kernel call on a thread, and hz's own adapter access.
        with current.local("cli"):
            assert kernel.invoke(operations["other"]) == 2
        assert peek.count() == 2
        assert _in_a_thread(peek.count) == 2
        assert _in_a_thread(lambda: kernel.call(in_a_pool_inside_a_run)) == 2
        with ThreadPoolExecutor(1) as pool:
            assert pool.submit(peek.count).result() == 2
            assert pool.submit(asyncio.run, asyncio.to_thread(peek.count)).result() == 2
        assert _in_a_thread(lambda: kernel._capabilities.instance("calendar", "fake"))[0].let.adapter == "fake"
    finally:
        release.set()
        clicker.join()


def test_a_pool_task_runs_under_its_submitter_s_mark_not_the_worker_s(make_kernel):
    # A shared pool whose worker a click started: the click's task is refused, an unrelated caller's task is not.
    pool, asked = ThreadPoolExecutor(1), []
    module = Module("a", "A.")

    @module.operation(read_only=False, private=True, agents="never", reversible=True, consent="click")
    def poke(peek: Peek) -> int:
        """Ask the shared pool."""
        asked.append(pool.submit(peek.count))
        return 1

    kernel = make_kernel(a=module, b=calendar_service())
    operation = next(let for _, let in kernel.lets(OperationLet) if let.name == "poke")
    with kernel.resolve(CurrentUser).local("cli"):
        kernel.invoke(operation)
    with pytest.raises(HeinzelError, match="poke runs on a click"):
        asked[0].result(scaled(5))
    # The worker the click started is not marked itself: an unrelated caller's done-callback runs on it unmarked.
    seen, called = [], threading.Event()
    gate = threading.Event()
    waiting = pool.submit(gate.wait, scaled(5))
    waiting.add_done_callback(lambda _: (seen.append(activity.clicked()), called.set()))
    gate.set()
    assert called.wait(scaled(5))
    assert seen == [None]
    assert pool.submit(kernel.resolve(Peek).count).result(scaled(5)) == 2
    pool.shutdown()


def test_an_interpreter_pool_is_left_alone():
    # Its tasks cross into another interpreter: wrapping one makes it unshareable, with or without a click.
    interpreter = pytest.importorskip("concurrent.futures.interpreter")
    with interpreter.InterpreterPoolExecutor(1) as pool:
        assert pool.submit(sum, [1, 2]).result(scaled(30)) == 3


def test_the_mark_is_wired_into_threads_and_pools_once():
    start, submit = threading.Thread.start, ThreadPoolExecutor.submit
    _followed_marks._wire()
    assert (threading.Thread.start, ThreadPoolExecutor.submit) == (start, submit)
    assert activity.clicked() is None


def _in_a_thread(call: Callable[[], Any]) -> Any:
    """Run `call` on a new thread without the caller's context, and give back what it did, or raise what it raised."""
    outcome: list[Any] = []

    def attempt() -> None:
        try:
            outcome.append(call())
        except HeinzelError as error:
            outcome.append(error)

    worker = threading.Thread(target=attempt)
    worker.start()
    worker.join()
    if isinstance(outcome[0], HeinzelError):
        raise outcome[0]
    return outcome[0]
