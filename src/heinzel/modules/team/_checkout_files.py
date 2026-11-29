"""Files of a team checkout: read, parse and write them, never through a symbolic link."""

__lazy_modules__ = [
    "heinzel.modules.team._yaml",
]

import os
from pathlib import Path

from pydantic import BaseModel, ValidationError

from heinzel.kernel import HeinzelError
from heinzel.modules.team._yaml import MAX_BYTES, YamlError, load


def inside(checkout: Path, relative: str) -> Path:
    """`checkout / relative`, refusing a path whose existing parts include a symbolic link.

    `relative` is a constant or built from a checked handle, so it never climbs out with `..`.

    Raises:
        HeinzelError: If a part is a link.
    """
    current = checkout.resolve()
    for part in Path(relative).parts:
        current /= part
        if current.is_symlink():
            msg = f"{current} is a symbolic link; hz reads and writes the team repository's own files only"
            raise HeinzelError(msg)
    return current


def exists(checkout: Path, relative: str) -> bool:
    return inside(checkout, relative).exists()


def read(checkout: Path, relative: str) -> str:
    """A file of the checkout, at most `MAX_BYTES`, never through a link.

    Raises:
        HeinzelError: If it is a link, too large, not a file or unreadable.
    """
    path = inside(checkout, relative)
    try:
        descriptor = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
        with os.fdopen(descriptor, "rb") as file:
            data = file.read(MAX_BYTES + 1)
    except OSError as exc:
        msg = f"Can't read {path}: {exc.strerror or exc}"
        raise HeinzelError(msg) from exc
    if len(data) > MAX_BYTES:
        msg = f"{path} is larger than {MAX_BYTES // 1024} KiB; a team repository's data files are small"
        raise HeinzelError(msg)
    try:
        return data.decode()
    except UnicodeDecodeError as exc:
        msg = f"{path} isn't UTF-8 text"
        raise HeinzelError(msg) from exc


def parsed[M: BaseModel](model: type[M], checkout: Path, relative: str) -> M:
    """A data file of the checkout as `model`.

    Raises:
        HeinzelError: If it can't be read, isn't the YAML hz reads, or doesn't fit the model.
    """
    try:
        return model.model_validate(load(read(checkout, relative)))
    except YamlError as exc:
        msg = f"{relative} in {checkout}: {exc}"
        raise HeinzelError(msg) from exc
    except ValidationError as exc:
        problems = "; ".join(f"{'.'.join(map(str, e['loc'])) or 'file'}: {e['msg']}" for e in exc.errors())
        msg = f"{relative} in {checkout} is invalid: {problems}"
        raise HeinzelError(msg) from exc


def write_files(checkout: Path, files: dict[str, str]) -> None:
    """Write files into the checkout, creating directories, never following a link.

    Raises:
        HeinzelError: If a path runs through a link or can't be written.
    """
    for relative, text in files.items():
        path = inside(checkout, relative)
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            inside(checkout, relative)  # again: a directory created above can't be a link, one found can
            flags = os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, "O_NOFOLLOW", 0)
            # Owner-only: the roster names people, and git records no permission but the executable bit anyway.
            descriptor = os.open(path, flags, 0o600)
            with os.fdopen(descriptor, "w", encoding="utf-8", newline="\n") as file:
                file.write(text)
        except OSError as exc:
            msg = f"Can't write {path}: {exc.strerror or exc}"
            raise HeinzelError(msg) from exc
