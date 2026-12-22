"""Whether the daemon answered a handover request, from the two private files alone.

A process of an earlier release may load this file after an update replaced the installed ones, next to its own older
modules. So it takes from its siblings only names that release 0.9.98 has too.
"""

__lazy_modules__ = [
    "heinzel.modules.system.daemon._recovery_files",
]

import json
import re
from pathlib import Path

from pydantic import TypeAdapter

from heinzel import HeinzelError
from heinzel.kernel import DaemonHandoverObservation
from heinzel.modules.system.daemon._recovery_files import recovery_file

REQUEST = "handover-request.json"
MAX_BOOT_IDENTITY = 128
MAX_OBSERVATION_BYTES = 128 * 1024


def completed_request(content: bytes, result: DaemonHandoverObservation) -> bool:
    """Only the exact private request form that can be committed by a manager-bound tick."""
    data = TypeAdapter(dict[str, object]).validate_json(content, strict=True)
    if content != (json.dumps(data, indent=2) + "\n").encode():
        return False
    birth = {"birth_ticks", "birth_hz", "birth_ns_dev", "birth_ns_ino"}
    fields = {"request_id", "boot", "unit_signature", *birth}
    if "mutation_binding" in data:
        fields.add("mutation_binding")
        if not isinstance(data["mutation_binding"], str) or not re.fullmatch(r"[a-f0-9]{64}", data["mutation_binding"]):
            return False
    return (
        set(data) == fields
        and all(type(value := data[k]) is int and value >= 0 for k in birth)
        and isinstance(data["boot"], str)
        and 0 < len(data["boot"]) <= MAX_BOOT_IDENTITY
        and data["request_id"] == result.request_id
        and data["unit_signature"] == result.old_unit_signature
    )


def handover_answered(directory: Path) -> bool:
    """Whether the daemon answered the handover request in `directory`: its observation names exactly that request.

    The daemon writes the observation last, after it checked and committed everything else. So the pair alone proves
    the handover finished, also when the daemon, its unit and the tool have been removed since. It says nothing about
    the tool installed now.
    """
    try:
        request = recovery_file(directory / REQUEST)
        observed = recovery_file(directory / "handover-observation.json")
        if len(observed.content) > MAX_OBSERVATION_BYTES:
            return False
        result = TypeAdapter(DaemonHandoverObservation).validate_json(observed.content, strict=True)
        return re.fullmatch(r"[a-f0-9]{64}", result.request_id) is not None and completed_request(
            request.content, result
        )
    except (OSError, ValueError, TypeError, RecursionError, HeinzelError):
        return False
