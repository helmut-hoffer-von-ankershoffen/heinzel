"""Turn an `OperationLet` into a Typer command."""

import contextlib
import inspect
import json
import sys
from collections.abc import Callable
from datetime import date, datetime, time
from enum import StrEnum
from pathlib import Path
from types import UnionType
from typing import TYPE_CHECKING, Annotated, Any, Literal, Union, cast, get_args, get_origin

import typer
from pydantic import (
    AwareDatetime,
    BaseModel,
    FutureDate,
    FutureDatetime,
    NaiveDatetime,
    PastDate,
    PastDatetime,
    TypeAdapter,
    ValidationError,
)
from pydantic.fields import FieldInfo
from rich.console import Console
from rich.text import Text

from heinzel.heads._click_result import UNREADABLE, exit_code, read
from heinzel.heads._error_body import error_body, os_words
from heinzel.heads._presence import mark_presence
from heinzel.heads.cli import _playful
from heinzel.heads.cli._ending import Ending
from heinzel.heads.cli._progress import ConsoleProgress
from heinzel.heads.cli._render import TerminalSafe, message, show, to_json
from heinzel.kernel import CurrentUser, HeinzelError, OperationLet, Prompter
from heinzel.services.core._error_kind import broke

if TYPE_CHECKING:
    from heinzel.kernel import _head_view

from heinzel.kernel.ai._agent_writes import Caller, calling
from heinzel.services.core._config_problem import sentence
from heinzel.services.core._service_mark import handed_over
from heinzel.spec._signatures import parameter_signature

FORMAT_PARAMETER = "output_format"
JSON_PARAMETER = "json_output"


class Format(StrEnum):
    """How a command prints its result."""

    TEXT = "text"
    JSON = "json"


def has_terminal() -> bool:
    """Check terminal availability on demand while retaining the command's existing prompt boundary."""
    from heinzel.heads.cli._setup import has_terminal as terminal_available  # noqa: PLC0415 - only when executing a command

    return terminal_available()


def command(  # noqa: PLR0913 - the head's collaborators, plus the optional prologue and epilogue
    kernel: "_head_view.HeadKernel",
    operation: OperationLet,
    console: Console,
    err_console: Console,
    progress: ConsoleProgress,
    *,
    module: str = "",
    prologue: Callable[[object], None] | None = None,
    epilogue: Callable[[], None] | None = None,
) -> Callable[..., None]:
    """A Typer-compatible callable that runs the operation through the kernel and presents its result.

    The command's signature is the operation's, minus injected parameters, plus `--format` and its shorthand `--json`.
    Parameters without a default become arguments, the others options; `Field(description=...)` becomes their help
    text. Progress goes to stderr, so stdout always holds just the result. With JSON output an operation's named
    steps go to stderr as one JSON object per `phase` event, and are left out when stderr is stdout (`2>&1`).
    `prologue` runs before text output, with the result, and `epilogue` after it; neither runs for JSON.
    A failure prints `Error: ...`; with JSON output it is one JSON error object on stderr (`_say_failure`).
    """
    operation_parameters = [
        parameter
        for parameter in parameter_signature(operation.func).parameters.values()
        if not kernel.provides(parameter.annotation)
    ]
    parameters = [_cli_parameter(parameter) for parameter in operation_parameters]
    aliases = {p.name: _alias(p) for p in operation_parameters if p.default is not p.empty and _positional(p)}
    format_option = inspect.Parameter(
        FORMAT_PARAMETER,
        inspect.Parameter.KEYWORD_ONLY,
        default=None,
        annotation=Annotated[
            Format | None,
            typer.Option(
                "--format",
                help="Output format; defaults to the output_format setting (HZ_OUTPUT_FORMAT), which is text.",
                case_sensitive=False,
            ),
        ],
    )
    json_option = inspect.Parameter(
        JSON_PARAMETER,
        inspect.Parameter.KEYWORD_ONLY,
        default=False,
        annotation=Annotated[bool, typer.Option("--json", help="Shorthand for --format json, for scripts and agents.")],
    )

    def run(**kwargs: Any) -> None:  # noqa: ANN401 - forwarded to the operation
        from heinzel.heads.cli._setup import ConsolePrompter  # noqa: PLC0415 - prompts only run with a command

        chosen = kwargs.pop(FORMAT_PARAMETER)
        _fold_aliases(kwargs, aliases, operation_parameters)
        as_json = kwargs.pop(JSON_PARAMETER) or (chosen or Format(kernel.settings.output_format)) is Format.JSON
        progress.enabled = not as_json
        progress.as_json = as_json
        # On a terminal, and not for scripts (--json), operations that ask (a plugin's preview) may ask.
        kernel.bind(Prompter, ConsolePrompter(console) if has_terminal() and not as_json else Prompter())
        try:
            # The supported service-manager tick is a trusted owner CLI entry point. MCP keeps its own
            # context, so a model-triggered tick cannot obtain the daemon's standing-grant authority. A single job is
            # the daemon's only in the child the background service started (ADR 0194); typed by hand it is yours.
            identity: Literal["daemon", "cli"] = "daemon" if _is_daemon(kernel, module, operation.name) else "cli"
            caller = Caller("daemon", "tick") if identity == "daemon" else Caller("person", "cli", attended=True)
            progress.process = Ending() if identity == "daemon" and operation.name != "tick" else None
            watched = progress.process.watched() if progress.process is not None else contextlib.nullcontext()
            with kernel.resolve(CurrentUser).local(identity), calling(caller), watched:
                mark_presence(kernel, module)
                try:
                    result = kernel.invoke(operation, **kwargs)
                finally:
                    progress.finish()
        except (HeinzelError, OSError) as exc:
            playful = isinstance(exc, HeinzelError) and not as_json and _playful.allowed(kernel.settings, err_console)
            _say_failure(err_console, exc, as_json=as_json, private=operation.private, playful=playful)
            raise typer.Exit(code=1) from exc
        except Exception as exc:
            if (told := sentence(exc, kernel)) is not None:  # a setting is wrong, not hz
                _say_failure(err_console, HeinzelError(told), as_json=as_json, private=operation.private, playful=False)
                raise typer.Exit(code=1) from exc
            if kernel.settings.log_level == "DEBUG":
                raise
            err_console.print(
                message(
                    "Unexpected error:",
                    f"{operation.name} failed: {broke(exc)}.\nThis is a bug. Rerun with HZ_LOG_LEVEL=DEBUG for the "
                    "traceback and report it with `hz system doctor --json`.",
                ),
                highlight=False,
            )
            raise typer.Exit(code=1) from exc
        if as_json:
            console.print(to_json(result), markup=False, highlight=False, soft_wrap=True)  # JSON escapes controls
        else:
            _present(console, operation, result, prologue, epilogue)
        if code := exit_code(operation, result):
            raise typer.Exit(code=code)

    run.__signature__ = inspect.Signature([*parameters, *aliases.values(), format_option, json_option])  # type: ignore[attr-defined]
    run.__doc__ = inspect.getdoc(operation.func)
    run.__name__ = operation.name
    return run


def _is_daemon(kernel: "_head_view.HeadKernel", module: str, operation: str) -> bool:
    """Whether this command is the background service at work: its tick, or a run of a job it started itself."""
    if module != "system.daemon":
        return False
    return operation == "tick" or (operation == "run-job" and handed_over(kernel.settings.state_dir / "daemon"))


def _say_failure(
    err_console: Console, exc: HeinzelError | OSError, *, as_json: bool, private: bool, playful: bool
) -> None:
    """An expected failure on stderr: `Error: ...`, or under `--json` one line of JSON (`error`, and `code`).

    The JSON is the body REST and the web stream answer for the same failure; an OSError has the code `os_error`.
    Non-ASCII is escaped, so no bidirectional or control character reaches a terminal raw.
    """
    if as_json:
        body = (
            error_body(exc, private=private)
            if isinstance(exc, HeinzelError)
            else {"error": os_words(exc), "code": "os_error"}
        )
        err_console.print(json.dumps(body, ensure_ascii=True), markup=False, highlight=False, soft_wrap=True)
        return
    if playful:
        err_console.print(_playful.glyph(), end=" ")
    said = str(exc) if isinstance(exc, HeinzelError) else os_words(exc)
    err_console.print(message("Error:", said), highlight=False, soft_wrap=True)


def _present(
    console: Console,
    operation: OperationLet,
    result: object,
    prologue: Callable[[object], None] | None,
    epilogue: Callable[[], None] | None,
) -> None:
    """Print a result as text, with the operation's renderer if it has one, between prologue and epilogue.

    A click has saved by now: when its answer cannot be put into words, it says so and prints the plain data.
    """
    if prologue is not None:
        read(operation, prologue, result)
    if operation.render is not None:
        rendered = read(operation, operation.render, result)
        # Bare text is content to copy or pipe as it is (a draft, a flowchart): the terminal wraps it, Rich must not
        # break its lines. Tables and groups are laid out for the terminal's width.
        soft_wrap = isinstance(rendered, Text) or getattr(rendered, "soft_wrap", False)
        if rendered is UNREADABLE:
            console.print("Saved. This is the answer:")
            show(console, result)
        else:
            console.print(TerminalSafe(rendered), soft_wrap=soft_wrap)
    else:
        show(console, result)
    if epilogue is not None:
        epilogue()


def _hidden(field: FieldInfo) -> bool:
    """Whether the operation's `Field(json_schema_extra={"hidden": True})` keeps this option out of `--help`."""
    extra: object = field.json_schema_extra
    return isinstance(extra, dict) and bool(cast("dict[str, object]", extra).get("hidden"))


def _fields(parameter: inspect.Parameter) -> list[FieldInfo]:
    if get_origin(parameter.annotation) is not Annotated:
        return []
    return [m for m in get_args(parameter.annotation)[1:] if isinstance(m, FieldInfo)]


def _fields_base(parameter: inspect.Parameter) -> Any:  # noqa: ANN401 - any annotation
    annotation = parameter.annotation
    return get_args(annotation)[0] if get_origin(annotation) is Annotated else annotation


def _positional(parameter: inspect.Parameter) -> bool:
    """Whether `Field(json_schema_extra={"positional": True})` makes this defaulted parameter an optional argument."""
    extras = [cast("object", field.json_schema_extra) for field in _fields(parameter)]
    return any(isinstance(extra, dict) and cast("dict[str, object]", extra).get("positional") for extra in extras)


def _alias(parameter: inspect.Parameter) -> inspect.Parameter:
    """The hidden `--NAME` option an optional argument keeps, so commands written before it was positional still run."""
    option = typer.Option(None, f"--{parameter.name.replace('_', '-')}", hidden=True)  # the default, not Annotated
    return inspect.Parameter(
        f"{parameter.name}_option",
        inspect.Parameter.KEYWORD_ONLY,
        default=option,
        annotation=_as_text(_fields_base(parameter)) | None,
    )


def _fold_aliases(
    kwargs: dict[str, Any], aliases: dict[str, inspect.Parameter], parameters: list[inspect.Parameter]
) -> None:
    """Fill each optional argument from its hidden option.

    Raises:
        typer.BadParameter: If both the argument and its option are given.
    """
    defaults = {parameter.name: parameter.default for parameter in parameters}
    for name, alias in aliases.items():
        value = kwargs.pop(alias.name, None)
        if value is None:
            continue
        if kwargs.get(name, defaults[name]) != defaults[name]:
            msg = f"Give the {name} once: as an argument or with --{name.replace('_', '-')}, not both."
            raise typer.BadParameter(msg)
        kwargs[name] = value


def _cli_parameter(parameter: inspect.Parameter) -> inspect.Parameter:
    annotation = parameter.annotation
    description, hidden = None, False
    if get_origin(annotation) is Annotated:
        annotation, *metadata = get_args(annotation)
        fields = [m for m in metadata if isinstance(m, FieldInfo)]
        description = next((m.description for m in fields), None)
        hidden = any(_hidden(m) for m in fields)
    parser = _json_parser(annotation) if _structured(annotation) else None
    if parser is not None:
        description = f"{description or ''} JSON, @FILE with it, or - for standard input.".strip()
    info = (
        typer.Argument(help=description, metavar=_metavar(annotation), parser=parser, hidden=hidden)
        if parameter.default is inspect.Parameter.empty
        else typer.Argument(help=description, metavar=_metavar(annotation), parser=parser, show_default=False)
        if _positional(parameter)
        else typer.Option(help=description, metavar=_metavar(annotation), parser=parser, hidden=hidden)
    )
    return parameter.replace(annotation=Annotated[_as_text(annotation), info], kind=inspect.Parameter.KEYWORD_ONLY)


TEMPORAL = cast(
    "tuple[type, ...]",
    (datetime, date, time, AwareDatetime, NaiveDatetime, PastDatetime, FutureDatetime, PastDate, FutureDate),
)
"""Pydantic's own are classes beside `datetime`, not below it, and only a new Typer reads them by itself."""
MAX_JSON_FILE = 256 * 1024
"""Bytes of JSON a parameter may take from a file or from standard input."""


def _structured(annotation: Any) -> bool:  # noqa: ANN401 - any public operation annotation
    if isinstance(annotation, type) and issubclass(annotation, BaseModel):
        return True
    origin = get_origin(annotation)
    if origin is dict:
        return True
    if origin is UnionType or origin is list:
        return any(_structured(part) for part in get_args(annotation))
    return False


def _json_parser(annotation: Any) -> Callable[[str], Any]:  # noqa: ANN401 - returns the operation's validated model
    adapter = TypeAdapter[Any](annotation)

    def parse(value: str) -> Any:  # noqa: ANN401 - generic public parameter model
        text = _from_file(value)
        try:
            return adapter.validate_json(text)
        except ValidationError:
            msg = "Expected JSON matching this operation's parameter schema"
            raise typer.BadParameter(msg) from None

    return parse


def _from_file(value: str) -> str | bytes:
    """The JSON itself, or what the file in `@FILE` or standard input (`-`) holds; neither can begin JSON.

    Raises:
        typer.BadParameter: If there is no such file, or it is too large.
    """
    if value != "-" and not value.startswith("@"):
        return value
    name = "Standard input" if value == "-" else value[1:]
    try:
        with contextlib.nullcontext(sys.stdin.buffer) if value == "-" else Path(name).expanduser().open("rb") as file:
            data = file.read(MAX_JSON_FILE + 1)
    except (OSError, RuntimeError) as exc:
        msg = f"{name} can't be read" + (f": {exc.strerror}" if isinstance(exc, OSError) and exc.strerror else "")
        raise typer.BadParameter(msg) from None
    if len(data) > MAX_JSON_FILE:
        msg = f"{name} is too large; {MAX_JSON_FILE // 1024} KiB is the limit"
        raise typer.BadParameter(msg)
    return data


def _as_text(annotation: Any) -> Any:  # noqa: ANN401 - any annotation
    """Temporal text and structured JSON use the same Pydantic types as the API and MCP heads."""
    if _structured(annotation):
        return str | None if type(None) in get_args(annotation) else str
    return _bare(annotation)


def _bare(annotation: Any) -> Any:  # noqa: ANN401 - any annotation
    """The type without what Pydantic knows beside it, dates and times as text; also inside `X | None` and `list[X]`.

    Not every Typer that hz runs with reads such a type there; the operation itself checks what was left out.
    """
    if get_origin(annotation) is Annotated:
        return _bare(get_args(annotation)[0])
    if get_origin(annotation) in {Union, UnionType}:  # before Python 3.14 `Annotated[…] | None` is the first of the two
        first, *others = map(_bare, get_args(annotation))
        for each in others:
            first |= each
        return first
    if get_origin(annotation) is list:
        return list[_bare(get_args(annotation)[0])]  # type: ignore[misc]
    return str if _temporal(annotation) else annotation


def _temporal(annotation: object) -> bool:
    """Whether it is a date or a time, or one of them stands in it."""
    if isinstance(annotation, type) and get_origin(annotation) is None:
        return issubclass(annotation, TEMPORAL)
    return get_origin(annotation) in {Annotated, Union, UnionType, list} and any(map(_temporal, get_args(annotation)))


def _metavar(annotation: Any) -> str | None:  # noqa: ANN401 - any annotation
    """`ISO-8601` for dates and times; Typer's default otherwise."""
    if _structured(annotation):
        return "JSON"
    if _temporal(annotation):
        return "ISO-8601"
    return None
