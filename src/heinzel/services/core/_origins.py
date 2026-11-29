"""Shared HTTPS origin grammar and bounded policy validation, without kernel configuration."""

import re
from typing import Annotated

from pydantic import AfterValidator, AnyHttpUrl, BeforeValidator, Field, TypeAdapter

ORIGIN_MAX_LENGTH = 512
MAX_PORT = 65535
MAX_HOST_LENGTH = 253
MAX_ORIGINS = 16
"""The most origins one policy holds; `OwnedWebFacts` reads no more either."""
_HOST_LABEL = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?")


def split_origins(value: object) -> object:
    if isinstance(value, str):
        if any(char < " " or char == "\x7f" for char in value):
            msg = "HTTPS origins cannot contain control characters"
            raise ValueError(msg)
        return frozenset(origin.strip() for origin in value.split(",") if origin.strip())
    return value


def https_origins(values: frozenset[str]) -> frozenset[str]:
    canonical: set[str] = set()
    for value in values:
        if len(value) > ORIGIN_MAX_LENGTH or any(
            char.isspace() or char in "\\%*" or char < " " or char == "\x7f" for char in value
        ):
            msg = "Use exact HTTPS origins without whitespace, controls, escapes or wildcards"
            raise ValueError(msg)
        url = AnyHttpUrl(value)
        if (
            url.scheme != "https"
            or not _origin_host(url.host)
            or url.username is not None
            or url.password is not None
            or url.path not in (None, "/")
            or url.query is not None
            or url.fragment is not None
            or url.port is None
            or not 1 <= url.port <= MAX_PORT
        ):
            msg = "Use an HTTPS origin with only a host and optional port, for example https://workstation.example"
            raise ValueError(msg)
        canonical.add(str(url).removesuffix("/"))
    return frozenset(canonical)


def _origin_host(host: str | None) -> bool:
    """A parsed IPv6 literal or DNS host with nonempty valid labels."""
    if host is None:
        return False
    if host.startswith("["):
        return True  # AnyHttpUrl has already validated the IPv6 literal.
    name = host.removesuffix(".")
    return len(name) <= MAX_HOST_LENGTH and all(_HOST_LABEL.fullmatch(label) for label in name.split("."))


_ORIGINS = TypeAdapter(
    Annotated[
        frozenset[str], Field(max_length=MAX_ORIGINS), BeforeValidator(split_origins), AfterValidator(https_origins)
    ]
)


def validate_origins(value: object) -> frozenset[str]:
    """Validate the complete replacement before any runtime state changes."""
    return _ORIGINS.validate_python(value)
