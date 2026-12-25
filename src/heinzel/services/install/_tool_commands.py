"""The uv commands that change a tool installation: target binding, transactions, attempts and the hz probe (ADR 0006).

`Installation` (`services.install._installation`) inherits these; they live apart only to keep each file readable.
Its historical module forwards a patch of a shared name here, so `heinzel.kernel.install._installation` stays the one
patch point.
"""

import os
import shlex
import stat
import subprocess
import sys
import tempfile
import tomllib
from collections.abc import Callable, Generator, Mapping, Sequence
from contextlib import AbstractContextManager, contextmanager
from contextvars import ContextVar
from pathlib import Path
from typing import TYPE_CHECKING, Any

from packaging.requirements import InvalidRequirement, Requirement

from heinzel.services.core._chat_limits import check_install
from heinzel.services.core._environment import subprocess_environment
from heinzel.services.core._progress import Progress
from heinzel.services.install import (
    _installation_continuity,
    _own_wheel,
    _receipt_pins,
    _replaced_files,
    _tool_links,
    _tool_python,
)
from heinzel.services.install._bytecode import undisturbed
from heinzel.services.install._compile_ahead import compile_ahead, compiled_before
from heinzel.services.install._own_python import isolated
from heinzel.services.install._uv_locate import missing_uv_message, with_search_path
from heinzel.spec._errors import HeinzelError

RECEIPT_FILENAME = "uv-receipt.toml"
MAX_RECEIPT_BYTES = 1024 * 1024

Runner = Callable[..., subprocess.CompletedProcess[str]]
"""Runs a command and returns the completed process: `runner(command)`, or `runner(command, environment)` with
variables to add to the environment."""


COMMAND_TIMEOUT = 900  # seconds; a uv tool install that downloads a lot is slow, one that hangs is broken
HZ_TIMEOUT = 120


def read_tool_receipt(prefix: Path) -> dict[str, Any]:
    """Parse the bounded receipt read by `read_tool_receipt_bytes`."""
    return tomllib.loads(read_tool_receipt_bytes(prefix).decode("utf-8"))


def read_tool_receipt_bytes(prefix: Path) -> bytes:
    """Read a bounded regular receipt without following a receipt symlink.

    Raises:
        ValueError: If the receipt is unsafe, oversized or changes during the read.
    """
    directory = os.open(prefix, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        fd = os.open(RECEIPT_FILENAME, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
        try:
            info = os.fstat(fd)
            if (
                not stat.S_ISREG(info.st_mode)
                or info.st_uid != os.getuid()
                or info.st_mode & 0o022
                or info.st_size > MAX_RECEIPT_BYTES
            ):
                msg = "The uv tool receipt is unsafe or too large."
                raise ValueError(msg)
            parts: list[bytes] = []
            remaining = MAX_RECEIPT_BYTES + 1
            while remaining:
                chunk = os.read(fd, min(remaining, 65536))
                if not chunk:
                    break
                parts.append(chunk)
                remaining -= len(chunk)
            data = b"".join(parts)
            after = os.fstat(fd)
            if len(data) > MAX_RECEIPT_BYTES or (
                info.st_dev,
                info.st_ino,
                info.st_size,
                info.st_mode,
                info.st_uid,
                info.st_mtime_ns,
                info.st_ctime_ns,
            ) != (
                after.st_dev,
                after.st_ino,
                after.st_size,
                after.st_mode,
                after.st_uid,
                after.st_mtime_ns,
                after.st_ctime_ns,
            ):
                msg = "The uv tool receipt changed during inspection."
                raise ValueError(msg)
        finally:
            os.close(fd)
    finally:
        os.close(directory)
    return data


def _constraint_arguments(path: Path, constraints: list[str]) -> list[str]:
    """Write `constraints` to a private file at `path`; uv's argument for it, nothing without any.

    Raises:
        HeinzelError: If they are too large.
        OSError: If the file cannot be written.
    """
    if not constraints:
        return []
    contents = ("\n".join(constraints) + "\n").encode("utf-8")
    if len(contents) > 1024 * 1024:
        msg = "The receipt constraints are too large to preserve safely; inspect and update manually."
        raise HeinzelError(msg)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "wb") as stream:
        stream.write(contents)
    return ["--constraints", str(path)]


class ToolCommands:
    """The uv tool commands of an `Installation`, which supplies the state and checks declared here."""

    own_wheel: "_own_wheel.OwnWheel | None" = None
    """hz's copy of the release wheel it is installed from; set by whoever knows the cache folder."""
    web_bytecode: Path | None = None
    """Where the supervised web server keeps its compiled modules (`_bytecode.web_cache`); set with it."""
    compile_lists: Path | None = None
    """A folder in hz's state folder that only `compile_ahead` uses, while it runs; set by whoever knows the state."""

    prefix: Path
    _progress: Progress
    _runner: Runner
    _uv: str | None
    _tool_scope: ContextVar[
        tuple[
            dict[str, str],
            tuple[tuple[int, int], ...],
            dict[str, tuple[int, int, str]],
            tuple[str, str, tuple[int, ...]],
        ]
        | None
    ]
    _target_python: ContextVar[tuple[str, str, tuple[int, ...]] | None]

    if TYPE_CHECKING:

        def requirements(self) -> list[str] | None: ...

        def recovering(self) -> AbstractContextManager[None]: ...
        def tool_constraints(self) -> list[str]: ...

        def validate_install_constraints(self, requirements: list[str], constraints: tuple[str, ...]) -> None: ...

        def startup_fingerprint(self) -> str: ...

    def tool_install_command(
        self,
        core: str,
        plugins: Sequence[str],
        *,
        refresh: bool = False,
        reinstall: bool = True,
        original: bool = False,
    ) -> list[str]:
        """Reinstall the tool environment from `core` with `plugins`, on the Python Heinzelmännchen runs on.

        With `refresh` uv asks the indexes and git remotes again instead of trusting its cache, so a branch is
        resolved to its newest commit and an index to its newest release. Without `reinstall`, what is installed and
        still satisfies the requirements stays as it is (automatic updates, ADR 0116). Inside `newer_interpreter` the
        command names that verified interpreter instead, unless `original` asks for the one the tool runs on (a
        restore always does).
        """
        requirement = _receipt_pins.core_requirement(core)
        scope = self._tool_scope.get()
        target = None if original else self._target_python.get()
        if target is not None:
            python = target[0]
        else:
            python = scope[3][0] if scope else _installation_continuity.tool_python(self.prefix)[0]
        command = [
            self.uv,
            "tool",
            "install",
            *(["--reinstall"] if reinstall else []),
            *(["--refresh"] if refresh else []),
            "--python",
            python,
            requirement,
        ]
        for plugin in plugins:
            command += ["--with", plugin]
        return command

    @property
    def changes_interpreter(self) -> bool:
        """Whether installs now go onto a newer interpreter (`newer_interpreter`), so uv recreates the tool folder."""
        return self._target_python.get() is not None

    @contextmanager
    def newer_interpreter(self, version: str, environment: Mapping[str, str] | None = None) -> Generator[str]:
        """Install onto a verified uv-managed Python `version` (`X.Y`) for one update; yields its path.

        A target release that needs a newer Python than the tool runs on can only be reached this way. The
        interpreter is obtained (uv installs it if missing) and verified before anything is installed; restores keep
        naming the original interpreter.

        Yields:
            The path of the verified interpreter.

        Raises:
            HeinzelError: If uv can't provide a verified interpreter; the tool is untouched then.
        """
        identity = _tool_python.managed_python(self._runner, self.uv, version, environment)
        token = self._target_python.set(identity)
        try:
            yield identity[0]
        finally:
            self._target_python.reset(token)

    def pip_command(self, action: str, spec: str) -> list[str]:
        """`uv pip install` or `uninstall` into the environment Heinzelmännchen runs in."""
        return [self.uv, "pip", action, "--python", sys.executable, spec]

    def _tool_target(self) -> dict[str, str]:
        """Bind uv's tool store and executable directory to the running installation.

        Raises:
            HeinzelError: If the receipt does not identify the running tool and its installed entry point.
            DeadCommandError: If one of its commands leads nowhere.
        """
        msg = "Cannot verify the running uv tool and its hz entry point; update it explicitly with uv."
        try:
            prefix = self.prefix.resolve(strict=True)
            if prefix.name != _receipt_pins.CORE_DISTRIBUTION:
                raise HeinzelError(msg)
            data = read_tool_receipt(prefix)
            entries = data["tool"]["entrypoints"]
            if (prefix / "bin").is_symlink():
                raise HeinzelError(msg)
            matches = [item for item in entries if item.get("name") == "hz"]
            if len(matches) != 1:
                raise HeinzelError(msg)
            executable = Path(matches[0]["install-path"])
            directory = executable.parent.resolve(strict=True)
            for item in entries:
                name, path = item["name"], Path(item["install-path"])
                if (
                    not isinstance(name, str)
                    or not name
                    or name in {".", ".."}
                    or Path(name).name != name
                    or not path.is_absolute()
                    or path.name != name
                    or path.parent.resolve(strict=True) != directory
                    or not path.is_symlink()
                    or (prefix / "bin" / name).is_symlink()
                    or not (prefix / "bin" / name).is_file()
                ):
                    raise HeinzelError(msg)
                if not path.exists():
                    raise _tool_links.DeadCommandError(path, prefix / "bin" / name)
                if path.resolve(strict=True) != (prefix / "bin" / name).resolve(strict=True):
                    raise HeinzelError(msg)
            return {"UV_TOOL_DIR": str(prefix.parent), "UV_TOOL_BIN_DIR": str(directory)}
        except (OSError, ValueError, TypeError, KeyError, AttributeError, tomllib.TOMLDecodeError) as exc:
            raise HeinzelError(msg) from exc

    @contextmanager
    def tool_transaction(self) -> Generator[None]:
        """Keep a validated target only for one update and its recovery attempt.

        Raises:
            HeinzelError: If the target or interpreter cannot be verified.
        """
        scope = self._tool_scope.get()
        if scope is not None:
            self._current_tool_target()
            if self._tool_target() != scope[0] or _installation_continuity.tool_python(self.prefix) != scope[3]:
                msg = "The verified uv tool target or interpreter changed; inspect it before updating."
                raise HeinzelError(msg)
            yield
            return
        target = self._tool_target()
        identities = self._target_directories(target)
        owned = self._owned_tool_links(target)
        python = _installation_continuity.tool_python(self.prefix)
        if self._tool_target() != target or self._target_directories(target) != identities:
            msg = "The verified uv tool target changed; update it explicitly with uv."
            raise HeinzelError(msg)
        token = self._tool_scope.set((target, identities, owned, python))
        try:
            yield
        finally:
            self._tool_scope.reset(token)

    def _owned_tool_links(self, target: Mapping[str, str]) -> dict[str, tuple[int, int, str]]:
        """Capture only receipt-owned, presently verified links for this operation's recovery.

        Raises:
            HeinzelError: If the entrypoints cannot be verified.
        """
        msg = "The verified uv tool entrypoints changed; update it explicitly with uv."
        try:
            if self._tool_target() != target:
                raise HeinzelError(msg)
            prefix = self.prefix.resolve(strict=True)
            data = read_tool_receipt(prefix)
            owned: dict[str, tuple[int, int, str]] = {}
            for entry in data["tool"]["entrypoints"]:
                path = Path(entry["install-path"])
                name = entry["name"]
                if path.parent.resolve(strict=True) != Path(target["UV_TOOL_BIN_DIR"]) or path.name != name:
                    raise HeinzelError(msg)
                info = path.lstat()
                link = str(path.readlink())
                if path.resolve(strict=True) != (prefix / "bin" / name).resolve(strict=True):
                    raise HeinzelError(msg)
                owned[name] = (info.st_dev, info.st_ino, link)
            if self._tool_target() != target:
                raise HeinzelError(msg)
        except (OSError, ValueError, TypeError, KeyError, AttributeError, tomllib.TOMLDecodeError) as exc:
            raise HeinzelError(msg) from exc
        else:
            return owned

    @staticmethod
    def _target_directories(
        target: Mapping[str, str], owned: Mapping[str, tuple[int, int, str]] | None = None
    ) -> tuple[tuple[int, int], ...]:
        """Refuse a missing, replaced or symlinked authority directory (`services.install._tool_links`)."""
        return _tool_links.target_directories(target, owned)

    def _current_tool_target(self, *, recovery: bool = False) -> dict[str, str]:
        scope = self._tool_scope.get()
        if scope is None:
            target = self._tool_target()
            self._target_directories(target)
            return target
        target, identities, owned, _python = scope
        if self._target_directories(target, owned if recovery else None) != identities:
            msg = "The verified uv tool target changed; update it explicitly with uv."
            raise HeinzelError(msg)
        return target

    def run(
        self,
        command: list[str],
        failure: str,
        activity: str,
        environment: Mapping[str, str] | None = None,
        *,
        additional_constraints: tuple[str, ...] = (),
    ) -> None:
        """Run a command with a progress indicator, with `environment` added to its environment if given.

        `additional_constraints` applies only to uv tool installs and is combined with the verified receipt policy
        for both the attempt and any recovery. Conflicting or malformed constraints are refused before uv starts.

        Raises:
            HeinzelError: If the command fails or its tool target or constraints cannot be verified.
        """
        if command[1:3] == ["tool", "install"]:
            self._run_tool(command, failure, activity, environment, additional_constraints)
            return
        if additional_constraints:
            msg = "Tool constraints cannot be applied to this command."
            raise HeinzelError(msg)
        result = self.attempt(command, activity, environment)
        if result.returncode != 0:
            msg = f"{failure}\n{result.stderr.strip() or result.stdout.strip()}"
            raise HeinzelError(msg)

    def _run_tool(
        self,
        command: list[str],
        failure: str,
        activity: str,
        environment: Mapping[str, str] | None,
        additional_constraints: tuple[str, ...],
    ) -> None:
        with self.tool_transaction():
            requirements = self.requirements()
            if not requirements:
                msg = "Cannot verify the running uv tool requirements; update it explicitly with uv."
                raise HeinzelError(msg)
            try:
                constraints = [*self.tool_constraints(), *(str(Requirement(item)) for item in additional_constraints)]
            except InvalidRequirement as exc:
                msg = "The additional tool constraints are invalid; the update was not started."
                raise HeinzelError(msg) from exc
            if additional_constraints:
                try:
                    python = command.index("--python")
                    selected = [
                        command[python + 2],
                        *(command[index + 1] for index, item in enumerate(command) if item == "--with"),
                    ]
                except (ValueError, IndexError) as exc:
                    msg = "The selected tool requirements cannot be verified; the update was not started."
                    raise HeinzelError(msg) from exc
                self.validate_install_constraints(selected, tuple(constraints))
            if constraints and any(arg.startswith(("-c", "--constraints")) for arg in command):
                msg = "Cannot combine supplied constraints with the existing receipt policy; update manually."
                raise HeinzelError(msg)
            restore = self.tool_install_command(requirements[0], requirements[1:], original=True)
            # A recovery puts the previous tool back with the whole policy, also what this attempt releases.
            with self.recovering():
                previous = [*self.tool_constraints(), *(str(Requirement(item)) for item in additional_constraints)]
            with tempfile.TemporaryDirectory(prefix="heinzel-tool-constraints-") as directory:
                args = _constraint_arguments(Path(directory) / "constraints.txt", constraints)
                kept = args
                if previous != constraints:
                    kept = _constraint_arguments(Path(directory) / "previous.txt", previous)
                self._run_tool_with_policy(command + args, restore, kept, (failure, activity), environment)

    def _run_tool_with_policy(
        self,
        command: list[str],
        restore: list[str],
        constraints: list[str],
        messages: tuple[str, str],
        environment: Mapping[str, str] | None,
    ) -> None:
        """Run the attempt and recovery with captured policy.

        Raises:
            HeinzelError: If the attempt fails.
        """
        failure, activity = messages
        target = self._current_tool_target()
        try:
            original = self.startup_fingerprint()
        except HeinzelError:
            original = None
        result = self.attempt(command, activity, environment)
        if result.returncode == 0:
            return
        detail = result.stderr.strip() or result.stdout.strip()
        try:
            intact = self._tool_target() == target
        except HeinzelError:
            intact = False
        recovery = ""
        if not intact:
            try:
                restored = self.attempt(
                    restore + constraints, "Restoring the previous tool", environment, recovery=True
                )
                if restored.returncode == 0 and original is not None and self.startup_fingerprint() == original:
                    self.hz("--version")
                    recovery = "The previous tool was restored."
            except HeinzelError:
                pass
            if not recovery:
                recovery = f"The previous tool may not start; restore it with: {self.tool_restore_hint(restore)}"
                if constraints:
                    recovery += " Inspect and reapply its original constraints when restoring manually."
        msg = "\n".join(part for part in (failure, detail, recovery) if part)
        raise HeinzelError(msg)

    def tool_restore_hint(self, command: Sequence[str]) -> str:
        """Show a restore command with its verified tool store and executable directory."""
        scope = self._tool_scope.get()
        target = scope[0] if scope else self._tool_target()
        variables = " ".join(f"{key}={shlex.quote(value)}" for key, value in target.items())
        return f"{variables} {shlex.join(command)}"

    def attempt(
        self, command: list[str], activity: str, environment: Mapping[str, str] | None = None, *, recovery: bool = False
    ) -> subprocess.CompletedProcess[str]:
        """Run a command with a progress indicator and return how it ended, for callers that explain a failure.

        Raises:
            HeinzelError: If the selected interpreter cannot be verified, or a chat's action asks for the change.
        """
        check_install()
        if command[1:3] == ["tool", "install"]:
            environment = dict(environment or {}) | self._current_tool_target(recovery=recovery)
            scope = self._tool_scope.get()
            python = scope[3] if scope else _installation_continuity.tool_python(self.prefix)
            if (
                _installation_continuity.external_python(Path(python[0])) != python
                or (not recovery and _installation_continuity.tool_python(self.prefix) != python)
                or command.count("--python") != 1
            ):
                msg = "The original tool interpreter changed; inspect the installation before updating."
                raise HeinzelError(msg)
            position = command.index("--python") + 1
            target = None if recovery else self._target_python.get()
            if target is not None and position < len(command) and command[position] == target[0]:
                if _installation_continuity.external_python(Path(target[0])) != target:
                    msg = "The selected newer interpreter changed; the update was not started."
                    raise HeinzelError(msg)
            elif position >= len(command) or command[position] != python[0]:
                msg = "The selected tool interpreter changed; reload before updating."
                raise HeinzelError(msg)
            _replaced_files.load_before_change(self.prefix)
        installs = command[1:3] == ["tool", "install"]
        kept = _installation_continuity.kept_records(self.prefix) if installs else {}
        compiled = compiled_before(self.prefix, self.web_bytecode) if installs and not sys.dont_write_bytecode else None
        with self._progress.task(activity):
            try:
                result = _own_wheel.run(
                    command,
                    self.own_wheel,
                    self.prefix,
                    lambda given: undisturbed(
                        lambda: self._runner(given, environment) if environment else self._runner(given), self.prefix
                    ),
                )
            except BaseException as exc:
                if lost := self._put_back(kept):
                    exc.add_note(lost)
                raise
            if lost := self._put_back(kept):  # uv's outcome stands; the lost record is said, not raised over it
                stderr = f"{result.stderr}\n" if result.stderr else ""
                result = subprocess.CompletedProcess(result.args, result.returncode, result.stdout, stderr + lost)
            if compiled is not None and result.returncode == 0:
                compile_ahead(self.prefix, compiled, self.compile_lists)
            return result

    def _put_back(self, kept: dict[str, bytes]) -> str:
        """Put back the records uv deleted when it recreated the tool folder; why not, or empty when they are back."""
        if not kept:
            return ""
        try:
            _installation_continuity.put_back_records(self.prefix, kept)
        except OSError as exc:
            return f"Heinzel couldn't put back its startup record in {self.prefix} ({exc}); uv's result stands."
        return ""

    def hz(self, *args: str) -> str:
        """Run `hz` in a fresh interpreter and return its output; this process still has the old environment loaded.

        Raises:
            HeinzelError: If the command fails.
        """
        try:
            result = subprocess.run(  # noqa: S603 - our own interpreter and module
                [sys.executable, *isolated(), "-m", "heinzel", *args],
                capture_output=True,
                text=True,
                check=False,
                timeout=HZ_TIMEOUT,
                # A probe, not a person: no update check (ADR 0031) to wait for or to spend a request on.
                env=with_search_path(subprocess_environment()) | {"HZ_UPDATE_CHECK": "false"},
            )
        except subprocess.TimeoutExpired as exc:
            msg = f"`hz {' '.join(args)}` did not finish within {HZ_TIMEOUT}s after the change."
            raise HeinzelError(msg) from exc
        except OSError as exc:
            msg = f"`hz {' '.join(args)}` could not start after the change."
            raise HeinzelError(msg) from exc
        if result.returncode != 0:
            msg = f"`hz {' '.join(args)}` failed after the change:\n{result.stderr}"
            raise HeinzelError(msg)
        return result.stdout

    @property
    def uv(self) -> str:
        """The uv executable.

        Raises:
            HeinzelError: If uv is not installed.
        """
        if not self._uv:
            raise HeinzelError(missing_uv_message())
        return self._uv
