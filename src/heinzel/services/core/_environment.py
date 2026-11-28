"""The environment for programs Heinzel starts: never a module's credentials (ADR 0030)."""

import os
from collections.abc import Mapping

ENVIRONMENT_PREFIX = "HZ_CREDENTIAL_"


def subprocess_environment(environment: Mapping[str, str] | None = None) -> dict[str, str]:
    """The environment for a program Heinzelmännchen starts: the current one without `HZ_CREDENTIAL_*` variables.

    uv, git, copier and the like never need a module's credentials, so they don't inherit them.
    """
    source = os.environ if environment is None else environment
    return {key: value for key, value in source.items() if not key.startswith(ENVIRONMENT_PREFIX)}
