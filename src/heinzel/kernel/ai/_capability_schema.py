"""Public, read-only schemas for the kernel's declared capability protocol methods (published path).

`capability_read_schema` lives in `heinzel.spec._capability_reads` and reads `CAPABILITIES` and `_MAX_SCHEMA_BYTES`
here at call time, so setting one here (a test's `monkeypatch`) still applies.
"""

import hashlib
import inspect
import json
from typing import Any, get_type_hints

from pydantic import ConfigDict, TypeAdapter, create_model

from heinzel.kernel._errors import HeinzelError
from heinzel.kernel.ai._capabilities import CAPABILITIES
from heinzel.spec._capability_reads import MAX_SCHEMA_BYTES, capability_read_schema

_MAX_SCHEMA_BYTES = MAX_SCHEMA_BYTES

__all__ = [
    "CAPABILITIES",
    "_MAX_SCHEMA_BYTES",
    "Any",
    "ConfigDict",
    "HeinzelError",
    "TypeAdapter",
    "capability_read_schema",
    "create_model",
    "get_type_hints",
    "hashlib",
    "inspect",
    "json",
]
