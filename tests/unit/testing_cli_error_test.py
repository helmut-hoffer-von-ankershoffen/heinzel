"""`heinzel.testing.cli_error_message`: one way for plugin tests to read a failed command, text or `--json` (aj7c)."""

import json
from types import SimpleNamespace

import pytest
from typer.testing import CliRunner

from heinzel import HeinzelError, Module, NotSupportedError
from heinzel.heads.cli import build
from heinzel.testing import Result, cli_error_message

pytestmark = pytest.mark.unit


def _app(make_kernel):
    failing = Module("failing", "f")

    @failing.operation
    def refuse(kind: str = "heinzel") -> int:
        """Refuse, or answer 1 when `kind` is `fine`."""
        if kind == "fine":
            return 1
        if kind == "unsupported":
            capability, why = "code-host", "the API has no attachments"
            raise NotSupportedError(capability, "attach_file", why)
        msg = "gh is missing; install it, then run `gh auth login`"
        raise HeinzelError(msg)

    return build(make_kernel(builtins=True, failing=failing))


@pytest.mark.parametrize("as_json", [False, True])
def test_a_failed_command_reads_the_same_as_text_and_as_json(make_kernel, as_json):
    app = _app(make_kernel)
    flags = ["--json"] if as_json else []
    result = CliRunner().invoke(app, ["failing", "refuse", *flags])
    assert cli_error_message(result) == "gh is missing; install it, then run `gh auth login`"
    unsupported = CliRunner().invoke(app, ["failing", "refuse", "--kind", "unsupported", *flags])
    assert cli_error_message(unsupported) == "This code-host connector can't attach file: the API has no attachments."
    assert cli_error_message(CliRunner().invoke(app, ["failing", "refuse", "--kind", "fine", *flags])) is None


def test_it_reads_the_hz_fixture_result_and_any_failure_shape():
    assert cli_error_message(Result(exit_code=0, output='{"error": "a result field, not a failure"}')) is None
    assert cli_error_message(Result(exit_code=1, output=json.dumps({"error": "x", "code": "os_error"}))) == "x"
    assert cli_error_message(Result(exit_code=1, output="▀ Error: no such thing\n")) == "no such thing"
    assert cli_error_message(Result(exit_code=2, output="Usage: hz [OPTIONS]\n")) == "Usage: hz [OPTIONS]"
    assert cli_error_message(SimpleNamespace(exit_code=1, output='{"checks": []}')) == '{"checks": []}'
    assert cli_error_message(Result(exit_code=1, output="Unexpected error: x\nError: inside")) == (
        "Unexpected error: x\nError: inside"
    )
