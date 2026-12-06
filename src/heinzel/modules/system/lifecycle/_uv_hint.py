"""The historical launcher's uv spelling, read for offline removal only."""

from pathlib import Path

from pydantic import JsonValue, TypeAdapter

from heinzel import HeinzelError
from heinzel.kernel import private_read


def removal_uv_hint(state: Path) -> Path:
    """Read only the historical launcher's uv spelling; removal never executes or resolves this path.

    Raises:
        HeinzelError: If an existing integration has no bounded absolute historical spelling.
    """
    try:
        record = TypeAdapter(dict[str, JsonValue]).validate_json(private_read(state / "ui/service.json"))
    except FileNotFoundError:
        return Path("/usr/bin/uv")  # No record: only absent-integration inspection uses this inert value.
    value = record.get("uv")
    if not isinstance(value, str) or not Path(value).is_absolute() or len(value) > 4 * 1024 or "\x00" in value:
        msg = "The recorded web installation identity changed; it was left untouched."
        raise HeinzelError(msg)
    return Path(value)
