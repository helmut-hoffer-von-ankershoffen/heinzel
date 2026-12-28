"""Sign-ins hz runs (ADR 0136): which grants are asked for, progress, cancel, timeout, isolation, and no secret."""

import threading
from datetime import UTC, datetime
from typing import ClassVar

import pytest
from pydantic import SecretStr, ValidationError

from heinzel import (
    Document,
    Grant,
    GrantStatus,
    HeinzelError,
    Module,
    SeveralAccounts,
    SignInAccount,
    SignInField,
    SignInForm,
    SignInOutcome,
    SignInProgress,
    SignInSecret,
    SignInStatus,
)
from heinzel.kernel import CapabilityView, Config, Prompter, ScriptedPrompter
from heinzel.modules.system.connector import (
    ConnectorService,
    SignInFlow,
    SignIns,
    access,
    connect,
    disconnect,
    enter,
    rename,
)
from heinzel.modules.system.connector._sign_in import wanted
from heinzel.services.core._computer import computer_name
from heinzel.testing import scaled

pytestmark = pytest.mark.unit

READ = Grant(id="notes-read", title="Read your notes", explanation="Lets your Heinzels read notes.", default=True)
WRITE = Grant(id="notes-write", title="Change your notes", explanation="Lets your Heinzels edit notes.")
SHARE = Grant(id="notes-share", title="Share your notes", explanation="Lets your Heinzels share notes.")
PAGE = "https://accounts.notes.invalid/consent?scope=read"
OPENED: list[str] = []
NOW = datetime(2026, 11, 7, 9, 36, tzinfo=UTC)


def status(grant: Grant, state, *, needed: bool = False) -> GrantStatus:
    return GrantStatus(grant=grant, state=state, needed=needed)


@pytest.mark.parametrize(
    ("statuses", "allow", "asked"),
    [
        ([status(READ, "unknown"), status(WRITE, "unknown")], set(), {"notes-read"}),
        ([status(READ, "granted"), status(WRITE, "granted")], set(), {"notes-read", "notes-write"}),
        ([status(READ, "missing"), status(WRITE, "unknown")], {"notes-write"}, {"notes-write"}),
        (
            [status(READ, "missing", needed=True), status(SHARE, "missing", needed=True)],
            set(),
            {"notes-read", "notes-share"},
        ),
        ([status(READ, "granted"), status(WRITE, "missing")], {"notes-write"}, {"notes-read", "notes-write"}),
    ],
)
def test_a_sign_in_keeps_what_holds_or_is_needed_and_adds_only_what_is_allowed(statuses, allow, asked):
    assert wanted(statuses, frozenset(allow)) == asked


class Notes:
    def read(self, ref: str) -> Document:
        return Document(ref=ref, title=ref, text="body")


class Fake:
    """A provider that reports its page, then waits for the test or for `stop`."""

    calls: ClassVar[list[tuple[str, object]]] = []
    release = threading.Event()
    outcome = SignInOutcome(state="succeeded", message="Signed in.", account="ada@notes.invalid")
    tool = "ready"
    asks = ""
    raises: BaseException | None = None

    def status(self, *, live: bool) -> SignInStatus:
        Fake.calls.append(("status", live))
        return SignInStatus(
            signed_in=True,
            account="ada@notes.invalid",
            grants=[status(READ, "granted"), status(SHARE, "unknown")],
            tool=Fake.tool,
            install="brew install notes",
            live=live,
        )

    def sign_in(self, grants, progress, stop) -> SignInOutcome:
        Fake.calls.append(("sign_in", grants))
        if Fake.raises is not None:
            raise Fake.raises
        progress(SignInProgress(url=PAGE, finish_on="host", asks=Fake.asks))
        while not (Fake.release.is_set() or stop.is_set()):
            stop.wait(scaled(0.01))
        if stop.is_set():
            return SignInOutcome(state="cancelled", message="stopped by the caller")
        return Fake.outcome

    def sign_out(self) -> str:
        Fake.calls.append(("sign_out", None))
        return "gone"


@pytest.fixture
def sign_ins(make_kernel):
    Fake.calls = []
    Fake.release = threading.Event()
    Fake.outcome = SignInOutcome(state="succeeded", message="Signed in.", account="ada@notes.invalid")
    Fake.tool = "ready"
    Fake.raises = None
    module = Module("notes", "Reads Notes for tests.")
    module.provides("documents", modes={"read"}, hosts=["notes.invalid"])(Notes)
    module.sign_in(grants=[READ, WRITE, SHARE])(Fake)
    module.credential("button-token", purpose="token for buttons", service="notes", required=False)
    module.credential("other-token", purpose="not asked for by the sign-in", service="notes", required=False)
    kernel = make_kernel(notes=module)
    found = SignIns(kernel)
    found.clock = lambda: NOW
    OPENED.clear()
    found.opener = OPENED.append
    return found


def wait_for(sign_ins: SignIns, flow: str, state: str) -> None:
    for _ in range(500):
        if sign_ins.flow(flow).state == state:
            return
        threading.Event().wait(scaled(0.01))
    pytest.fail(f"never {state}: {sign_ins.flow(flow)}")


def test_the_status_lists_every_declared_grant_and_unknown_stays_unknown(sign_ins):
    access = sign_ins.access("notes", "Notes")
    assert [(g.grant.id, g.state) for g in access.status.grants] == [
        ("notes-read", "granted"),
        ("notes-share", "unknown"),
        ("notes-write", "unknown"),
    ]
    assert (access.status.live, access.flow, Fake.calls) == (False, None, [("status", False)])


def test_the_web_starts_a_sign_in_polls_its_page_and_sees_it_succeed(sign_ins):
    started = sign_ins.connect("notes", frozenset({"notes-write"}), wait=False, prompter=ScriptedPrompter())
    assert (started.state in {"starting", "waiting"}, started.grants) == (True, ["notes-read", "notes-write"])
    assert Fake.calls[0] == ("status", True)
    wait_for(sign_ins, started.id, "waiting")
    assert sign_ins.flow(started.id).progress == SignInProgress(url=PAGE, finish_on="host")
    assert sign_ins.open(started.id).id == started.id
    assert OPENED == [PAGE]
    Fake.release.set()
    wait_for(sign_ins, started.id, "succeeded")
    ended = sign_ins.flow(started.id)
    assert (ended.message, ended.account, ended.ended_at) == ("Signed in.", "ada@notes.invalid", NOW)
    assert sign_ins.access("notes", "Notes").flow == ended


def test_on_the_web_head_connect_neither_waits_nor_opens_the_page_without_a_click(sign_ins):
    started = connect(sign_ins, Prompter(), "notes")  # the web head's prompter: nobody is told
    assert started.state in {"starting", "waiting"}
    wait_for(sign_ins, started.id, "waiting")
    assert OPENED == []
    sign_ins.open(started.id)
    assert OPENED == [PAGE]
    sign_ins.cancel(started.id)


def test_one_press_starts_the_sign_in_and_opens_its_page_on_the_computer_hz_runs_on(sign_ins):
    started = connect(sign_ins, Prompter(), "notes", wait=False, show=True)
    wait_for(sign_ins, started.id, "waiting")
    for _ in range(500):
        if sign_ins.flow(started.id).opened is not None:
            break
        threading.Event().wait(scaled(0.01))
    assert (OPENED, sign_ins.flow(started.id).opened) == ([PAGE], True)
    assert sign_ins.access("notes", "Notes").computer == computer_name()
    sign_ins.cancel(started.id)


def test_a_page_no_browser_took_is_said_and_can_be_opened_again(sign_ins):
    def no_browser(url: str) -> None:
        raise FileNotFoundError(url)

    sign_ins.opener = no_browser
    started = connect(sign_ins, Prompter(), "notes", wait=False, show=True)
    for _ in range(500):
        if sign_ins.flow(started.id).opened is not None:
            break
        threading.Event().wait(scaled(0.01))
    assert (sign_ins.flow(started.id).state, sign_ins.flow(started.id).opened) == ("waiting", False)
    sign_ins.opener = OPENED.append
    assert sign_ins.open(started.id).opened is True
    assert OPENED == [PAGE]
    sign_ins.cancel(started.id)


def test_a_cancelled_sign_in_never_opens_its_page_afterwards(sign_ins, monkeypatch):
    late = threading.Event()

    def slow(self, grants, progress, stop) -> SignInOutcome:
        stop.wait(scaled(5))
        progress(SignInProgress(url=PAGE, finish_on="host"))
        late.set()
        return SignInOutcome(state="cancelled", message="stopped by the caller")

    monkeypatch.setattr(Fake, "sign_in", slow)
    started = connect(sign_ins, Prompter(), "notes", wait=False, show=True)
    ended = sign_ins.cancel(started.id)
    assert late.wait(scaled(5))
    assert (ended.state, ended.opened, OPENED) == ("cancelled", None, [])


def test_with_nothing_held_needed_or_allowed_a_first_sign_in_asks_for_the_defaults(sign_ins, monkeypatch):
    def nothing(self, *, live: bool) -> SignInStatus:
        return SignInStatus(signed_in=False, grants=[status(READ, "missing"), status(WRITE, "missing")], live=live)

    monkeypatch.setattr(Fake, "status", nothing)
    Fake.release.set()
    ended = sign_ins.connect("notes", frozenset(), wait=True, prompter=ScriptedPrompter())
    assert (ended.state, ended.grants) == ("succeeded", ["notes-read"])


def test_nothing_opens_while_the_tool_still_stops(sign_ins, monkeypatch):
    """Another device presses "Open the page again" between the cancel and the end of the vendor's tool."""
    ended = threading.Event()

    def lingers(_self, _grants, progress, stop):
        progress(SignInProgress(url=PAGE, finish_on="host"))
        stop.wait(scaled(10))
        ended.wait(scaled(10))
        return SignInOutcome(state="cancelled", message="stopped by the caller")

    monkeypatch.setattr(Fake, "sign_in", lingers)
    flow = connect(sign_ins, Prompter(), "notes", wait=False, show=True)
    wait_for(sign_ins, flow.id, "waiting")
    for _ in range(500):
        if OPENED:
            break
        threading.Event().wait(scaled(0.01))
    running = sign_ins._running(flow.id)
    canceller = threading.Thread(target=sign_ins.cancel, args=(flow.id,))
    canceller.start()
    try:
        assert running.stop.wait(scaled(10))
        with pytest.raises(HeinzelError, match="being stopped"):
            sign_ins.open(flow.id)
        assert OPENED == [PAGE]
    finally:
        ended.set()
        canceller.join()
    assert sign_ins.flow(flow.id).state == "cancelled"


def test_a_page_that_finishes_anywhere_is_left_to_the_browser_at_hand(sign_ins, monkeypatch):
    """The web app always asks with `show`, and offers such a page as a link; a caller who waits here has it opened."""

    def anywhere(_self, _grants, progress, stop):
        progress(SignInProgress(url=PAGE, code="ABCD-1234", finish_on="anywhere"))
        if stop.is_set() or not Fake.release.wait(scaled(10)):
            return SignInOutcome(state="cancelled", message="stopped by the caller")
        return Fake.outcome

    monkeypatch.setattr(Fake, "sign_in", anywhere)
    flow = connect(sign_ins, Prompter(), "notes", wait=False, show=True)
    wait_for(sign_ins, flow.id, "waiting")
    Fake.release.set()
    wait_for(sign_ins, flow.id, "succeeded")
    assert OPENED == []
    assert sign_ins.flow(flow.id).opened is None
    connect(sign_ins, ScriptedPrompter([]), "notes", wait=True)
    assert OPENED == [PAGE]


def test_an_ended_sign_in_leaves_no_timer_behind(sign_ins):
    """Pressed again and again, each attempt kept a thread for the rest of its quarter of an hour."""
    flows = [connect(sign_ins, Prompter(), "notes", wait=False, show=True).id for _ in range(5)]
    sign_ins.cancel(flows[-1])
    for flow in flows:
        timer = sign_ins._running(flow).timer
        timer.join(scaled(10))
        assert not timer.is_alive()


def test_the_cli_waits_is_told_the_page_once_and_it_opens_here(sign_ins):
    prompter = ScriptedPrompter()
    threading.Timer(0.05, Fake.release.set).start()
    ended = sign_ins.connect("notes", frozenset(), wait=True, prompter=prompter)
    assert ended.state == "succeeded"
    assert prompter.transcript == [f"Sign in on this page: {PAGE}"]
    assert OPENED == [PAGE]


def test_a_page_the_person_has_to_know_something_about_opens_only_by_their_own_hand(sign_ins, monkeypatch):
    asks = "words.example asks you to sign in at notes.invalid."
    monkeypatch.setattr(Fake, "asks", asks)
    prompter = ScriptedPrompter()
    started = sign_ins.connect("notes", frozenset(), wait=False, prompter=prompter, show=True)
    wait_for(sign_ins, started.id, "waiting")
    assert sign_ins.flow(started.id).progress.asks == asks
    Fake.release.set()
    wait_for(sign_ins, started.id, "succeeded")
    assert (OPENED, prompter.transcript) == ([], []), "the page says it; nobody waits at a terminal"
    assert sign_ins.connect("notes", frozenset(), wait=True, prompter=prompter).state == "succeeded"
    assert prompter.transcript[:2] == [asks, f"Sign in on this page: {PAGE}"]
    assert "Open it yourself" in prompter.transcript[2]
    assert OPENED == []


def test_cancel_stops_the_tool_and_says_nothing_changed(sign_ins):
    started = sign_ins.connect("notes", frozenset(), wait=False, prompter=ScriptedPrompter())
    wait_for(sign_ins, started.id, "waiting")
    cancelled = sign_ins.cancel(started.id)
    assert (cancelled.state, cancelled.message) == ("cancelled", "The sign-in was cancelled; nothing changed.")
    with pytest.raises(HeinzelError, match="already ended"):
        sign_ins.open(started.id)


def test_a_sign_in_that_gets_no_consent_in_time_times_out(sign_ins):
    sign_ins.timeout = 0.05
    ended = sign_ins.connect("notes", frozenset(), wait=True, prompter=ScriptedPrompter())
    assert (ended.state, ended.message) == ("timed-out", "No consent arrived within 0.000833333 minutes; try again.")


def test_asking_again_stops_the_sign_in_still_running(sign_ins):
    first = sign_ins.connect("notes", frozenset(), wait=False, prompter=ScriptedPrompter())
    wait_for(sign_ins, first.id, "waiting")
    second = sign_ins.connect("notes", frozenset({"notes-write"}), wait=False, prompter=ScriptedPrompter())
    wait_for(sign_ins, first.id, "cancelled")
    assert sign_ins.flow(second.id).state in {"starting", "waiting"}
    sign_ins.cancel(second.id)


@pytest.mark.parametrize(
    ("raised", "message"),
    [
        (HeinzelError("No OAuth client: run notes setup."), "No OAuth client: run notes setup."),
        (RuntimeError("token=ya29.secret"), "The sign-in failed (RuntimeError)."),
    ],
)
def test_a_failing_provider_fails_the_sign_in_without_its_exception_text(sign_ins, raised, message):
    Fake.raises = raised
    ended = sign_ins.connect("notes", frozenset(), wait=True, prompter=ScriptedPrompter())
    assert (ended.state, ended.message) == ("failed", message)


@pytest.mark.parametrize("raised", [SystemExit(1), KeyboardInterrupt()])
def test_a_provider_escaping_with_a_base_exception_still_ends_the_sign_in(sign_ins, raised):
    from heinzel.modules.system.connector import _sign_in

    Fake.raises = raised
    running = _sign_in._Running(SignInFlow(id="f", connector="notes", state="starting", grants=[], started_at=NOW))
    with pytest.raises(type(raised)):
        sign_ins._run(running, sign_ins._let("notes"), Fake(), frozenset(), lambda _: None)
    assert running.done.is_set()
    assert (running.flow.state, running.flow.message) == ("failed", "The sign-in stopped unexpectedly.")


def test_asking_again_waits_for_the_first_tool_to_stop(sign_ins):
    first = sign_ins.connect("notes", frozenset(), wait=False, prompter=ScriptedPrompter())
    wait_for(sign_ins, first.id, "waiting")
    sign_ins.connect("notes", frozenset(), wait=False, prompter=ScriptedPrompter())
    assert sign_ins.flow(first.id).state == "cancelled"  # ended before the second provider started


def test_a_missing_tool_refuses_to_start_and_names_its_supported_install(sign_ins):
    Fake.tool = "missing"
    with pytest.raises(HeinzelError, match=r"its tool is missing\. Install it: brew install notes"):
        sign_ins.connect("notes", frozenset(), wait=False, prompter=ScriptedPrompter())


def test_unknown_names_say_what_exists(sign_ins):
    with pytest.raises(HeinzelError, match="'mail' has no sign-in hz can run; the connectors that have one are: notes"):
        sign_ins.access("mail", "Mail")
    with pytest.raises(HeinzelError, match="has no grant notes-delete; its grants are: notes-read, notes-share"):
        sign_ins.connect("notes", frozenset({"notes-delete"}), wait=False, prompter=ScriptedPrompter())
    with pytest.raises(HeinzelError, match="No sign-in 'nope' is known here"):
        sign_ins.flow("nope")


def test_open_needs_a_page_and_a_browser(sign_ins):
    started = sign_ins.connect("notes", frozenset(), wait=False, prompter=ScriptedPrompter())
    wait_for(sign_ins, started.id, "waiting")

    def no_browser(url: str) -> None:
        raise FileNotFoundError(url)

    sign_ins.opener = no_browser
    with pytest.raises(HeinzelError, match=r"No browser opened on this machine \(FileNotFoundError\)"):
        sign_ins.open(started.id)
    sign_ins.cancel(started.id)


def untold(self, *, live: bool) -> SignInStatus:
    """A vendor whose tool doesn't say which grants hold, only who signed in when it is asked."""
    grants = [status(grant, "unknown") for grant in (READ, WRITE, SHARE)]
    return SignInStatus(signed_in=live, account="ada@notes.invalid" if live else "", grants=grants, live=live)


def signed_in(sign_ins, *allow: str) -> SignInFlow:
    Fake.release.set()
    return sign_ins.connect("notes", frozenset(allow), wait=True, prompter=ScriptedPrompter())


def test_one_press_asks_for_reading_until_the_person_allowed_more_and_then_for_that(sign_ins, monkeypatch):
    monkeypatch.setattr(Fake, "status", untold)
    first = sign_ins.access("notes", "Notes")
    assert (first.asks, first.remembered) == (["notes-read"], False)  # the web app asks the person before it asks
    assert signed_in(sign_ins).grants == ["notes-read"]
    assert signed_in(sign_ins, "notes-write").grants == ["notes-read", "notes-write"]
    later = SignIns(sign_ins._kernel)  # hz was restarted since
    later.opener = OPENED.append
    known = later.access("notes", "Notes")
    assert (known.asks, known.remembered) == (["notes-read", "notes-write"], True)
    assert signed_in(later).grants == ["notes-read", "notes-write"]
    # What the person chooses now is what counts, also when it is less than last time.
    assert signed_in(later, "notes-read").grants == ["notes-read"]
    assert later.access("notes", "Notes").asks == ["notes-read"]


def test_a_sign_in_that_did_not_succeed_changes_nothing_about_the_next_one(sign_ins, monkeypatch):
    monkeypatch.setattr(Fake, "status", untold)
    Fake.outcome = SignInOutcome(state="failed", message="Access was refused.")
    assert signed_in(sign_ins, "notes-write").state == "failed"
    after = sign_ins.access("notes", "Notes")
    assert (after.asks, after.remembered) == (["notes-read"], False)


def test_a_sign_out_forgets_what_was_allowed(sign_ins, monkeypatch):
    monkeypatch.setattr(Fake, "status", untold)
    signed_in(sign_ins, "notes-write")
    left = sign_ins.disconnect("notes", "Notes")
    assert (left.asks, left.remembered) == (["notes-read"], False)


def test_what_the_vendor_says_the_person_took_back_is_not_asked_for_again(sign_ins, monkeypatch):
    signed_in(sign_ins, "notes-write")

    def taken_back(self, *, live: bool) -> SignInStatus:
        return SignInStatus(signed_in=True, grants=[status(READ, "granted"), status(WRITE, "missing")], live=live)

    monkeypatch.setattr(Fake, "status", taken_back)
    assert sign_ins.access("notes", "Notes").asks == ["notes-read"]


def test_nothing_is_asked_for_a_capability_the_person_gave_to_none(make_kernel, monkeypatch):
    """They said no to it in the setup after they had allowed it once."""
    monkeypatch.setattr(Fake, "status", untold)
    monkeypatch.setattr(Fake, "release", threading.Event())
    letters = Grant(id="letters", title="Read letters", explanation="Reads letters.", capability="documents")

    def built(**settings) -> SignIns:
        module = Module("notes", "Reads Notes for tests.")
        module.provides("documents", modes={"read"}, hosts=["notes.invalid"])(Notes)
        module.sign_in(grants=[READ, letters])(Fake)
        found = SignIns(make_kernel(notes=module, **settings))
        found.opener = OPENED.append
        return found

    assert signed_in(built(), "letters").grants == ["letters", "notes-read"]
    assert built().access("notes", "Notes").asks == ["notes-read", "letters"]
    declined = built(config=Config(files=(), data={"capabilities": {"documents": "none"}}))
    assert declined.access("notes", "Notes").asks == ["notes-read"]


@pytest.mark.parametrize("kept", ["", "{", '{"a": 1}', "[1, null]", "[]"])
def test_a_damaged_note_of_last_time_is_none(sign_ins, monkeypatch, kept):
    monkeypatch.setattr(Fake, "status", untold)
    signed_in(sign_ins, "notes-write")
    [note] = (sign_ins._kernel.settings.state_dir / "sign-in-grants").iterdir()
    assert note.read_text() == '["notes-read", "notes-write"]\n'  # names of grants, nothing of the person
    note.write_text(kept)
    after = sign_ins.access("notes", "Notes")
    assert (after.asks, after.remembered) == (["notes-read"], False)


def test_a_sign_in_names_its_account_also_when_the_tool_does_not(sign_ins, monkeypatch):
    monkeypatch.setattr(Fake, "status", untold)
    Fake.outcome = SignInOutcome(state="succeeded", message="Signed in.")
    assert signed_in(sign_ins).account == "ada@notes.invalid"


def test_disconnect_signs_out_through_the_provider(sign_ins):
    access = sign_ins.disconnect("notes", "Notes")
    assert (access.message, ("sign_out", None) in Fake.calls) == ("gone", True)


def test_the_report_offers_the_in_app_sign_in_first(make_kernel, sign_ins):
    kernel = sign_ins._kernel
    [connector] = ConnectorService(kernel, kernel.resolve(CapabilityView), sign_ins).report().connectors
    assert (connector.sign_in, connector.connect) == (True, ["hz system connector connect notes"])


class _Interrupted(threading.Event):
    """A done event whose first wait is interrupted, as Ctrl-C does in a terminal."""

    interrupted = False

    def wait(self, timeout: float | None = None) -> bool:
        if not _Interrupted.interrupted:
            _Interrupted.interrupted = True
            raise KeyboardInterrupt
        return super().wait(timeout)


def test_ctrl_c_while_waiting_stops_the_vendors_tool(sign_ins, monkeypatch):
    from heinzel.modules.system.connector import _sign_in

    _Interrupted.interrupted = False
    running = _sign_in._Running
    monkeypatch.setattr(_sign_in, "_Running", lambda flow: running(flow, done=_Interrupted()))
    with pytest.raises(KeyboardInterrupt):
        sign_ins.connect("notes", frozenset(), wait=True, prompter=ScriptedPrompter())
    [flow] = [r.flow for r in sign_ins._flows.values()]
    assert flow.state == "cancelled"


class Kept:
    """The credential store, as far as a pasted secret reaches it."""

    def __init__(self) -> None:
        self.values: list[tuple[str, str]] = []

    def set(self, let, value: str) -> None:
        self.values.append((let.name, value))


def asks_for_a_token(self, *, live: bool) -> SignInStatus:
    secret = SignInSecret(name="button-token", title="Token for buttons", begins="btn-", stored=False)
    return SignInStatus(signed_in=True, secrets=[secret], live=live)


def test_a_pasted_secret_the_sign_in_asks_for_goes_only_to_the_credential_store(sign_ins, monkeypatch, caplog):
    monkeypatch.setattr(Fake, "status", asks_for_a_token)
    kept = Kept()
    sign_ins.store("notes", "button-token", "  btn-pasted-value \n", kept)
    assert kept.values == [("button-token", "btn-pasted-value")]
    assert "pasted-value" not in caplog.text


@pytest.mark.parametrize(
    ("secret", "value", "message"),
    [
        ("other-token", "v", "asks for no secret"),
        ("unheard-of", "v", "asks for no secret"),
        ("button-token", "   ", "Nothing was entered."),
        ("button-token", "usr-pasted-value", "the one asked for here begins with btn-$"),
    ],
)
def test_nothing_else_can_be_written_through_a_sign_in(sign_ins, monkeypatch, secret, value, message):
    monkeypatch.setattr(Fake, "status", asks_for_a_token)
    kept = Kept()
    with pytest.raises(HeinzelError, match=message):
        sign_ins.store("notes", secret, value, kept)
    assert kept.values == []


class Family(Fake):
    """The sign-in of one account beside the connector's own; what it holds is its own too."""

    def __init__(self, name: str) -> None:
        self.name = name

    def status(self, *, live: bool) -> SignInStatus:
        return SignInStatus(signed_in=False, grants=[status(READ, "missing", needed=True)], live=live)

    def sign_out(self) -> str:
        del Notebooks.names[self.name]
        return f"{self.name} is removed."


class Notebooks(Fake):
    """A provider that reads several accounts."""

    names: ClassVar[dict[str, str]] = {}

    def accounts(self) -> list[SignInAccount]:
        others = [SignInAccount(name=name, account=who, signed_in=True) for name, who in self.names.items()]
        return [SignInAccount(name="Notes", signed_in=True, first=True), *others]

    def for_account(self, name: str) -> Family:
        return Family(name)

    def rename_account(self, name: str, to: str) -> None:
        if name not in self.names:
            msg = f"There is no account called {name}."
            raise HeinzelError(msg)
        self.names[to] = self.names.pop(name)


@pytest.fixture
def several(sign_ins, make_kernel, monkeypatch):
    monkeypatch.setattr(Notebooks, "names", {"Family": "family@notes.invalid"})
    module = Module("notes", "Reads Notes for tests.")
    module.provides("documents", modes={"read"}, hosts=["notes.invalid"])(Notes)
    module.sign_in(grants=[READ, WRITE, SHARE])(Notebooks)
    kernel = make_kernel(notes=module)
    found = SignIns(kernel)
    service = ConnectorService(kernel, kernel.resolve(CapabilityView), found)
    return found, service


def test_a_connector_of_several_accounts_lists_them_and_one_of_one_account_none(sign_ins, several):
    _, service = several
    assert isinstance(Notebooks(), SeveralAccounts)
    assert [(each.name, each.account, each.first) for each in access(service, "notes").accounts] == [
        ("Notes", "", True),
        ("Family", "family@notes.invalid", False),
    ]
    assert sign_ins.access("notes", "Notes").accounts == []


def test_an_account_has_a_status_and_a_sign_in_of_its_own(several):
    sign_ins, service = several
    seen = access(service, "notes", account="Family")
    assert [(each.grant.id, each.state) for each in seen.status.grants] == [("notes-read", "missing")]  # no other added
    started = connect(sign_ins, Prompter(), "notes", account="Work")
    assert (started.account_name, started.grants) == ("Work", ["notes-read"])
    wait_for(sign_ins, started.id, "waiting")
    assert access(service, "notes").flow is None  # the connector's own shows no other's
    assert access(service, "notes", account="Work").flow.id == started.id
    sign_ins.cancel(started.id)


def test_an_account_is_renamed_and_removed(several):
    sign_ins, service = several
    renamed = rename(service, sign_ins, "notes", "Family", "Home")
    assert [each.name for each in renamed.accounts] == ["Notes", "Home"]
    with pytest.raises(HeinzelError, match="no account called Family"):
        rename(service, sign_ins, "notes", "Family", "Home")
    removed = disconnect(service, sign_ins, "notes", account="Home")
    assert (removed.message, [each.name for each in removed.accounts]) == ("Home is removed.", ["Notes"])
    assert ("sign_out", None) not in Fake.calls


def test_a_connector_of_one_account_refuses_a_second(sign_ins):
    for act in (
        lambda: sign_ins.connect("notes", frozenset(), wait=False, prompter=ScriptedPrompter(), account="Family"),
        lambda: sign_ins.disconnect("notes", "Notes", "Family"),
        lambda: sign_ins.rename("notes", "Notes", "Family", "Home"),
    ):
        with pytest.raises(HeinzelError, match="notes reads one account only"):
            act()
    assert "one account only" in sign_ins.access("notes", "Notes", account="Family").status.problem
    assert Fake.calls == []


def test_a_provider_that_can_not_list_its_accounts_still_shows_its_sign_in(several, monkeypatch):
    _, service = several

    def broken(self: Notebooks) -> list[SignInAccount]:
        raise RuntimeError

    monkeypatch.setattr(Notebooks, "accounts", broken)
    seen = access(service, "notes")
    assert (seen.accounts, seen.status.signed_in) == ([], True)


class Typed(Fake):
    """A provider whose vendor has no consent page: the person types an address and an app password."""

    tried: ClassVar[list[dict[str, str]]] = []
    answer: ClassVar[SignInOutcome | Exception] = SignInOutcome(state="succeeded", message="Signed in.")

    def fields(self) -> list[SignInField]:
        return [
            SignInField(id="address", title="Address", value="ada@notes.invalid"),
            SignInField(id="app-password", title="App password", hint="Not your usual one.", secret=True),
            SignInField(id="server", title="Server", optional=True),
        ]

    def sign_in_with(self, values) -> SignInOutcome:
        self.tried.append({key: value.get_secret_value() for key, value in values.items()})
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer


@pytest.fixture
def typed(sign_ins, make_kernel, monkeypatch):
    monkeypatch.setattr(Typed, "tried", [])
    module = Module("notes", "Reads Notes for tests.")
    module.provides("documents", modes={"read"}, hosts=["notes.invalid"])(Notes)
    module.sign_in(grants=[READ])(Typed)
    kernel = make_kernel(notes=module)
    found = SignIns(kernel)
    service = ConnectorService(kernel, kernel.resolve(CapabilityView), found)

    def press(**values: str):
        return enter(service, found, "notes", {k.replace("_", "-"): SecretStr(v) for k, v in values.items()})

    return service, press


def test_what_a_connector_wants_typed_is_shown_and_reaches_only_its_provider(typed, sign_ins):
    service, press = typed
    assert isinstance(Typed(), SignInForm)
    seen = access(service, "notes")
    assert [(each.id, each.secret, each.optional, each.value) for each in seen.fields] == [
        ("address", False, False, "ada@notes.invalid"),
        ("app-password", True, False, ""),
        ("server", False, True, ""),
    ]
    done = press(address="ada@notes.invalid", app_password="abcd efgh", server=" ")
    assert done.message == "Signed in."
    assert Typed.tried == [{"address": "ada@notes.invalid", "app-password": "abcd efgh"}]
    assert "abcd" not in done.model_dump_json()
    assert sign_ins.access("notes", "Notes").fields == []


@pytest.mark.parametrize(
    ("answer", "message"),
    [
        (SignInOutcome(state="failed", message="The server refused it."), "The server refused it."),
        (HeinzelError("No such server."), "No such server."),
        (ValueError("abcd efgh"), r"The sign-in failed \(ValueError\)\."),
    ],
)
def test_a_refusal_says_what_the_connector_says_and_never_what_was_typed(typed, monkeypatch, answer, message):
    _, press = typed
    monkeypatch.setattr(Typed, "answer", answer)
    with pytest.raises(HeinzelError, match=f"^{message}$") as raised:
        press(address="ada@notes.invalid", app_password="abcd efgh")
    assert raised.value.__cause__ is None


def test_what_is_missing_or_unknown_is_not_tried(typed, sign_ins):
    _, press = typed
    with pytest.raises(HeinzelError, match=r"^Still missing: App password\.$"):
        press(address="ada@notes.invalid", app_password=" ")
    with pytest.raises(HeinzelError, match="has no field pin"):
        press(address="ada@notes.invalid", app_password="x", pin="1234")
    assert Typed.tried == []
    with pytest.raises(HeinzelError, match="Notes signs in on its own page"):
        sign_ins.enter("notes", "Notes", {})


def test_a_secret_field_never_carries_a_value():
    with pytest.raises(ValidationError, match="never what is kept"):
        SignInField(id="app-password", title="App password", secret=True, value="abcd")


def test_a_field_can_be_a_file_and_name_the_page_that_makes_it():
    field = SignInField(id="key", title="Key", url=" https://keys.invalid/new?own=1 ", file=True, secret=True)
    assert (field.url, field.file) == ("https://keys.invalid/new?own=1", True)
    with pytest.raises(ValidationError):
        SignInField(id="key", title="Key", url="http://keys.invalid")
