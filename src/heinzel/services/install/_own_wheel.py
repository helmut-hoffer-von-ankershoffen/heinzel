"""hz's own copy of the release wheel it is installed from, so that no change depends on the release still being there.

Beta and Dev install hz from its release's wheel, and uv's receipt names that address. uv asks it again whenever
anything else in the tool changes, a plugin say. But a Dev build is deleted after a few days (ADR 0114). So hz keeps
the bytes it verified before the install, one wheel at a time beneath its sha256, and hands uv that file instead.
Afterwards the receipt and uv's source record name the release's address again, as if uv had read it there. If that
can't be done, the tool folder is put back as it was.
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
import subprocess
import tomllib
from collections.abc import Callable
from contextlib import suppress
from pathlib import Path
from typing import Any, cast
from urllib.parse import unquote, urlsplit

import tomlkit
from packaging.requirements import InvalidRequirement, Requirement

from heinzel.services.core._private_control import private_directory
from heinzel.services.install._bytecode import copy_installed
from heinzel.services.install._chosen_wheel import release_wheel
from heinzel.spec._errors import HeinzelError

FOLDER = "own-wheel"
_CONTINUITY = frozenset({".heinzel-startup-state", ".heinzel-startup-pending"})
"""What says how the tool must look (`_installation_continuity`): never copied, removed or put back here."""
type Done = subprocess.CompletedProcess[str]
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


def _names(kept: Path, text: object) -> bool:
    """Whether `text`, a path or a `file:` address in anyone's spelling, names the kept wheel.

    Python and uv escape different characters of a path (`+`, `@`, `(`, `,`, `'`, `&`, `!`), so the text never counts.
    """
    parts = urlsplit(str(text))
    try:
        return Path(unquote(parts.path) if parts.scheme == "file" else str(text)).samefile(kept)
    except (OSError, ValueError):
        return False


class ToolCopy:
    """The tool folder as it is, for the one case that uv's work is done but its records can't be finished.

    It lies in the cache beside the kept wheel, for as long as one uv command runs. The continuity files stay in the
    tool: they say what the folder must match.
    """

    def __init__(self, prefix: Path, store: OwnWheel) -> None:
        """Copy `prefix`; a copy a killed command left is dropped.

        Raises:
            HeinzelError: If it can't be copied, for example for lack of space; nothing was changed then.
        """
        self._prefix, self._folder = prefix, store.folder.with_name(f"{FOLDER}-before")
        self.discard()
        try:
            private_directory(self._folder)
            for source in prefix.iterdir():
                if source.name not in _CONTINUITY:
                    self._copy(source, self._folder / source.name)
        except (OSError, HeinzelError) as exc:
            self.discard()
            msg = f"The installation could not be copied before the change ({exc}), so nothing was changed."
            raise HeinzelError(msg) from exc

    @staticmethod
    def _copy(source: Path, target: Path) -> None:
        if source.is_dir() and not source.is_symlink():
            copy_installed(source, target)
        else:
            shutil.copy2(source, target, follow_symlinks=False)

    def restore(self) -> None:
        """Put every entry back; the folder itself and its continuity files stay.

        Raises:
            HeinzelError: If an entry can't be put back; the copy then stays where the message says.
        """
        try:
            for entry in self._prefix.iterdir():
                if entry.name in _CONTINUITY:
                    continue
                if entry.is_dir() and not entry.is_symlink():
                    shutil.rmtree(entry)
                else:
                    entry.unlink()
            for source in self._folder.iterdir():
                self._copy(source, self._prefix / source.name)
        except OSError as exc:
            msg = (
                f"The installation in {self._prefix} could not be put back ({exc}). A copy from before the change is "
                f"in {self._folder}; reinstall Heinzel before you restart it."
            )
            raise HeinzelError(msg) from exc

    def discard(self) -> None:
        """Remove the copy."""
        shutil.rmtree(self._folder, ignore_errors=True)


def run(command: list[str], store: OwnWheel | None, prefix: Path, uv: Callable[[list[str]], Done]) -> Done:
    """Run `command` with `uv`, with hz's own kept wheel in place of its release's address when there is a copy.

    The release may be deleted by now. Without a copy, a failure to read it says what to do. When uv is done but the
    address can't be put back into its records, the tool folder is put back as it was and the answer is a failure.

    Raises:
        HeinzelError: If the tool folder can't be copied first, or can't be put back.
    """
    given, name_release = from_kept(command, store)
    if store is None or name_release is None:
        result = uv(given)
        gone = explained(given, f"{result.stderr}{result.stdout}") if result.returncode else ""
        return _failed(result, gone) if gone else result
    before = ToolCopy(prefix, store)
    try:
        result = uv(given)
    except BaseException:
        before.discard()  # what uv left is for the caller's own recovery, as without a kept wheel
        raise
    if result.returncode == 0:
        try:
            name_release(prefix)
        except _RecordsError as exc:
            before.restore()
            result = _failed(result, f"{exc} The installation was put back as it was, so nothing changed.")
    before.discard()
    return result


def _failed(result: Done, said: str) -> Done:
    stderr = f"{result.stderr.rstrip()}\n{said}\n".lstrip()
    return subprocess.CompletedProcess(result.args, result.returncode or 1, result.stdout, stderr)


class _RecordsError(HeinzelError):
    """uv's records of the kept wheel are not what hz can turn back into the release's address."""


def _name_release(prefix: Path, kept: Path, url: str) -> None:
    """Let the receipt and uv's source record name the release's address, exactly as uv writes them for it.

    Raises:
        _RecordsError: If either is not what uv writes for the kept file.
    """
    msg = "uv's records of the kept hz wheel are not as expected."
    try:
        receipt = prefix / "uv-receipt.toml"
        raw = receipt.read_text(encoding="utf-8")
        document, data = tomlkit.parse(raw), tomllib.loads(raw)
        entries = (cast("Any", document)["tool"]["requirements"], data["tool"]["requirements"])
        for listed in entries:
            if not _names(kept, listed[0]["path"]):
                raise _RecordsError(msg)
            del listed[0]["path"]
            listed[0]["url"] = url
        written = tomlkit.dumps(document)
        [folder] = prefix.glob("lib/python*/site-packages/heinzel-*.dist-info")
        _name_in_metadata(folder, kept, url)
        if tomllib.loads(written) != data:
            raise _RecordsError(msg)
        _replace(receipt, written.encode())
    except (OSError, KeyError, IndexError, TypeError, ValueError, AttributeError, RecursionError) as exc:
        raise _RecordsError(msg) from exc


def _name_in_metadata(folder: Path, kept: Path, url: str) -> None:
    """Rewrite `direct_url.json`, drop what uv notes only of a local file, and list both so in `RECORD`.

    Raises:
        ValueError: If the source record names another file.
    """
    source, record = folder / "direct_url.json", folder / "RECORD"
    if not _names(kept, cast("dict[str, object]", json.loads(source.read_text(encoding="utf-8"))).get("url")):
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
