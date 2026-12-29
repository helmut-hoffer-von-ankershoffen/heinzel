"""The access module of ai: how hz reaches AI, chosen like the theme (ADR 0057).

An AI access option is an adapter of the `ai-access` capability: `claude-code` (the Claude Code CLI, from
`system.runner`), `gateway` (a company CLI described in `[ai.access]`) or one a plugin adds, also by providing
`ai-models`, whose models hz's own engine runs (ADR 0159). `[capabilities] ai_access`
is the one choice; `hz ai access use <name>` sets it, and binds the agent runner the option names so the chat follows.
"""

import logging
from typing import Annotated

from pydantic import Field, SecretStr
from rich.console import Group, RenderableType
from rich.table import Table
from rich.text import Text

from heinzel import (
    AccessStatus,
    Adapters,
    AiAccess,
    Check,
    ConfiguredApiAccess,
    Credentials,
    CurrentUser,
    HeinzelError,
    Kernel,
    Module,
    Progress,
)
from heinzel.kernel import AiAccessWebSignIn, AiModelOptions, clean_text
from heinzel.kernel._logging import log_event
from heinzel.modules.ai.access._chatgpt import CHATGPT_LOGIN, ChatGptAccess
from heinzel.modules.ai.access._chatgpt import HOSTS as CHATGPT_HOSTS
from heinzel.modules.ai.access._chatgpt import NAME as CHATGPT
from heinzel.modules.ai.access._configured import TrustedConfiguredApiAccess
from heinzel.modules.ai.access._engine_runner import ENGINE, EngineRunner
from heinzel.modules.ai.access._gateway import NAME as GATEWAY
from heinzel.modules.ai.access._gateway import GatewayAccess, configured_hosts
from heinzel.modules.ai.access._models import (
    ADAPTER_PATTERN,
    AccessList,
    AccessOption,
    AccessSettings,
    AccessTestReport,
    AccessUse,
)
from heinzel.modules.ai.access._plugin_models import PluginModelOptions
from heinzel.modules.ai.access._pydantic import API_KEY, PydanticAiAccess, model_hosts
from heinzel.modules.ai.access._pydantic import NAME as PYDANTIC_AI
from heinzel.modules.ai.access._service import AccessService
from heinzel.services.ai._sign_in import keep_key
from heinzel.services.core._heinzel_news import tell
from heinzel.services.core._own_keychain import own_keychain
from heinzel.spec._model import BaseModel

logger = logging.getLogger(__name__)

module = Module(
    "access",
    "Pick how hz reaches AI: Claude Code, your company's gateway, or an option a plugin adds.",
    inspects=["ai-access:read"],
)
module.settings(AccessSettings)


module.service(PydanticAiAccess)
module.service(ConfiguredApiAccess, TrustedConfiguredApiAccess)
module.service(AccessService)
module.provides("ai-access", modes={"read"}, hosts=configured_hosts, name=GATEWAY)(GatewayAccess)
module.add(API_KEY)
module.provides("ai-access", modes={"read"}, hosts=model_hosts, name=PYDANTIC_AI)(PydanticAiAccess)
module.add(CHATGPT_LOGIN)
module.provides("ai-access", modes={"read"}, hosts=CHATGPT_HOSTS, name=CHATGPT)(ChatGptAccess)
module.service(ChatGptAccess)  # `hz ai access login` signs in through it
module.service(AiAccessWebSignIn, ChatGptAccess)
module.service(AiModelOptions, PluginModelOptions)  # the option of each plugin's `ai-models` adapter (ADR 0159)
module.provides("agent-runner", modes={"read"}, name=ENGINE)(EngineRunner)  # coding and chat on hz's engine (ADR 0159)


def _models_of(service: AccessService, name: str | None) -> list[str]:
    """The models option `name` offers, suggested ones first; none when it can't say."""
    status = service.status_of(name) if name else None
    return list(dict.fromkeys([*status.suggested, *status.models])) if isinstance(status, AccessStatus) else []


@module.options("ai.access.model")
def _pydantic_models(service: AccessService) -> list[str]:
    """The Pydantic AI models to offer: the key's last listing, else current defaults."""
    return _models_of(service, PYDANTIC_AI)


@module.options("ai.access.chatgpt_model")
def _chatgpt_models(service: AccessService) -> list[str]:
    """The models your ChatGPT plan offers."""
    return _models_of(service, CHATGPT)


@module.options("ai.access.plugin_model")
def _plugin_models(service: AccessService) -> list[str]:
    """The models of the plugin whose models are your AI access; none when it is no plugin's."""
    selected = service.bindings().ai_access
    status = service.status_of(selected) if selected else None
    if not isinstance(status, AccessStatus) or not status.core_engine:
        return []
    return list(dict.fromkeys([*status.suggested, *status.models]))


@module.options("system.runner.model")
def _runner_models(service: AccessService) -> list[str]:
    """The models of the AI access in use, for the agent runner's model."""
    return _models_of(service, service.bindings().ai_access)


STYLES = {"signed in": "green", "tested": "green", "not signed in": "yellow", "test failed": "red", "error": "red"}


def render(result: AccessList) -> RenderableType:
    """The options with the one in use marked, their status and hosts, what each use runs, and what to run next."""
    table = Table(box=None, pad_edge=False)
    for column in ("", "Access", "Title", "Status", "Your texts go to", "Hosts", "From"):
        table.add_column(column, overflow="fold")
    for option in result.options:
        table.add_row(
            "*" if option.in_use else "",
            Text(option.name, style="bold" if option.in_use else ""),
            Text(option.title),
            Text(option.status, style=STYLES.get(option.status, "")),
            Text(option.goes_to or "it doesn't say"),
            Text(", ".join(option.hosts) or "-"),
            Text(option.plugin or "built in"),
        )
    uses = Table(box=None, pad_edge=False, show_header=False)
    for use in result.uses:
        uses.add_row(Text(use.use, style="bold"), Text(use.runs))
    parts: list[RenderableType] = [table, Text("What runs each use today:"), uses]
    if result.note:
        parts.append(Text(result.note, style="yellow"))
    if result.next:
        parts.append(Text("Next:\n" + "\n".join(f"  {step}" for step in result.next)))
    return Group(*parts)


OUTCOME_STYLES = {"answered": "green", "unanswered": "red", "skipped": "yellow"}


def _tokens(sent: int | None, produced: int | None) -> str:
    """Tokens in and out, e.g. `12 in, 1 out`; empty when none were reported."""
    return f"{sent or 0} in, {produced or 0} out" if sent is not None or produced is not None else ""


def render_test_all(result: AccessTestReport) -> RenderableType:
    """Each model's outcome, time and tokens, then how many answered and what the run cost in tokens."""
    table = Table(box=None, pad_edge=False)
    for column in ("Model", "Outcome", "Time", "Tokens", "Detail"):
        table.add_column(column, overflow="fold")
    for row in result.models:
        table.add_row(
            Text(row.model),
            Text(row.outcome, style=OUTCOME_STYLES[row.outcome]),
            Text(f"{row.duration_seconds:.1f}s"),
            Text(_tokens(row.input_tokens, row.output_tokens) or "-"),
            Text(row.detail),
        )
    spent = f"tokens: {used}" if (used := _tokens(result.input_tokens, result.output_tokens)) else "no tokens reported"
    head = Text(f"{result.name}: {result.detail}; {spent}", style="green" if result.ok else "red")
    return Group(table, head)


def render_test(result: AccessTestReport) -> RenderableType:
    """Whether the option answered, what it said or why not, and what it cost."""
    if result.models:
        return render_test_all(result)
    cost = f", ${result.cost_usd:.4f}" if result.cost_usd is not None else ""
    model = f" ({result.model})" if result.model else ""
    head = Text(
        f"{result.name}: {'answered' if result.ok else 'failed'}{model} in {result.duration_seconds:.1f}s{cost}",
        style="green" if result.ok else "red",
    )
    parts: list[RenderableType] = [head]
    if result.detail:
        parts.append(Text(result.detail))
    if result.fix:
        parts.append(Text(f"Fix: {result.fix}"))
    return Group(*parts)


# Sign-in state and hosts are about this machine's person; a web page can reach a local REST server, so the CLI, MCP
# and the web head (behind its session token) get the listing, never the unauthenticated REST head (ADR 0039). Switching
# and testing are the person's own acts: an agent on MCP could otherwise move work off a company gateway or spend.
@module.operation(name="list", render=render, heads={"cli", "mcp", "web"})
def list_(service: AccessService) -> AccessList:
    """List the AI access options, the one in use, whether each is signed in, and what runs each use.

    Asks each option offline (e.g. `claude auth status`); calls no model and spends nothing.
    """
    return service.listing()


@module.operation(read_only=False, render=render, heads={"cli", "web"})
def use(
    service: AccessService,
    current: CurrentUser,
    name: Annotated[
        str,
        Field(
            pattern=ADAPTER_PATTERN,
            description="The AI access to use, one `hz ai access list` shows, e.g. `claude-code`.",
        ),
    ],
) -> AccessList:
    """Use an AI access option: sets capabilities.ai_access, and agent_runner if the option names one."""
    used = service.use(name)
    tell(current.directory.parent, "", "level")  # every window shows with which AI a Heinzel answers
    return used


@module.operation(
    name="test",
    read_only=False,
    render=render_test,
    heads={"cli", "web"},
    requires=["ai-access:read"],
    health_on_demand=True,
)
def live_check(
    service: AccessService,
    options: Adapters[AiAccess],
    progress: Progress,
    name: Annotated[
        str | None,
        Field(
            pattern=ADAPTER_PATTERN, description="The option to test, e.g. `gateway`; the one in use when not given."
        ),
    ] = None,
    all: Annotated[  # noqa: A002 - the flag people type is `--all`
        bool,
        Field(
            description="Ask every model of a plugin's models one tiny request each, at most 24, and mark the ones "
            "that don't answer unavailable in the model picker; a few tokens per model."
        ),
    ] = False,
) -> AccessTestReport:
    """Run one cheap live check of an AI access option and keep the result; this may cost a little.

    Claude Code answers one line within $0.05; the gateway runs its configured test command. With `--all`, each
    model of a plugin's models gets one tiny request, one after another, within 15 seconds each; in a terminal,
    Ctrl-C stops it.
    """
    if all:
        return service.test_all(name, options, progress)
    return service.test(name, options)


# Opens a browser and waits for its callback on 127.0.0.1: a person's own act, in a terminal (ADR 0057).
@module.operation(read_only=False, heads={"cli"})
def login(access: ChatGptAccess, progress: Progress) -> AccessStatus:
    """Sign in to ChatGPT in your browser, so the `chatgpt` option uses your plan instead of an API key.

    Raises:
        HeinzelError: If OpenAI's client is missing, or the sign-in fails, is declined or takes too long.
    """
    return access.login(progress)


class KeyState(BaseModel):
    """Whether a key is stored in the credentials store; never the key itself."""

    stored: bool = Field(description="Whether a key is kept for the Model API or a plugin's option.")


@module.operation(heads={"cli", "web"})
def key(credentials: Credentials) -> KeyState:
    """Whether a Model API key is stored in your keychain; never shows it."""
    return KeyState(stored=credentials.has(API_KEY))


# Web only by design: the key arrives in a strict JSON body of the paired web app (private), never a query, a URL, a
# command line or an MCP payload an agent sees; it goes only to the credentials store. The CLI's command for the same
# is `hz system credential set api-key` (hidden prompt or stdin) and `... remove api-key`. Everyday, like the other
# web-only operations: the Settings page sets the key for everyone, and no CLI command is hidden behind it.
@module.operation(private=True, read_only=False, heads={"web"}, audience="everyday")
def set_key(
    credentials: Credentials,
    value: Annotated[
        SecretStr, Field(min_length=1, max_length=4096, description="The API key, as the vendor shows it.")
    ],
) -> KeyState:
    """Keep the Model API key you typed in your keychain, replacing any before; it is never shown again.

    Raises:
        HeinzelError: If the key is empty or the keychain can't keep it; never with the key in the message.
    """
    try:
        credentials.set(API_KEY, value.get_secret_value().strip())
    except Exception as exc:
        log_event(logger, "ai.access.key.set", level=logging.WARNING, outcome="error", error_type=type(exc).__name__)
        raise
    log_event(logger, "ai.access.key.set", outcome="ok")
    return KeyState(stored=True)


# Web only by design, like `set_key`; the CLI removes it with `hz system credential remove api-key`.
@module.operation(private=True, read_only=False, heads={"web"}, audience="everyday")
def remove_key(credentials: Credentials) -> KeyState:
    """Remove the Model API key from your keychain.

    Raises:
        HeinzelError: If the keychain can't remove it.
    """
    try:
        removed = credentials.delete(API_KEY)
    except Exception as exc:
        log_event(logger, "ai.access.key.remove", level=logging.WARNING, outcome="error", error_type=type(exc).__name__)
        raise
    log_event(logger, "ai.access.key.remove", outcome="ok" if removed else "skipped")
    return KeyState(stored=False)


PluginOption = Annotated[str, Field(min_length=1, max_length=64, description="The plugin's option the key is for.")]


# Web only by design, like `set_key`: `hz system credential set <name> --service <plugin's module>` does it on the CLI.
@module.operation(private=True, read_only=False, heads={"web"}, audience="everyday")
def set_plugin_key(
    kernel: Kernel,
    option: PluginOption,
    value: Annotated[
        SecretStr, Field(min_length=1, max_length=4096, description="The API key, as the vendor shows it.")
    ],
) -> KeyState:
    """Give a plugin's option the key you typed; it is kept in your keychain and never shown again.

    Raises:
        HeinzelError: If nothing takes a key by that name, or it can't be kept; never with the key in the message.
    """
    keep_key(kernel.ai_models(option), value.get_secret_value().strip())
    return KeyState(stored=True)


@module.operation(private=True, read_only=False, heads={"web"}, audience="everyday")
def remove_plugin_key(kernel: Kernel, option: PluginOption) -> KeyState:
    """Remove the key a plugin's option keeps in your keychain.

    Raises:
        HeinzelError: If nothing takes a key by that name, or the keychain can't remove it.
    """
    keep_key(kernel.ai_models(option), None)
    return KeyState(stored=False)


class KeyPlace(BaseModel):
    """Which credential a plugin's option keeps its key in; never the key itself."""

    option: str = Field(description="The option that asked.")
    title: str = Field(description="The option's title, e.g. for the Mac app's list of Macs.")
    service: str = Field(description="Service the key is kept under, as `hz system credential list` shows it.")
    name: str = Field(description="Name of the credential.")
    keychain: bool = Field(description="Whether it is kept in this computer's own keychain, under its usual name.")


# The Mac app asks this at a press (ADR 0212): so neither a page nor another Mac can name a credential to it.
@module.operation(private=True, heads={"cli"})
def key_place(kernel: Kernel, credentials: Credentials, option: PluginOption) -> KeyPlace:
    """Where the key of a plugin's option is kept, for the Mac app that hands it to your other Macs.

    Raises:
        HeinzelError: If no option of that name takes a key, or its module declares not exactly one credential.
    """
    source = kernel.ai_models(option)
    if not callable(getattr(source.adapter, "keep_key", None)):
        msg = f"{source.name} takes no key"
        raise HeinzelError(msg)
    own = [declared for declared in credentials.declared if declared.module == source.module]
    if len(own) != 1:
        msg = f"{source.name} keeps its key together with others, so it can't be handed to another Mac"
        raise HeinzelError(msg)
    title = getattr(source.adapter, "title", None)
    return KeyPlace(
        option=source.name,
        title=clean_text(title)[:64] if isinstance(title, str) and title.strip() else source.name,
        service=own[0].service,
        name=own[0].name,
        # A second hz for trying out names its entries otherwise: the app would look at the usual hz's instead.
        keychain=getattr(credentials.backend, "os_keychain", False) is True and not own_keychain(),
    )


@module.health
def access(service: AccessService) -> list[Check]:
    """The AI access in use: installed and signed in, and the agent runner it names is the one bound."""
    return service.checks()


__all__ = [
    "AccessList",
    "AccessOption",
    "AccessService",
    "AccessSettings",
    "AccessTestReport",
    "AccessUse",
    "KeyState",
    "module",
]
