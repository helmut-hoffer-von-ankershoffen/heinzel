"""Models of the connector module."""

from typing import Literal

from pydantic import AwareDatetime, ConfigDict, Field, ValidationInfo, field_validator

from heinzel import Check, Login
from heinzel.kernel import FlowState, How, Mode, SignInProgress, SignInStatus
from heinzel.spec._model import BaseModel

State = Literal["connected", "not-signed-in", "not-bound", "attention", "unknown"]
"""A connector's state from its offline checks (ADR 0055): signed in and serving something; its tool has no sign-in;
it serves no capability; another check needs attention; or nothing says, so only a live test can tell."""


class ConnectorCapability(BaseModel):
    """A capability one of the connector's adapters provides, and whether that adapter serves it."""

    capability: str = Field(description="The capability, e.g. `tracker`.")
    title: str = Field(description="Its name for people, e.g. `Tracker`.")
    adapter: str = Field(description="The connector's adapter for it, the name bindings use, e.g. `github`.")
    modes: list[Mode] = Field(description="The modes the adapter serves.")
    used: bool = Field(description="Whether this adapter serves the capability now, for everything or for one module.")
    bound: str | None = Field(description="The adapter that serves the capability now, this one or another; none.")
    how: How = Field(description="How that adapter was chosen.")


class Tool(BaseModel):
    """A capability method the connector implements: what hz can do through it."""

    capability: str = Field(description="The capability, e.g. `code-host`.")
    method: str = Field(description="The method, e.g. `merged_pull_requests`.")
    mode: Mode = Field(description="`read` or `write`; writes run only from publish operations.")
    summary: str = Field(description="What the method does, the first line of its docstring.")


class Connector(BaseModel):
    """A module that provides adapters, with its state, sign-in, tools and the commands that connect it."""

    name: str = Field(description="Qualified name of the module, e.g. `github`; `hz system connector test` takes it.")
    title: str = Field(description="Its name for people, e.g. `GitHub`.")
    summary: str = Field(description="What it connects, the module's summary.")
    distribution: str = Field(description="The distribution that ships it.")
    builtin: bool = Field(description="Whether it is part of the core rather than a plugin.")
    state: State = Field(description="Connected, not signed in, not bound, needs attention, or unknown until tested.")
    login: Login | None = Field(description="What its checks found about its sign-in; none if its tool has none.")
    capabilities: list[ConnectorCapability] = Field(description="The capabilities its adapters provide.")
    tools: list[Tool] = Field(description="The capability methods its adapters implement, with their modes.")
    checks: list[Check] = Field(description="Its offline health checks, as doctor runs them.")
    connect: list[str] = Field(description="Command lines that sign its tool in, run by the person in a terminal.")
    bind: list[str] = Field(description="Command lines that make it serve the capabilities it doesn't serve yet.")
    testable: bool = Field(description="Whether it has a live test (`hz system connector test`).")
    sign_in: bool = Field(
        default=False, description="Whether hz runs its sign-in itself (`hz system connector connect`), no terminal."
    )


class AdapterCandidate(BaseModel):
    """An adapter that can serve a capability, and the state of its connector."""

    adapter: str = Field(description="The name bindings use, e.g. `github`.")
    connector: str = Field(description="Qualified name of the module that provides it.")
    title: str = Field(description="Its connector's name for people, e.g. `GitHub`.")
    state: State = Field(description="Its connector's state.")


class CapabilityChoice(BaseModel):
    """A capability, the adapter serving it and how it was chosen, and every adapter that could."""

    capability: str = Field(description="The capability, e.g. `code-host`.")
    title: str = Field(description="Its name for people, e.g. `Code host`.")
    purpose: str = Field(description="What it is for, in a few plain words, e.g. `pull requests and reviews`.")
    key: str = Field(description="Its configuration key, e.g. `capabilities.code_host`.")
    bound: str | None = Field(description="The adapter that serves it now; none.")
    how: How = Field(description="How that adapter was chosen.")
    problem: str | None = Field(
        description="Why the chosen adapter can't serve it, e.g. not installed; none if it can."
    )
    candidates: list[AdapterCandidate] = Field(description="Every installed adapter that provides it.")
    find: str = Field(description="The command line that finds a plugin providing it.")


class ConnectorReport(BaseModel):
    """Every connector, and for every capability who serves it and who could."""

    connectors: list[Connector] = Field(description="Every module that provides adapters, by title.")
    capabilities: list[CapabilityChoice] = Field(description="Every capability the core defines, by title.")


class ConnectorTest(BaseModel):
    """The outcome of a connector's live test: one cheap read-only call through its tool."""

    name: str = Field(description="Qualified name of the module tested.")
    passed: bool = Field(description="Whether every live check is up.")
    latency_ms: int = Field(description="How long the test took, in milliseconds.")
    login: Login | None = Field(description="Who the tool says it is signed in as, if it says.")
    checks: list[Check] = Field(description="The live checks: what was called and what came back.")


class ConnectorAccount(BaseModel):
    """One of the accounts a connector reads at once, such as Private and Family."""

    model_config = ConfigDict(from_attributes=True)

    name: str = Field(description="What you call it.")
    account: str = Field(default="", description="Who it is, as the vendor names them; empty if unsaid.")
    signed_in: bool | None = Field(default=None, description="Whether there is a sign-in; none if nothing says.")
    first: bool = Field(default=False, description="Whether it is the connector's own, which can't be removed.")


class ConnectorField(BaseModel):
    """One thing you give to sign a connector in that its vendor's page does not ask for."""

    model_config = ConfigDict(from_attributes=True)

    id: str = Field(description="What `enter` takes it as.")
    title: str = Field(description="What it is, e.g. `App password`.")
    hint: str = Field(default="", description="What to type, or where to get it; empty if plain.")
    url: str = Field(default="", description="The vendor's page where it is made; empty if there is none.")
    file: bool = Field(default=False, description="Whether it is a small text file to choose, given as what it says.")
    secret: bool = Field(default=False, description="Whether it is hidden and never shown again.")
    optional: bool = Field(default=False, description="Whether it may stay empty.")
    value: str = Field(default="", description="What is kept now; always empty for a secret.")

    @field_validator("value")
    @classmethod
    def _never_a_secret(cls, value: str, info: ValidationInfo) -> str:
        """A connector with a class of its own for its fields gets no kept secret onto a page or a terminal either."""
        return "" if info.data.get("secret", True) else value


class SignInFlow(BaseModel):
    """A sign-in hz runs for the person through the vendor's tool; the consent click on the vendor's page is theirs."""

    id: str = Field(description="What `hz system connector flow`, `cancel` and `open` take.")
    connector: str = Field(description="Qualified name of the connector signing in.")
    account_name: str = Field(
        default="", description="Which of its accounts, by the name you gave it; empty for the connector's own."
    )
    state: FlowState = Field(description="starting, waiting (for consent), succeeded, failed, cancelled, timed-out.")
    grants: list[str] = Field(description="Every grant asked for: what the sign-in holds once it succeeds.")
    progress: SignInProgress | None = Field(
        default=None, description="The vendor's consent page, once its tool gave it; where it must be opened."
    )
    opened: bool | None = Field(
        default=None,
        description="Whether the consent page was opened in the browser of the computer hz runs on; none until it was "
        "asked to.",
    )
    message: str = Field(default="", description="What happened, in plain words; what to do if it failed.")
    account: str = Field(default="", description="Who is signed in, once it succeeded and the tool says.")
    started_at: AwareDatetime = Field(description="When it started.")
    ended_at: AwareDatetime | None = Field(default=None, description="When it ended; none while it runs.")


class Access(BaseModel):
    """A connector's sign-in as its own provider sees it: account, grants, and what can be done (ADR 0136)."""

    name: str = Field(description="Qualified name of the module, as `hz system connector list` names it.")
    title: str = Field(description="Its name for people, e.g. `Google`.")
    status: SignInStatus = Field(description="Who is signed in, which grants hold, and whether the tool can run.")
    asks: list[str] = Field(
        default_factory=list,
        description="The grants a sign-in asks for when nothing else is chosen: what holds or is needed, and what the "
        "person allowed last time.",
    )
    remembered: bool = Field(
        default=False,
        description="Whether hz knows what the person allowed last time. If not, and a grant's state is unknown, a "
        "head lets them choose first, so that a new sign-in takes nothing away unnoticed.",
    )
    computer: str = Field(
        default="", description="What the computer hz runs on is called: the sign-in finishes there; empty if unknown."
    )
    flow: SignInFlow | None = Field(default=None, description="Its sign-in running now or ended last; none.")
    accounts: list[ConnectorAccount] = Field(
        default_factory=list[ConnectorAccount],
        description="The accounts it reads at once, its own first; empty when it can have only one.",
    )
    fields: list[ConnectorField] = Field(
        default_factory=list[ConnectorField],
        description="What you give to sign it in; when all of it is optional, the vendor's own page follows.",
    )
    message: str = Field(default="", description="What the request did, such as signing out; empty if nothing.")
