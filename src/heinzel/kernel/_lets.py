"""Lets: the typed declarations a module advertises to the kernel.

Each head picks the kinds of lets it understands. The CLI head turns every `OperationLet` into a command; an MCP head
would turn the same operations into tools and a REST head into endpoints, without the modules changing.

This is the published path: the declarations live in `heinzel.spec._lets` (and the basic and health lets in
`heinzel.spec._basic_lets` and `heinzel.spec._health`). Every class keeps this module as its `__module__`, and the
checks read `schedule_problem`, `host_of`, `settings_parameters`, `NAME_PATTERN`, `CRON_ALIASES`, `AUDIENCES`,
`AGENT_WRITES`, `CAPABILITIES`, `MODES`, `NO_ADAPTER`, `clean_text` and `LOGIN_TEXT` here at call time, so setting one
here (a test's `monkeypatch`) still applies.
"""

import inspect
import ipaddress
import re
from collections.abc import Callable, Iterable
from collections.abc import Mapping as _Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum
from typing import Any, Literal, get_args
from typing import Self as _Self
from urllib.parse import urlsplit

from pydantic import BaseModel as _BaseModel
from pydantic import Field as _Field
from pydantic import field_validator as _field_validator
from pydantic import model_validator as _model_validator
from rich.console import RenderableType

from heinzel.kernel._config import ModuleSettings
from heinzel.kernel._text import clean_text as _clean_text
from heinzel.kernel.ai._agent_writes import AGENT_WRITES, AgentWrites, ByArguments
from heinzel.kernel.ai._capabilities import CAPABILITIES, MODES, NO_ADAPTER, Mode, Requirement
from heinzel.spec._basic_lets import (
    SETUP_PHASES as _SETUP_PHASES,
)
from heinzel.spec._basic_lets import (
    CredentialLet as _CredentialLet,
)
from heinzel.spec._basic_lets import (
    InfoLet as _InfoLet,
)
from heinzel.spec._basic_lets import (
    Let as _Let,
)
from heinzel.spec._basic_lets import (
    OptionsLet as _OptionsLet,
)
from heinzel.spec._basic_lets import (
    ServiceLet as _ServiceLet,
)
from heinzel.spec._basic_lets import (
    SetupLet as _SetupLet,
)
from heinzel.spec._basic_lets import (
    SetupPhase as _SetupPhase,
)
from heinzel.spec._health import LOGIN_TEXT as _HEALTH_LOGIN_TEXT
from heinzel.spec._health import Check as _HealthCheck
from heinzel.spec._health import CheckAction as _HealthCheckAction
from heinzel.spec._health import CheckActionKind as _HealthCheckActionKind
from heinzel.spec._health import HealthLet as _HealthHealthLet
from heinzel.spec._health import Login as _HealthLogin
from heinzel.spec._health import Status as _HealthStatus
from heinzel.spec._lets import (
    AUDIENCES,
    CRON_ALIASES,
    CRON_FIELD,
    HOST_NAME,
    NAME_PATTERN,
    Audience,
    CatchUp,
    JobLet,
    OperationLet,
    ProviderLet,
    RequirementLet,
    SettingsLet,
    host_of,
    schedule_problem,
    served_modes,
    settings_parameters,
)
from heinzel.spec._world import World as _World
from heinzel.spec._world import WorldLet as _WorldLet

# Keep the historical star-import namespace, including imported helper types.
Mapping = _Mapping
Self = _Self
BaseModel = _BaseModel
Field = _Field
field_validator = _field_validator
model_validator = _model_validator
clean_text = _clean_text
SETUP_PHASES = _SETUP_PHASES
CredentialLet = _CredentialLet
InfoLet = _InfoLet
OptionsLet = _OptionsLet
Let = _Let
ServiceLet = _ServiceLet
SetupLet = _SetupLet
SetupPhase = _SetupPhase
World = _World
WorldLet = _WorldLet

LOGIN_TEXT = _HEALTH_LOGIN_TEXT
Check = _HealthCheck
CheckAction = _HealthCheckAction
CheckActionKind = _HealthCheckActionKind
HealthLet = _HealthHealthLet
Login = _HealthLogin
Status = _HealthStatus
_CRON_FIELD = CRON_FIELD
_HOST_NAME = HOST_NAME

__all__ = [
    "AGENT_WRITES",
    "AUDIENCES",
    "CAPABILITIES",
    "CRON_ALIASES",
    "LOGIN_TEXT",
    "MODES",
    "NAME_PATTERN",
    "NO_ADAPTER",
    "SETUP_PHASES",
    "_CRON_FIELD",
    "_HOST_NAME",
    "AgentWrites",
    "Any",
    "Audience",
    "BaseModel",
    "ByArguments",
    "Callable",
    "CatchUp",
    "Check",
    "CheckAction",
    "CheckActionKind",
    "CredentialLet",
    "Field",
    "HealthLet",
    "InfoLet",
    "Iterable",
    "JobLet",
    "Let",
    "Literal",
    "Login",
    "Mapping",
    "Mode",
    "ModuleSettings",
    "OperationLet",
    "OptionsLet",
    "ProviderLet",
    "RenderableType",
    "Requirement",
    "RequirementLet",
    "Self",
    "ServiceLet",
    "SettingsLet",
    "SetupLet",
    "SetupPhase",
    "Status",
    "StrEnum",
    "World",
    "WorldLet",
    "clean_text",
    "dataclass",
    "datetime",
    "field_validator",
    "get_args",
    "host_of",
    "inspect",
    "ipaddress",
    "model_validator",
    "re",
    "schedule_problem",
    "served_modes",
    "settings_parameters",
    "timedelta",
    "urlsplit",
]
