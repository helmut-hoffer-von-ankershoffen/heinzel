import inspect
from typing import Annotated, get_args

import pytest
import typer
from pydantic import BaseModel, ConfigDict, Field
from rich.console import Console
from typer.testing import CliRunner

from heinzel import Kernel, Module, OperationLet
from heinzel.heads.cli._command import _cli_parameter, command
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
