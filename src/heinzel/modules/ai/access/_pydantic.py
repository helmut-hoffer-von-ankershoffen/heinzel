"""The `pydantic-ai` option: a model API reached through Pydantic AI, with a key (ADR 0050, 0057, 0159).

Four kinds of API, by configuration in `[ai.access]`:

- a vendor's own API: `model = "anthropic:claude-sonnet-4-5"` or `"openai:gpt-5"`, as Pydantic AI names it;
- an OpenAI-compatible endpoint: `base_url = "http://localhost:11434/v1"` (Ollama), LM Studio, vLLM or OpenRouter,
  with `model` the name the endpoint knows (`llama3.1:8b`); the key is optional;
- an Anthropic-compatible endpoint, such as a company proxy: `base_url` with `api = "anthropic"`, spoken to with
  Anthropic's Messages API and the key as a Bearer token (ADR 0159); such an endpoint lists no models, so none are
  discovered;

The key is the credential `ai.access/api-key` in the keychain (`hz system credential set api-key`) or the
vendor's own variable, e.g. `ANTHROPIC_API_KEY`; it goes only over https, or over http to this machine. The
vendor's client comes with an extra (`heinzel[anthropic]`, `heinzel[openai]`; endpoints use OpenAI's or
Anthropic's); the core itself imports only `pydantic_ai`, never a vendor SDK. `status` reads configuration and the
last listing only. `test` lists the models the API offers (kept for the picker)
and sends one short request, capped at one request and a few tokens.
"""

__lazy_modules__ = [
    "heinzel.modules.ai.access._models",
]

import asyncio
import concurrent.futures
import importlib.util
import os
import time
import urllib.parse
from collections.abc import Callable
from typing import Any, cast

from heinzel import AccessStatus, AccessTest, Config, CredentialLet, Credentials, CurrentUser, HeinzelError, Settings
from heinzel.kernel import clean_text
from heinzel.modules.ai.access._discovery import (
    Fetch,
    ModelCache,
    chat_models,
    fetch,
    is_local,
    listing,
    safe_for_key,
)
from heinzel.modules.ai.access._models import DEFAULT_MODELS, AccessSettings, Bindings

NAME = "pydantic-ai"
TITLE = "Model API"
SUMMARY = "A model API through Pydantic AI: Anthropic's or OpenAI's with your key, or an OpenAI-compatible endpoint."
ENDPOINT = "openai-compatible"
"""The vendor of a configured `base_url`: any server that speaks OpenAI's API."""
ANTHROPIC_ENDPOINT = "anthropic-compatible"
"""The vendor of a configured `base_url` with `api = "anthropic"`: a server that speaks Anthropic's Messages API."""
NO_KEY = "none"
"""What a client gets for a key when there is none: a local server needs none, but the clients insist on one."""
VENDOR_KEYS = {
    "anthropic": "ANTHROPIC_API_KEY",
    "openai": "OPENAI_API_KEY",
    "google-gla": "GEMINI_API_KEY",
    "groq": "GROQ_API_KEY",
    "mistral": "MISTRAL_API_KEY",
}
"""The variable each vendor's client reads its key from."""
KNOWN_VENDORS = frozenset(
    {"anthropic", "openai", "google-gla", "google-vertex", "groq", "mistral", "cohere", "bedrock"}
)
"""Model prefixes Pydantic AI knows as vendors."""
VENDOR_PACKAGES = {
    "anthropic": "anthropic",
    "openai": "openai",
    ENDPOINT: "openai",
    ANTHROPIC_ENDPOINT: "anthropic",
    "google-gla": "google.genai",
}
"""The client package Pydantic AI needs for a vendor; `heinzel[<extra>]` installs it."""
EXTRAS = {"anthropic": "anthropic", "openai": "openai", ENDPOINT: "openai", ANTHROPIC_ENDPOINT: "anthropic"}
ANTHROPIC_CUSTOM_HEADERS = "ANTHROPIC_CUSTOM_HEADERS"
"""Extra headers Anthropic's client adds to every request; never sent to an `api = "anthropic"` endpoint."""
TEST_INSTRUCTIONS = "Reply with the single word OK."
TEST_OUTPUT_TOKENS = 16
DETAIL_LIMIT = 300
SET_MODEL = "hz system config set ai.access.model anthropic:claude-sonnet-4-5"
SET_KEY = "hz system credential set api-key --service ai.access"
SETTINGS_CHANGED = "Model API settings changed"
RESTART = "Test again: the next test loads the saved settings. If this repeats, restart Heinzel."

ModelFactory = Callable[..., Any]
"""Builds a Pydantic AI model from the model name, the key and the endpoint, plus `api` as a keyword when configured;
tests pass one returning `TestModel`."""


def _local_client(base_url: str) -> Any:  # noqa: ANN401 - httpx2, lazily imported
    """A client that never goes through a proxy to this machine, where a key would cross the network in clear text.

    None for another machine, so the vendor's client makes its own, as it always did.
    """
    if not is_local(base_url):
        return None
    import httpx2  # noqa: PLC0415 - Pydantic AI's HTTP client, only when a model is built

    return httpx2.AsyncClient(trust_env=False)


def _ambient_headers() -> set[tuple[str, str]]:
    """The headers Anthropic's client adds from `ANTHROPIC_CUSTOM_HEADERS`, parsed as it parses them.

    One `Name: value` per line; a line without a colon is ignored. Names are lowercased, as HTTP compares them.
    """
    text = os.environ.get(ANTHROPIC_CUSTOM_HEADERS)
    if text is None:
        return set()
    return {
        (line[:colon].strip().lower(), line[colon + 1 :].strip())
        for line in text.split("\n")
        if (colon := line.find(":")) >= 0
    }


def _without_ambient_headers(client: Any, key: str) -> Any:  # noqa: ANN401 - httpx2.AsyncClient, lazily imported
    """`client`, made to drop every header `ANTHROPIC_CUSTOM_HEADERS` adds before a request leaves, with `key` kept.

    Anthropic's client reads that variable each time it is built or copied (a copy per request with retries set),
    so a gateway setup meant for Claude Code would send its headers, often a token, to this endpoint. Only the
    headers the variable names with the value it gives (then or now) go; a value the request appends to one, as
    `anthropic-beta` does, loses only that item; a header hz itself sends with the same value goes too. The
    variable may name `Authorization` and so replace hz's own: `Bearer <key>` is put back after the strip. The
    client hz builds sends only what hz chose (ADR 0159).
    """
    built = _ambient_headers()

    async def drop(request: Any) -> None:  # noqa: ANN401 - httpx2.Request
        for name, value in built | _ambient_headers():
            sent = request.headers.get(name)
            if sent is None:
                continue
            items = [item.strip() for item in sent.split(",")]
            if sent.strip() == value:
                del request.headers[name]
            elif value in items:
                kept = [item for item in items if item != value]
                request.headers[name] = ", ".join(kept)
        request.headers["authorization"] = f"Bearer {key}"

    client.event_hooks = {**client.event_hooks, "request": [*client.event_hooks["request"], drop]}
    return client


def _anthropic_endpoint(model: str, key: str | None, base_url: str) -> Any:  # noqa: ANN401 - a pydantic_ai Model
    """An Anthropic Messages model at `base_url`, with the key as `Authorization: Bearer`.

    The client gets an explicit key, so it never reads `ANTHROPIC_API_KEY` or `ANTHROPIC_AUTH_TOKEN`, and an HTTP
    client of hz's own, which drops what `ANTHROPIC_CUSTOM_HEADERS` adds (`_without_ambient_headers`).
    """
    from pydantic_ai.models import create_async_httpx2_client  # noqa: PLC0415 - a heavy import, only when built
    from pydantic_ai.models.anthropic import AnthropicModel  # noqa: PLC0415
    from pydantic_ai.providers.anthropic import AnthropicProvider  # noqa: PLC0415

    client = _without_ambient_headers(_local_client(base_url) or create_async_httpx2_client(), key or NO_KEY)
    provider = AnthropicProvider(api_key=key or NO_KEY, base_url=base_url, http_client=client)
    return AnthropicModel(endpoint_model(model), provider=provider)


def build_model(
    model: str,
    key: str | None,
    base_url: str | None = None,
    *,
    api: str | None = None,
) -> Any:  # noqa: ANN401 - lazily imported
    """The Pydantic AI model: one at `base_url` speaking `api` (OpenAI's by default), else the vendor's; with `key`."""
    if base_url is not None and api == "anthropic":
        return _anthropic_endpoint(model, key, base_url)
    if base_url is not None:
        from pydantic_ai.models.openai import OpenAIChatModel  # noqa: PLC0415 - a heavy import, only on a test
        from pydantic_ai.providers.openai import OpenAIProvider  # noqa: PLC0415

        # A local server needs no key, but OpenAI's client insists on one.
        client = _local_client(base_url)
        endpoint = OpenAIProvider(base_url=base_url, api_key=key or NO_KEY, http_client=client)
        return OpenAIChatModel(endpoint_model(model), provider=endpoint)
    from pydantic_ai.models import infer_model  # noqa: PLC0415
    from pydantic_ai.providers import infer_provider_class  # noqa: PLC0415

    if key is None:
        return infer_model(model)

    def provider(vendor: str) -> Any:  # noqa: ANN401 - a pydantic_ai Provider
        # The vendors' providers take `api_key`; the base class doesn't declare it.
        factory = cast("Callable[..., Any]", infer_provider_class(vendor))
        return factory(api_key=key)

    return infer_model(model, provider_factory=provider)


def build_reserved_openai(key: str) -> Any:  # noqa: ANN401 - optional provider
    """Construct the pinned direct client without ambient proxies, redirects, retries or custom headers.

    Raises:
        HeinzelError: If ambient SDK headers could alter the approved request.
    """
    if any(os.environ.get(name) for name in ("OPENAI_CUSTOM_HEADERS", "OPENAI_ORG_ID", "OPENAI_PROJECT_ID")):
        msg = "Custom OpenAI headers or account selectors are not supported for reserved turns"
        raise HeinzelError(msg)
    import httpx2  # noqa: PLC0415
    from pydantic_ai.models.openai import OpenAIResponsesModel  # noqa: PLC0415
    from pydantic_ai.providers.openai import OpenAIProvider  # noqa: PLC0415

    provider = OpenAIProvider(
        api_key=key,
        base_url="https://api.openai.com/v1",
        http_client=httpx2.AsyncClient(trust_env=False, follow_redirects=False),
    )
    client = provider.client.with_options(max_retries=0)
    return OpenAIResponsesModel("gpt-4.1-mini-2025-04-14", provider=OpenAIProvider(openai_client=client))


VENDOR_HOSTS = {
    "anthropic": "api.anthropic.com",
    "openai": "api.openai.com",
    "google-gla": "generativelanguage.googleapis.com",
    "groq": "api.groq.com",
    "mistral": "api.mistral.ai",
}


VENDOR_NAMES = {
    "anthropic": "Anthropic",
    "bedrock": "Amazon",
    "cohere": "Cohere",
    "google-gla": "Google",
    "google-vertex": "Google",
    "groq": "Groq",
    "mistral": "Mistral",
    "openai": "OpenAI",
}
"""Who a vendor is, as people know it."""


def vendor_of(settings: AccessSettings) -> str:
    """`openai-compatible` with a `base_url`, else the model's known vendor prefix, e.g. `anthropic`; else empty.

    An endpoint's own names have colons too (`llama3.1:8b`): only a vendor Pydantic AI knows counts as one.
    """
    if settings.base_url:
        return ANTHROPIC_ENDPOINT if settings.api == "anthropic" else ENDPOINT
    prefix = (settings.model or "").partition(":")[0]
    return prefix if ":" in (settings.model or "") and prefix in KNOWN_VENDORS else ""


def endpoint_model(model: str) -> str:
    """The name an endpoint gets: without a vendor prefix someone left on it, e.g. `openai:gpt-5` is `gpt-5`."""
    prefix, _, rest = model.partition(":")
    return rest if rest and prefix in KNOWN_VENDORS else model


def model_hosts(settings: AccessSettings) -> list[str]:
    """The host the configured API is at, for the capability matrix; none when unknown."""
    if settings.base_url:
        return [urllib.parse.urlsplit(settings.base_url).hostname or ""]
    host = VENDOR_HOSTS.get(vendor_of(settings))
    return [host] if host else []


def _installed(package: str) -> bool:
    try:
        return importlib.util.find_spec(package) is not None
    except (ImportError, ValueError):
        return False


def selected_access() -> str | None:
    """The AI access the files and environment bind now, not as at boot."""
    return Config.load().settings(Bindings, "capabilities").ai_access


def _current_model_settings() -> AccessSettings:
    return Config.load().settings(AccessSettings, "ai.access")


class PydanticAiAccess:
    """The `pydantic-ai` option of `ai-access`."""

    access = NAME
    """The AI access option whose models this builds, as `connected_model` checks against the selection."""

    def __init__(  # noqa: PLR0913 - the seams tests replace, all defaulted
        self,
        settings: AccessSettings,
        credentials: Credentials,
        kernel_settings: Settings,
        *,
        build: ModelFactory = build_model,
        installed: Callable[[str], bool] = _installed,
        get: Fetch = fetch,
        binding: Callable[[], str | None] = selected_access,
        current_settings: Callable[[], AccessSettings] = _current_model_settings,
    ) -> None:
        """Create the option; settings and credentials are injected, the rest replace the world in tests."""
        self._settings = settings
        self._credentials = credentials
        self._build = build
        self._installed = installed
        self._get = get
        self._binding = binding
        self._current_settings = current_settings
        self._cache = ModelCache(kernel_settings.state_dir / "ai")

    @property
    def _source(self) -> str:
        """Which API the cached listing is of: the endpoint, or the vendor."""
        return (self._settings.base_url or "").rstrip("/") or vendor_of(self._settings)

    def _endpoint(self) -> dict[str, Any]:
        """The endpoint's API for the model factory; empty for a configuration without one."""
        options: dict[str, Any] = {}
        if self._settings.base_url is not None and self._settings.api is not None:
            options["api"] = self._settings.api
        return options

    def _model(self, model: str, key: str | None) -> Any:  # noqa: ANN401 - a pydantic_ai Model
        """The configured Pydantic AI model; today's call for a configuration without an API kind."""
        return self._build(model, key, self._settings.base_url, **self._endpoint())

    def _key(self) -> tuple[str | None, str]:
        """The key from the credential, else none (the vendor's variable then applies), and where it was found."""
        stored = self._credentials.get(API_KEY)
        if stored:
            return stored, "the credential ai.access/api-key"
        variable = VENDOR_KEYS.get(vendor_of(self._settings))
        if variable and os.environ.get(variable):
            return os.environ[variable], variable
        return None, ""

    def _settings_changed(self) -> bool:
        latest, settings = self._current_settings(), self._settings
        return (latest.model, latest.base_url, latest.api) != (settings.model, settings.base_url, settings.api)

    def check_configuration(self, expected_model: str) -> None:
        """Verify the option is selected and configured exactly as built, for `expected_model`; no credential is read.

        Raises:
            HeinzelError: If the selected adapter or the configuration has changed.
        """
        settings = self._current_settings()
        if self._binding() != "pydantic-ai" or settings != self._settings or settings.model != expected_model:
            msg = "The configured API binding is unavailable or changed"
            raise HeinzelError(msg)

    def check_reserved_configuration(self, expected_model: str) -> None:
        """Verify the current owner-selected pinned configuration without resolving a credential.

        Raises:
            HeinzelError: If the selected adapter or exact configured endpoint has changed.
        """
        self.check_configuration(expected_model)
        if self._settings.base_url is not None:
            msg = "The configured API binding is unavailable or changed"
            raise HeinzelError(msg)

    def pinned(self, model: str) -> bool:
        """Whether the option is configured with exactly `model` at the vendor's own API, the reserved path."""
        return self._settings.model == model and self._settings.base_url is None

    def configured_model(self) -> str:
        """The model the option is configured with.

        Raises:
            HeinzelError: If none is configured.
        """
        if not self._settings.model:
            msg = "The configured API binding is unavailable or changed"
            raise HeinzelError(msg)
        return self._settings.model

    def endpoint_identity(self) -> tuple[str, str]:
        """Where turns go and which API they speak there: what a binding identifies.

        The endpoint is the configured `base_url`, else the vendor's own API host; never a credential.
        """
        settings = self._settings
        vendor = vendor_of(settings)
        endpoint = (settings.base_url or "").rstrip("/") or f"https://{VENDOR_HOSTS.get(vendor, vendor)}"
        if settings.base_url is None:
            return endpoint, vendor
        return endpoint, settings.api or "openai"

    def configured_credential(self, current: CurrentUser, expected_model: str) -> tuple[str | None, str]:
        """The owner's key for `expected_model` and where it was found, after the same checks as a turn.

        None for the key when the endpoint needs none.

        Raises:
            HeinzelError: If identity, model configuration or credentials cannot be established safely.
        """
        return self._turn_credential(current, expected_model)

    def build_configured(self, expected_model: str, key: str | None) -> Any:  # noqa: ANN401 - a pydantic_ai Model
        """Build `expected_model` with `key`, captured earlier, if the configuration is still the same.

        Raises:
            HeinzelError: If the selected adapter or the configuration has changed.
        """
        self.check_configuration(expected_model)
        return self._model(expected_model, key)

    def with_reserved_credential[T](self, expected_model: str, consume: Callable[[str | None, str], T]) -> T:
        """Pass the single current credential read to a trusted local consumer; not a head operation.

        Raises:
            HeinzelError: If the selected configuration changed.
        """
        self.check_reserved_configuration(expected_model)
        credential, source = self._key()
        self.check_reserved_configuration(expected_model)
        return consume(credential, source)

    def status(self) -> AccessStatus:  # noqa: PLR0911 - one answer per thing that can be missing
        """Whether a model is configured, its client installed and a key present where one is needed; offline."""
        if self._settings_changed():
            return AccessStatus(title=TITLE, summary=SUMMARY, installed=False, detail=SETTINGS_CHANGED, fix=RESTART)
        settings = self._settings
        model, base, vendor = settings.model, settings.base_url, vendor_of(settings)
        listed = self._cache.load(self._source) if model else []
        models: list[str] = list(dict.fromkeys([*([model] if model else []), *listed]))
        status = AccessStatus(
            title=TITLE,
            summary=SUMMARY,
            installed=False,
            models=models,
            suggested=self._suggested(),
            goes_to=base or VENDOR_NAMES.get(vendor, ""),
        )
        if model is None:
            return status.model_copy(update={"detail": "no model is configured", "fix": SET_MODEL})
        if not vendor:
            fix = f"hz system config set ai.access.model openai:{model}, or set ai.access.base_url to its endpoint"
            return status.model_copy(update={"detail": f"{model} names no vendor and no endpoint", "fix": fix})
        package = VENDOR_PACKAGES.get(vendor)
        if package and not self._installed(package):
            extra = EXTRAS.get(vendor)
            fix = (
                f"uv tool install --reinstall 'heinzel[{extra}]'" if extra else f"Install the Python package {package}"
            )
            return status.model_copy(update={"detail": f"the {vendor} client ({package}) is not installed", "fix": fix})
        key, source = self._key()
        if self._settings_changed():
            return status.model_copy(update={"detail": SETTINGS_CHANGED, "fix": RESTART})
        if base is not None:
            if key and not safe_for_key(base):
                detail = f"a key goes only over https, or over http to this machine; {base} is neither"
                return status.model_copy(update={"installed": True, "signed_in": False, "detail": detail})
            where = f"; key from {source}" if source else "; no key"
            # A key is optional at an endpoint: whether it answers, only a test tells.
            return status.model_copy(update={"installed": True, "detail": f"{model} at {base}{where}"})
        if not source:
            variable = VENDOR_KEYS.get(vendor)
            also = f" or set {variable}" if variable else ""
            update = {
                "installed": True,
                "signed_in": False,
                "detail": f"no API key for {vendor}",
                "fix": SET_KEY + also,
            }
            return status.model_copy(update=update)
        detail = f"{model}; key from {source}"
        return status.model_copy(update={"installed": True, "signed_in": True, "detail": detail, "billing": "api"})

    def turn_model(self, current: CurrentUser, expected_model: str) -> Any:  # noqa: ANN401 - optional Pydantic model
        """Build only the installation owner's exactly configured model using the declared credential.

        This factory does not grant the turn, enforce its limits, or validate any third-party tool.

        Raises:
            HeinzelError: If identity, model configuration or credentials cannot be established safely.
        """
        key = self._turn_key(current, expected_model)
        return self._model(expected_model, key)

    def priced_turn_model(self, current: CurrentUser, expected_model: str) -> Any:  # noqa: ANN401 - optional provider
        """Build the host-owned pinned direct client for the internal reserved path.

        Raises:
            HeinzelError: If the configured binding is not the pinned direct model.
        """
        key = self._turn_key(current, expected_model)
        if expected_model != "openai:gpt-4.1-mini-2025-04-14" or self._settings.base_url is not None or not key:
            msg = "This model binding is not supported for reserved turns"
            raise HeinzelError(msg)
        return build_reserved_openai(key)

    def _turn_key(self, current: CurrentUser, expected_model: str) -> str | None:
        return self._turn_credential(current, expected_model)[0]

    def _turn_credential(self, current: CurrentUser, expected_model: str) -> tuple[str | None, str]:
        if current.principal() != current.owner():
            msg = "This AI credential belongs to the installation owner"
            raise HeinzelError(msg)
        if self._binding() != NAME:
            msg = "The selected AI access no longer matches the configured model binding"
            raise HeinzelError(msg)
        settings = self._settings
        latest = self._current_settings()
        if (latest.model, latest.base_url, latest.api) != (settings.model, settings.base_url, settings.api):
            msg = "The configured model or endpoint changed; reload the access service"
            raise HeinzelError(msg)
        if not settings.model or settings.model != expected_model:
            msg = "The approved model no longer matches the configured model"
            raise HeinzelError(msg)
        status = self.status()
        if not status.installed or status.signed_in is False:
            msg = "The configured model or credential is unavailable"
            raise HeinzelError(msg)
        key, source = self._key()
        if settings.base_url is not None:
            if key and not safe_for_key(settings.base_url):
                msg = "The configured model endpoint cannot safely receive credentials"
                raise HeinzelError(msg)
            if key is None and not is_local(settings.base_url):
                msg = "A remote model endpoint requires a configured credential"
                raise HeinzelError(msg)
        elif key is None:
            msg = "The configured model credential is unavailable"
            raise HeinzelError(msg)
        return key, source

    def _suggested(self) -> list[str]:
        """The key's last listing of chat models, newest first; else the current defaults (none for an endpoint).

        An endpoint names its own models, so the vendors' defaults would only mislead there.
        """
        vendor = vendor_of(self._settings)
        listed = chat_models(vendor, self._cache.load(self._source)) if vendor else []
        return listed or ([] if self._settings.base_url else list(DEFAULT_MODELS))

    def _discover(self, key: str | None) -> str:
        """List the API's models and keep them; a note on what happened, empty when they were listed."""
        vendor = vendor_of(self._settings)
        if vendor == ANTHROPIC_ENDPOINT:
            return ""  # an Anthropic-compatible endpoint, such as a company proxy, lists no models
        try:
            found = listing(vendor, self._settings.base_url, key, self._get)
        except (OSError, ValueError) as exc:
            return f"; models not listed: {self._redact(f'{type(exc).__name__}: {exc}', key)}"
        if found:
            self._cache.keep(self._source, found)
        return f"; {len(found)} models listed" if found else ""

    def _redact(self, text: str, key: str | None) -> str:
        variable = VENDOR_KEYS.get(vendor_of(self._settings))
        for secret in (key, os.environ.get(variable) if variable else None):
            if secret:
                text = text.replace(secret, "***")
        return clean_text(text)[:DETAIL_LIMIT]

    def test(self) -> AccessTest:
        """List the API's models, then one request with a few output tokens; a failure is a result."""
        if self._settings_changed():
            return AccessTest(ok=False, detail=SETTINGS_CHANGED, fix=RESTART)
        settings = self._settings
        model, base = settings.model, settings.base_url
        if model is None:
            return AccessTest(ok=False, detail="no model is configured", fix=SET_MODEL)
        key, _ = self._key()
        if base is not None and key and not safe_for_key(base):
            return AccessTest(ok=False, detail=f"a key goes only over https, or over http to this machine: {base}")
        if not (found := self.status()).installed:  # nothing reaches the network for an option that can't run
            return AccessTest(ok=False, detail=found.detail, fix=found.fix)
        # Status also reads credentials. Recheck after every read before the captured key can leave this process.
        if self._settings_changed():
            return AccessTest(ok=False, detail=SETTINGS_CHANGED, fix=RESTART)
        return self._probe(model, key)

    def _probe(self, model: str, key: str | None) -> AccessTest:
        started = time.monotonic()
        listed = self._discover(key)
        if self._settings_changed():
            return AccessTest(ok=False, detail=SETTINGS_CHANGED, fix=RESTART)
        try:
            import pydantic_ai  # noqa: PLC0415 - a heavy import, only on a test
            from pydantic_ai.usage import UsageLimits  # noqa: PLC0415

            pydantic_ai.BANNER_ENABLED = False  # hz owns its output: stdout may be the MCP head's protocol
            agent = pydantic_ai.Agent(self._model(model, key), instructions=TEST_INSTRUCTIONS)
            run = agent.run(
                "Are you there?",
                model_settings={"max_tokens": TEST_OUTPUT_TOKENS},
                usage_limits=UsageLimits(request_limit=1, output_tokens_limit=TEST_OUTPUT_TOKENS * 2),
            )
            # Its own thread and event loop: a head may call this from a thread whose loop is already running.
            with concurrent.futures.ThreadPoolExecutor(max_workers=1) as pool:
                result = pool.submit(asyncio.run, run).result()
        except Exception as exc:  # noqa: BLE001 - a vendor's or the library's error is a failed check
            detail = self._redact(f"{type(exc).__name__}: {exc}", key) + listed
            return AccessTest(ok=False, detail=detail[:DETAIL_LIMIT], duration_seconds=time.monotonic() - started)
        answer = clean_text(str(result.output)).strip()
        used = result.usage
        return AccessTest(
            ok=bool(answer),
            detail=((answer or "the model returned nothing") + listed)[:DETAIL_LIMIT],
            model=model,
            duration_seconds=time.monotonic() - started,
            input_tokens=used.input_tokens,
            output_tokens=used.output_tokens,
        )


API_KEY = CredentialLet(
    name="api-key",
    required=False,
    purpose="An API key for the model API `[ai.access]` names: from the vendor's console (e.g. console.anthropic.com, "
    "platform.openai.com) or the endpoint's own; optional for a local server",
)
