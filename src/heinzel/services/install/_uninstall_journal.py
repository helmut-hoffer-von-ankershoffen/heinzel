"""Portable integration encoding for uninstall recovery (ADR 0131).

Capture, physical validation and durable publication remain host responsibilities.
"""

from pathlib import Path
from typing import Protocol


class CapturedFile(Protocol):
    """Read-only facts supplied by the host ownership boundary."""

    @property
    def path(self) -> Path: ...

    @property
    def identity(self) -> tuple[int, ...]: ...

    @property
    def content(self) -> bytes: ...


class CapturedIntegration(Protocol):
    """Read-only facts supplied by the host ownership boundary."""

    @property
    def name(self) -> str: ...

    @property
    def prefix(self) -> Path: ...

    @property
    def platform(self) -> str: ...

    @property
    def unit(self) -> Path: ...

    @property
    def program(self) -> Path: ...

    @property
    def arguments(self) -> tuple[str, ...]: ...

    @property
    def environment(self) -> dict[str, str]: ...

    @property
    def directory(self) -> Path: ...

    @property
    def locks(self) -> tuple[Path, ...]: ...

    @property
    def files(self) -> tuple[CapturedFile, ...]: ...


class CapturedScope(Protocol):
    """An owner namespace that stdlib-only recovery rescans, supplied by the host ownership boundary."""

    @property
    def directory(self) -> Path: ...

    @property
    def file_prefix(self) -> str: ...

    @property
    def manager_prefix(self) -> str: ...


def integration_records(integrations: tuple[CapturedIntegration, ...]) -> list[dict[str, object]]:
    """Encode captured facts in historical field order without filesystem access.

    Raises:
        UnicodeDecodeError: If a captured definition is not UTF-8.
    """
    return [
        {
            "name": item.name,
            "prefix": str(item.prefix),
            "platform": item.platform,
            "unit": str(item.unit),
            "program": str(item.program),
            "arguments": list(item.arguments),
            "environment": item.environment,
            "directory": str(item.directory),
            "locks": [str(path) for path in item.locks],
            "files": [
                {
                    "path": str(file.path),
                    "identity": list(file.identity),
                    "content": file.content.decode("utf-8"),
                }
                for file in item.files
            ],
        }
        for item in integrations
    ]
