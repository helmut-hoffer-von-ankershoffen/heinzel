import inspect
import io
from datetime import date
from typing import Annotated, Any, get_args, get_origin

import pytest
import typer
from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    FutureDate,
    FutureDatetime,
    NaiveDatetime,
    PastDate,
    PastDatetime,
)
from rich.console import Console
from typer.testing import CliRunner

from heinzel import Kernel, Module, OperationLet
from heinzel.heads.cli._command import MAX_JSON_FILE, _cli_parameter, command
from heinzel.heads.cli._progress import ConsoleProgress

pytestmark = pytest.mark.unit


def _parameter(annotation, default=inspect.Parameter.empty):
    return inspect.Parameter("p", inspect.Parameter.POSITIONAL_OR_KEYWORD, annotation=annotation, default=default)


def test_required_parameters_become_arguments_with_field_description():
    converted = _cli_parameter(_parameter(Annotated[str, Field(description="Who.")]))
    base, info = get_args(converted.annotation)
    assert base is str
    assert isinstance(info, typer.models.ArgumentInfo)
    assert info.help == "Who."


def test_parameters_with_defaults_become_options():
    converted = _cli_parameter(_parameter(int, default=3))
    _, info = get_args(converted.annotation)
    assert isinstance(info, typer.models.OptionInfo)
    assert converted.default == 3


class Look(BaseModel):
    model_config = ConfigDict(extra="forbid")
    hat: str


@pytest.mark.parametrize(
    ("annotation", "value", "expected"),
    [
        (Look, '{"hat":"blue"}', Look(hat="blue")),
        (Look | None, "null", None),
        (dict[str, int], '{"one":1}', {"one": 1}),
        (list[Look], '[{"hat":"teal"}]', [Look(hat="teal")]),
    ],
)
def test_structured_parameters_accept_typed_json_without_changing_api_models(annotation, value, expected):
    converted = _cli_parameter(_parameter(annotation, default=None))
    base, info = get_args(converted.annotation)
    assert base in (str, str | None)
    assert info.metavar == "JSON"
    assert info.parser(value) == expected


@pytest.mark.parametrize("value", ['{"unknown":"private-input"}', '{"hat":', '"private-input"'])
def test_bad_structured_json_refuses_without_echoing_private_input(value):
    _, info = get_args(_cli_parameter(_parameter(Look)).annotation)
    with pytest.raises(typer.BadParameter, match="Expected JSON matching") as failure:
        info.parser(value)
    assert "private-input" not in str(failure.value)


def _look() -> Any:
    _, info = get_args(_cli_parameter(_parameter(Look)).annotation)
    return info.parser


def test_structured_json_may_stand_in_a_file_or_come_from_standard_input(tmp_path, monkeypatch):
    file = tmp_path / "look.json"
    file.write_text('{"hat":"blue"}')
    assert _look()(f"@{file}") == Look(hat="blue")
    monkeypatch.setattr("sys.stdin", io.TextIOWrapper(io.BytesIO(b'{"hat":"teal"}')))
    assert _look()("-") == Look(hat="teal")


def test_a_file_that_is_missing_too_large_or_no_json_is_refused_without_its_words(tmp_path):
    with pytest.raises(typer.BadParameter, match="can't be read"):
        _look()(f"@{tmp_path / 'none.json'}")
    with pytest.raises(typer.BadParameter, match="can't be read"):
        _look()(f"@{tmp_path}")
    file = tmp_path / "look.json"
    file.write_text('{"hat":"' + "a" * MAX_JSON_FILE + '"}')
    with pytest.raises(typer.BadParameter, match="too large; 256 KiB is the limit"):
        _look()(f"@{file}")
    file.write_text('{"unknown":"private-input"}')
    with pytest.raises(typer.BadParameter, match="Expected JSON matching") as failure:
        _look()(f"@{file}")
    assert "private-input" not in str(failure.value)


Named = Annotated[str, Field(pattern="^hz-[a-z]+$")]
Day = Annotated[date, Field(description="A day.")]


@pytest.mark.parametrize(
    ("annotation", "bare"),
    [
        (Named | None, str | None),
        (list[Named], list[str]),
        (list[Named] | None, list[str] | None),
        (Named, str),
        (Day | None, str | None),
        (list[Day] | None, list[str] | None),
    ],
    ids=["or none", "list", "list or none", "alone", "a day", "days"],
)
def test_what_pydantic_knows_beside_a_type_stays_out_of_the_command(annotation, bare):
    """Typer 0.27, which plugins may still have locked, ends at such a type inside `X | None`."""
    given = inspect.Parameter("name", inspect.Parameter.KEYWORD_ONLY, default=None, annotation=annotation)
    assert get_args(_cli_parameter(given).annotation)[0] == bare


def test_a_pattern_beside_a_type_still_counts(make_kernel):
    def find(name: Named | None = None) -> str:
        """Find one."""
        return f"found {name}"

    kernel = make_kernel(x=Module("x", "x"))
    found = OperationLet(name="find", func=find, summary="Find.")
    app = typer.Typer()
    app.command()(command(kernel, found, Console(), Console(), ConsoleProgress(Console())))
    assert CliRunner().invoke(app, ["--name", "hz-larch"]).exit_code == 0
    assert CliRunner().invoke(app, ["--name", "larch"]).exit_code != 0


def test_days_given_as_words_reach_the_operation_as_days(make_kernel):
    seen = []

    def leave_out(days: Annotated[list[date] | None, Field(description="Days.")] = None) -> str:
        """Leave out."""
        seen.append(days)
        return "ok"

    kernel = make_kernel(x=Module("x", "x"))
    let = OperationLet(name="leave", func=leave_out, summary="Leave out.")
    app = typer.Typer()
    app.command()(command(kernel, let, Console(), Console(), ConsoleProgress(Console())))
    result = CliRunner().invoke(app, ["--days", "2027-02-02", "--days", "2027-02-03"])
    assert (result.exit_code, seen) == (0, [[date(2027, 2, 2), date(2027, 2, 3)]])
    assert CliRunner().invoke(app, ["--days", "soon"]).exit_code != 0
    assert len(seen) == 1


def test_repeated_primitive_lists_keep_their_native_cli_shape():
    base, info = get_args(_cli_parameter(_parameter(list[str], default=None)).annotation)
    assert base == list[str]
    assert info.parser is None


def test_command_hides_injected_parameters_and_adds_json(make_kernel):
    def operation(name: str, kernel: Kernel) -> str:
        """Do it."""
        return name

    kernel = make_kernel(x=Module("x", "x"))
    operation_let = OperationLet(name="op", func=operation, summary="Do it.")
    run = command(kernel, operation_let, Console(), Console(), ConsoleProgress(Console()))
    assert list(inspect.signature(run).parameters) == ["name", "output_format", "json_output"]
    assert run.__doc__ == "Do it."


def _search_app(make_kernel):
    seen = []

    def search(text: Annotated[str, Field(description="Words.", json_schema_extra={"positional": True})] = "") -> str:
        """Search."""
        seen.append(text)
        return text

    kernel = make_kernel(x=Module("x", "x"))
    run = command(
        kernel,
        OperationLet(name="search", func=search, summary="Search."),
        Console(),
        Console(),
        ConsoleProgress(Console()),
    )
    app = typer.Typer()
    app.command()(run)
    return app, seen


@pytest.mark.parametrize(("argv", "query"), [(["acme"], "acme"), (["--text", "acme"], "acme"), ([], "")])
def test_a_positional_query_keeps_its_hidden_option_alias(make_kernel, argv, query):
    """c2s.5: `hz system plugin search acme` works, and `--text acme` from older hints still does."""
    app, seen = _search_app(make_kernel)
    result = CliRunner().invoke(app, argv)
    assert result.exit_code == 0, result.output
    assert seen == [query]


def test_a_positional_query_and_its_alias_together_are_refused(make_kernel):
    app, seen = _search_app(make_kernel)
    result = CliRunner().invoke(app, ["acme", "--text", "other"])
    assert result.exit_code != 0
    assert seen == []


def test_the_alias_stays_out_of_help(make_kernel):
    app, _ = _search_app(make_kernel)
    shown = CliRunner().invoke(app, ["--help"]).output
    assert "--text" not in shown
    assert "[text]" in shown


@pytest.mark.parametrize("each", [AwareDatetime, NaiveDatetime, PastDatetime, FutureDatetime, PastDate, FutureDate])
def test_the_times_of_pydantic_reach_typer_as_text(each):
    """An older Typer, as in a plugin's environment, ended every command with "Type not yet supported"."""
    for annotation, bare in (
        (each, str),
        (each | None, str | None),
        (Annotated[each, Field(description="When.")], str),
    ):
        converted = _cli_parameter(_parameter(annotation, default=None))
        kind, option = get_args(converted.annotation)
        assert kind == bare
        assert option.metavar == "ISO-8601"


def test_no_command_of_hz_leaves_a_type_of_pydantic_to_typer(make_kernel):
    def of_pydantic(annotation):
        parts = get_args(annotation)
        return any(map(of_pydantic, parts)) if parts else getattr(annotation, "__module__", "").startswith("pydantic")

    kernel, console, seen, left = make_kernel(builtins=True), Console(file=io.StringIO()), 0, []
    for record, operation in kernel.lets(OperationLet):
        if operation.heads is not None and "cli" not in operation.heads:
            continue
        shown = command(kernel, operation, console, console, ConsoleProgress(console))
        for parameter in inspect.signature(shown).parameters.values():
            seen += 1
            if get_origin(parameter.annotation) is Annotated and of_pydantic(get_args(parameter.annotation)[0]):
                left.append((record.qualname, operation.name, parameter.name))
    assert seen > 500
    assert not left
