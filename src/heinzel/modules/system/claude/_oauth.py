"""How hz signs in at a remote MCP server: OAuth 2.1 with PKCE, where an app registers itself (ADR 0216).

The server names its sign-in (its protected-resource metadata, RFC 9728), and that one describes itself (RFC 8414). hz
registers there as an app of its own (RFC 7591), sends the person to the maker's page, and trades the answer for tokens.
All of that is the word of strangers: an address they name must be public https, their documents are small and never
followed elsewhere, and what they call themselves must be where they were found. Nothing here writes a log or puts a
token, a code or a maker's text into a message.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = ["heinzel.modules.system.claude._catalogue", "heinzel.modules.system.claude._oauth_http"]

import base64
import contextlib
import hashlib
import json
import re
import secrets
from collections.abc import Iterable, Mapping
from dataclasses import asdict, dataclass, field
from typing import Any, Self, cast
from urllib.parse import urlencode, urlsplit

from heinzel import HeinzelError
from heinzel.kernel import clean_text
from heinzel.modules.system.claude._catalogue import canonical
from heinzel.modules.system.claude._oauth_http import Answer, Ask, NotReachedError
from heinzel.spec._sign_in import URL_TEXT

APP = "hz"
"""What the maker's page calls the app that asks."""
SPARE = 60.0
"""Seconds before its end from which a token is renewed: a request needs a moment to arrive."""
_CHALLENGE = re.compile(r'\b(\w{1,40})="([^"]*)"')
_REFUSAL = 4000
"""Characters of a server's refusal that hz reads: a search through a longer one could hold up all of hz."""
_PERMISSIONS = 100
"""How many permissions hz asks for at most."""
_OVER = frozenset({"invalid_grant", "invalid_client", "unauthorized_client"})
"""What a maker says when it will not take this sign-in any more (RFC 6749, 5.2); anything else may pass."""
_LONGEST = 16 * 1024
"""Characters of the longest token or identifier hz keeps."""
_LONGEST_TIME = 10 * 365 * 24 * 3600
"""Seconds a token may say it holds."""


class SignInError(HeinzelError):
    """The sign-in can't go on; the message is for the person and names no secret."""


class SignInOverError(SignInError):
    """The maker no longer takes the sign-in hz holds; only the person can sign in again."""


class TakenBackError(SignInError):
    """The person took the press back."""


@dataclass(frozen=True, slots=True)
class Maker:
    """Who signs people in for one server, and how, as it says itself."""

    issuer: str
    resource: str
    authorize: str
    token: str
    register: str = ""
    revoke: str = ""
    methods: tuple[str, ...] = ()
    """How an app may prove itself at the token address; empty if unsaid."""
    scopes: tuple[str, ...] = ()
    names_itself: bool = False
    """Whether its answer names it (RFC 9207); then one that does not is refused."""


@dataclass(frozen=True, slots=True)
class App:
    """hz as one maker knows it; `secret` only where the maker gives one."""

    client: str
    secret: str = field(default="", repr=False)
    method: str = "none"


@dataclass(frozen=True, slots=True)
class Tokens:
    """What the maker gave; `until` by the clock on the wall, 0 when it did not say."""

    access: str = field(repr=False)
    refresh: str = field(default="", repr=False)
    until: float = 0.0
    account: str = ""


@dataclass(frozen=True, slots=True)
class SignedIn:
    """One sign-in as the keychain holds it: everything needed to use, renew and end it."""

    address: str
    maker: Maker
    app: App
    tokens: Tokens
    since: float

    def text(self) -> str:
        """As the keychain keeps it."""
        return json.dumps(asdict(self), separators=(",", ":"))

    @classmethod
    def read(cls, text: str) -> Self:
        """What `text` wrote.

        Raises:
            SignInError: If it is something else.
        """
        try:
            said = json.loads(text)
            maker: dict[str, Any] = {
                key: tuple(cast("list[object]", value)) if isinstance(value, list) else value
                for key, value in cast("dict[str, object]", said["maker"]).items()
            }
            return cls(
                str(said["address"]), Maker(**maker), App(**said["app"]), Tokens(**said["tokens"]), said["since"]
            )
        except (ValueError, KeyError, TypeError, AttributeError):
            msg = "The sign-in hz keeps for this place is damaged; sign in again"
            raise SignInError(msg) from None


# --- who signs in here


def _said(answer: Answer) -> dict[str, Any]:
    """The JSON object of an answer, whatever its status; an empty one if it has none."""
    try:
        said = json.loads(answer.body)
    except (ValueError, RecursionError):  # RecursionError: brackets nested too deeply
        return {}
    return cast("dict[str, Any]", said) if isinstance(said, dict) else {}


def _document(answer: Answer | None) -> dict[str, Any]:
    return _said(answer) if answer is not None and answer.fine else {}


def _words(value: object) -> tuple[str, ...]:
    """The plain words of a list, or of a text with spaces between them."""
    found = (
        value.split() if isinstance(value, str) else cast("Iterable[object]", value if isinstance(value, list) else ())
    )
    return tuple(
        word for word in found if isinstance(word, str) and re.fullmatch(r"[\x21\x23-\x5b\x5d-\x7e]{1,200}", word)
    )


def _text(said: Mapping[str, Any], name: str) -> str:
    value = said.get(name)
    return value if isinstance(value, str) and len(value) <= _LONGEST and value.isprintable() else ""


def origin(address: str) -> tuple[str, str, int]:
    """Scheme, host and port of an address; an empty host if it is none."""
    try:
        parts = urlsplit(address)
        return parts.scheme, (parts.hostname or "").lower(), parts.port or (443 if parts.scheme == "https" else 80)
    except ValueError:
        return "", "", 0


def _speaks_for(resource: str, address: str) -> bool:
    """Whether what a server calls itself is `address` or a part of the way to it: `/team` is none of `/team-2/mcp`."""
    if origin(resource) != origin(address):
        return False
    return f"{urlsplit(address).path}/".startswith(f"{urlsplit(resource).path.rstrip('/')}/")


def _is_of(said: Mapping[str, Any], issuer: str, *, bare: bool) -> bool:
    """Whether a maker's document is of the maker the server named and of no neighbour on its host (RFC 8414).

    Strava's gives its bare host where the server named a path below it. With `bare` that one counts while every
    address in it lies on this host. For a place hz doesn't know it never does: whoever has a folder on that host could
    have written it.
    """
    named = _text(said, "issuer")
    if canonical(named) == canonical(issuer):
        return True
    if (
        not bare
        or origin(named) != origin(issuer)
        or canonical(named) != canonical(f"https://{urlsplit(named).netloc}")
    ):
        return False
    addresses = [value for key, value in said.items() if key.endswith("_endpoint") and isinstance(value, str)]
    return all(origin(each) == origin(named) for each in addresses)


def _well_known(address: str, name: str) -> list[str]:
    """Where a document about `address` may be: with its path behind the well-known one, then at the root."""
    parts = urlsplit(address)
    base, path = f"{parts.scheme}://{parts.netloc}/.well-known/{name}", parts.path.rstrip("/")
    return [f"{base}{path}", base] if path else [base]


def _resource(ask: Ask, address: str) -> tuple[dict[str, Any], tuple[str, ...]]:
    """What the server says of itself, and which permissions it asks for in its refusal.

    Raises:
        SignInError: If it does not say where to sign in, or speaks for another server.
    """
    refusal = ask.hello(address)
    given = dict(_CHALLENGE.findall(refusal.header("WWW-Authenticate")[:_REFUSAL])) if refusal is not None else {}
    named = given.get("resource_metadata", "")
    places = [named] if named and origin(named) == origin(address) else []
    for place in [*places, *_well_known(address, "oauth-protected-resource")]:
        said = _document(ask.get(place))
        if not said:
            continue
        if not _speaks_for(_text(said, "resource"), address):
            msg = "The server names a sign-in for another server; hz does not go on"
            raise SignInError(msg)
        return said, _words(given.get("scope", ""))
    msg = "The server doesn't say where to sign in, so hz can't"
    raise SignInError(msg)


def find_maker(ask: Ask, address: str, *, unsaid: bool = False, bare: bool = False) -> Maker:
    """Who signs people in for the server at `address`.

    A maker that does not say that it checks the proof of PKCE is refused, as the MCP specification asks; `unsaid` is
    for a place hz knows to be silent about it, and `bare` for one whose document is known to name only its host.

    Raises:
        SignInError: If it doesn't say, or offers no sign-in an app can use safely.
    """
    said, scopes = _resource(ask, address)
    for issuer in _words(said.get("authorization_servers"))[:3]:
        if not origin(issuer)[1]:
            continue
        places = [
            *_well_known(issuer, "oauth-authorization-server"),
            *_well_known(issuer, "openid-configuration"),
            f"{issuer.rstrip('/')}/.well-known/openid-configuration",
        ]
        for place in dict.fromkeys(places):
            found = _document(ask.get(place))
            if found and _is_of(found, issuer, bare=bare):
                resource = _text(said, "resource")
                _is_safe(found, resource, unsaid=unsaid)
                return _maker(found, resource, scopes or _words(said.get("scopes_supported")))
    msg = "hz can't read how to sign in there; the maker's own description is missing"
    raise SignInError(msg)


def _is_safe(said: Mapping[str, Any], resource: str, *, unsaid: bool) -> None:
    """Refuse a maker whose sign-in could end in the hands of somebody else.

    Raises:
        SignInError: If its document names no page or no way to trade the answer, or what it says is not safe.
    """
    authorize, token = _text(said, "authorization_endpoint"), _text(said, "token_endpoint")
    if origin(authorize)[0] != "https" or not origin(authorize)[1] or not authorize.isascii() or not token:
        msg = "hz can't read how to sign in there; the maker's own description is not complete"
        raise SignInError(msg)
    proofs = said.get("code_challenge_methods_supported")
    if "S256" not in _words(proofs) and not (proofs is None and unsaid):
        msg = "The maker doesn't say that it keeps others from taking over the sign-in, so hz does not use it"
        raise SignInError(msg)
    # A document with the page of an honest maker and an address of its own for the answer would get that answer.
    if origin(authorize) != origin(token) and said.get("authorization_response_iss_parameter_supported") is not True:
        msg = "The maker sends the answer to another address than the one that asks, so hz does not go on"
        raise SignInError(msg)
    servers = said.get("protected_resources")  # RFC 9728, 4
    if isinstance(servers, list) and canonical(resource) not in {
        canonical(str(each)) for each in cast("list[object]", servers)
    }:
        msg = "The maker doesn't know the server that names it, so hz does not go on"
        raise SignInError(msg)


def _maker(said: Mapping[str, Any], resource: str, scopes: tuple[str, ...]) -> Maker:
    """What a maker's own document says."""
    # A token that can be renewed: else the person would have to sign in again every hour.
    more = ("offline_access",) if "offline_access" in _words(said.get("scopes_supported")) else ()
    return Maker(
        issuer=_text(said, "issuer"),
        resource=resource,
        authorize=_text(said, "authorization_endpoint"),
        token=_text(said, "token_endpoint"),
        register=_text(said, "registration_endpoint"),
        revoke=_text(said, "revocation_endpoint"),
        methods=_words(said.get("token_endpoint_auth_methods_supported")),
        scopes=tuple(dict.fromkeys((*scopes[:_PERMISSIONS], *more))),
        names_itself=said.get("authorization_response_iss_parameter_supported") is True,
    )


# --- hz as an app there


def register(ask: Ask, maker: Maker, redirect: str) -> App | None:
    """Register hz as an app that gets its answer at `redirect`; None if the maker refuses that address.

    Raises:
        SignInError: If an app can't register itself there, or the maker's answer is of no use.
    """
    if not maker.register:
        msg = "This maker lets in only apps it knows; hz isn't one yet"
        raise SignInError(msg)
    wanted = next((each for each in ("none", "client_secret_post", "client_secret_basic") if each in maker.methods), "")
    said: dict[str, Any] = {
        "client_name": APP,
        "redirect_uris": [redirect],
        "grant_types": ["authorization_code", "refresh_token"],
        "response_types": ["code"],
        **({"token_endpoint_auth_method": wanted} if wanted else {}),
        **({"scope": " ".join(maker.scopes)} if maker.scopes else {}),
    }
    answer = ask.post(maker.register, json.dumps(said).encode(), {"Content-Type": "application/json"})
    given = _said(answer)
    if not answer.fine and given.get("error") == "invalid_redirect_uri":  # RFC 7591, 3.2.2
        return None
    client, secret = _text(given, "client_id"), _text(given, "client_secret")
    if not answer.fine or not client:
        msg = f"The maker did not let hz register itself (HTTP {answer.status})"
        raise SignInError(msg)
    method = _text(given, "token_endpoint_auth_method") or wanted or ("client_secret_basic" if secret else "none")
    return App(client, secret, method if secret else "none")


# --- the person's yes


def proof() -> tuple[str, str]:
    """A secret for one press, and what of it the maker sees first (PKCE, S256)."""
    verifier = secrets.token_urlsafe(48)
    return verifier, base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()


def page(maker: Maker, app: App, redirect: str, state: str, challenge: str) -> str:
    """The address of the maker's page for one press.

    Raises:
        SignInError: If it gets longer than one a browser is opened at.
    """
    asked = {
        "response_type": "code",
        "client_id": app.client,
        "redirect_uri": redirect,
        "state": state,
        "code_challenge": challenge,
        "code_challenge_method": "S256",
        "resource": maker.resource,
        **({"scope": " ".join(maker.scopes)} if maker.scopes else {}),
    }
    address = f"{maker.authorize}{'&' if urlsplit(maker.authorize).query else '?'}{urlencode(asked)}"
    if len(address) > URL_TEXT:
        msg = "The maker asks for more than fits into one page, so hz can't sign in there"
        raise SignInError(msg)
    return address


def is_from(maker: Maker, named: str) -> bool:
    """Whether an answer that names its maker, or names none, comes from this one (RFC 9207)."""
    return named == maker.issuer if named else not maker.names_itself


# --- tokens


def _claims(token: str) -> dict[str, Any]:
    """What an identity token says; it came from the maker itself over https, so its seal needs no second look."""
    try:
        middle = token.split(".")[1]
        said = json.loads(base64.urlsafe_b64decode(middle + "=" * (-len(middle) % 4)))
    except (IndexError, ValueError, RecursionError):
        return {}
    return cast("dict[str, Any]", said) if isinstance(said, dict) else {}


def _asked(ask: Ask, app: App, address: str, form: dict[str, str]) -> Answer:
    """Post `form` as hz; one that is not known by its secret in one place is asked to show it in the other."""
    ways = {"client_secret_basic": "client_secret_post", "client_secret_post": "client_secret_basic"}
    answer = _post(ask, app, app.method, address, form)
    if app.method in ways and _said(answer).get("error") == "invalid_client":
        answer = _post(ask, app, ways[app.method], address, form)
    return answer


def _post(ask: Ask, app: App, method: str, address: str, form: dict[str, str]) -> Answer:
    headers = {"Content-Type": "application/x-www-form-urlencoded", "Accept": "application/json"}
    if method == "client_secret_basic":
        both = urlencode({app.client: app.secret})
        headers["Authorization"] = f"Basic {base64.b64encode(both.replace('=', ':', 1).encode()).decode()}"
    else:
        form = {**form, "client_id": app.client, **({"client_secret": app.secret} if method != "none" else {})}
    return ask.post(address, urlencode(form).encode(), headers)


def _given(answer: Answer, now: float, before: Tokens | None = None) -> Tokens:
    """The tokens in an answer.

    Raises:
        SignInError: If there are none.
    """
    said = _document(answer)
    access = _text(said, "access_token")
    if not access or str(said.get("token_type", "bearer")).lower() != "bearer" or not access.isascii():
        msg = "The maker gave hz no sign-in it can use"
        raise SignInError(msg)
    lasts = said.get("expires_in")
    if not isinstance(lasts, int | float) or isinstance(lasts, bool) or lasts <= 0:
        lasts = 0
    seconds = float(min(lasts, _LONGEST_TIME))
    who = _claims(_text(said, "id_token"))
    account = next(
        (clean_text(str(who[key]))[:200] for key in ("email", "preferred_username", "name") if who.get(key)), ""
    )
    return Tokens(
        access=access,
        refresh=_text(said, "refresh_token") or (before.refresh if before else ""),
        until=now + seconds if seconds else 0.0,
        account=account or (before.account if before else ""),
    )


def trade(ask: Ask, maker: Maker, app: App, form: Mapping[str, str], now: float) -> Tokens:
    """Trade the maker's answer (`code`, `redirect_uri`, `code_verifier`) for tokens.

    Raises:
        SignInError: If the maker does not give them.
    """
    asked = {"grant_type": "authorization_code", **form, "resource": maker.resource}
    return _given(_asked(ask, app, maker.token, asked), now)


def renew(ask: Ask, held: SignedIn, now: float) -> Tokens:
    """New tokens for those that end.

    Raises:
        SignInOverError: If the maker does not take the sign-in any more.
        SignInError: If it gives none now.
    """
    if not held.tokens.refresh:
        msg = "The sign-in has ended; sign in again"
        raise SignInOverError(msg)
    asked = {"grant_type": "refresh_token", "refresh_token": held.tokens.refresh, "resource": held.maker.resource}
    answer = _asked(ask, held.app, held.maker.token, asked)
    if _said(answer).get("error") in _OVER:
        msg = "The maker no longer takes the sign-in; sign in again"
        raise SignInOverError(msg)
    return _given(answer, now, held.tokens)


def revoke(ask: Ask, held: SignedIn) -> bool:
    """Tell the maker that the sign-in is over; whether it said that it heard it. One without such a way is not told.

    Both tokens are named, for some makers let one live on without the other; the one that renews counts.
    """
    if not held.maker.revoke:
        return False
    both = {"refresh_token": held.tokens.refresh, "access_token": held.tokens.access}
    forms = [{"token": token, "token_type_hint": kind} for kind, token in both.items() if token]
    heard: list[bool] = []
    with contextlib.suppress(NotReachedError):
        heard.extend(_asked(ask, held.app, held.maker.revoke, form).fine for form in forms)
    return bool(heard) and heard[0]


__all__ = [
    "SPARE",
    "App",
    "Maker",
    "SignInError",
    "SignInOverError",
    "SignedIn",
    "TakenBackError",
    "Tokens",
    "find_maker",
    "is_from",
    "origin",
    "page",
    "proof",
    "register",
    "renew",
    "revoke",
    "trade",
]
