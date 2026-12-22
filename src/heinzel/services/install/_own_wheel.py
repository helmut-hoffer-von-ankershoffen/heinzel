"""hz's own copy of the release wheel it is installed from, so that no change depends on the release still being there.

Beta and Dev install hz from its release's wheel, and uv's receipt names that address. uv asks it again whenever
anything else in the tool changes, a plugin say. But a Dev build is deleted after a few days (ADR 0114). So hz keeps
the bytes it verified before the install, one wheel at a time beneath its sha256, and hands uv that file instead.
Afterwards the receipt and uv's source record name the release's address again, as if uv had read it there.
"""

import base64
import csv
import hashlib
import io
import json
import os
import re
import secrets
import shutil
import tomllib
from collections.abc import Callable
from contextlib import suppress
from pathlib import Path
from typing import Any, cast

import tomlkit
from packaging.requirements import InvalidRequirement, Requirement

from heinzel.services.core._private_control import private_directory
from heinzel.services.install._chosen_wheel import release_wheel
from heinzel.spec._errors import HeinzelError

FOLDER = "own-wheel"
GONE = (
    "hz is installed from a release that is not published any more, and this computer has no copy of its wheel. Run "
    "`hz system update` first: it moves hz to the newest version of your channel. Then try again."
)
_MISSING = re.compile(r"\b404\b|not found", re.IGNORECASE)


def _digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _replace(path: Path, data: bytes) -> None:
    partial = path.with_name(f".{path.name}.{secrets.token_hex(8)}")
    try:
        with partial.open("xb") as file:
            file.write(data)
            file.flush()
            os.fsync(file.fileno())
        partial.chmod(path.stat().st_mode & 0o777 if path.exists() else 0o600)
        partial.replace(path)
    finally:
        partial.unlink(missing_ok=True)


class OwnWheel:
    """The one kept wheel in the cache folder: `own-wheel/<sha256>/<file name>`."""

    def __init__(self, cache_dir: Path) -> None:
        """Keep it beneath `cache_dir`; nothing is created before there is a wheel."""
        self.folder = cache_dir / FOLDER

    def keep(self, url: str, digest: str, data: bytes) -> None:
        """Keep the verified wheel hz is installed from now, and drop the one before it.

        Raises:
            HeinzelError: If the folder is unsafe, or `data` is not what `digest` names.
            OSError: If it can't be written.
        """
        if _digest(data) != digest:
            msg = "The wheel to keep is not the file its digest names."
            raise HeinzelError(msg)
        home = self.folder / digest
        private_directory(home)
        _replace(home / url.rsplit("/", 1)[1], data)
        for other in self.folder.iterdir():
            if other.name != digest:
                shutil.rmtree(other, ignore_errors=True)

    def forget(self) -> None:
        """Remove the kept wheel: hz comes from the package index now, or is uninstalled."""
        shutil.rmtree(self.folder, ignore_errors=True)

    def find(self, url: str) -> Path | None:
        """The kept wheel of the release at `url`, its bytes checked now; None when there is none or it is damaged."""
        with suppress(OSError):
            for path in sorted(self.folder.glob(f"*/{url.rsplit('/', 1)[1]}")):
                if not path.is_symlink() and _digest(path.read_bytes()) == path.parent.name:
                    return path.resolve(strict=True)
        return None


def _core_index(command: list[str]) -> int | None:
    """Where a `uv tool install` command names hz's own requirement: after the interpreter."""
    if command[1:3] != ["tool", "install"] or "--python" not in command:
        return None
    index = command.index("--python") + 2
    return index if index < len(command) else None


def from_kept(command: list[str], store: OwnWheel | None) -> tuple[list[str], Callable[[Path], None] | None]:
    """`command` with hz's kept wheel in place of its release's address, and what puts the address back afterwards.

    Unchanged, with None, when hz comes from elsewhere or no copy is kept.
    """
    index = _core_index(command)
    url = None if store is None or index is None else release_wheel(command[index])
    if store is None or index is None or url is None or (kept := store.find(url)) is None:
        return command, None
    try:
        requirement = Requirement(command[index])
    except InvalidRequirement:  # an address alone: hz's own form, `heinzel @ ...`, always names it
        return command, None
    extras = f"[{','.join(sorted(requirement.extras))}]" if requirement.extras else ""
    replaced = [*command]
    replaced[index] = f"{requirement.name}{extras} @ {kept.as_uri()}"
    return replaced, lambda prefix: _name_release(prefix, kept, url)


def explained(command: list[str], output: str) -> str:
    """What to add to uv's `output` when it could not read hz's own release; empty for every other failure."""
    index = _core_index(command)
    url = None if index is None else release_wheel(command[index])
    return GONE if url is not None and url in output.replace("\n", "") and _MISSING.search(output) else ""


def _name_release(prefix: Path, kept: Path, url: str) -> None:
    """Let the receipt and uv's source record name the release's address, exactly as uv writes them for it.

    Raises:
        HeinzelError: If either is not what uv writes for the kept file, so nothing can be said about the tool.
    """
    msg = "uv's records of the kept hz wheel are not as expected; inspect the installation."
    try:
        receipt = prefix / "uv-receipt.toml"
        raw = receipt.read_text(encoding="utf-8")
        document, data = tomlkit.parse(raw), tomllib.loads(raw)
        entries = (cast("Any", document)["tool"]["requirements"], data["tool"]["requirements"])
        for listed in entries:
            if Path(str(listed[0]["path"])) != kept:
                raise HeinzelError(msg)
            del listed[0]["path"]
            listed[0]["url"] = url
        written = tomlkit.dumps(document)
        [folder] = prefix.glob("lib/python*/site-packages/heinzel-*.dist-info")
        _name_in_metadata(folder, kept, url)
        if tomllib.loads(written) != data:
            raise HeinzelError(msg)
        _replace(receipt, written.encode())
    except (OSError, KeyError, IndexError, TypeError, ValueError) as exc:
        raise HeinzelError(msg) from exc


def _name_in_metadata(folder: Path, kept: Path, url: str) -> None:
    """Rewrite `direct_url.json`, drop what uv notes only of a local file, and list both so in `RECORD`.

    Raises:
        ValueError: If the source record names another file.
    """
    source, record = folder / "direct_url.json", folder / "RECORD"
    if cast("dict[str, object]", json.loads(source.read_text(encoding="utf-8"))).get("url") != kept.as_uri():
        raise ValueError(source)
    named = json.dumps({"url": url, "archive_info": {}}, separators=(",", ":")).encode()
    (local := folder / "uv_cache.json").unlink(missing_ok=True)
    rows = list(csv.reader(record.read_text(encoding="utf-8").splitlines()))
    own, dropped = (f"{folder.name}/{path.name}" for path in (source, local))
    text = io.StringIO()
    writer = csv.writer(text, lineterminator="\n")
    for row in rows:
        if row[0] == own and len(row) > 1 and row[1]:
            hashed = hashlib.sha256(named).digest()
            encoded = base64.urlsafe_b64encode(hashed).rstrip(b"=").decode()
            writer.writerow([own, f"sha256={encoded}", str(len(named))])
        elif row[0] != dropped:
            writer.writerow(row)
    _replace(source, named)
    _replace(record, text.getvalue().encode())
