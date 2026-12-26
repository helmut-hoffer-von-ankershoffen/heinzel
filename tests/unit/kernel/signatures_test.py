"""Parameter signatures read what a call injects and never the result type (`heinzel.spec._signatures`, ADR 0174)."""

import functools
import inspect
import subprocess
import sys
import textwrap
from collections.abc import Callable
from pathlib import Path
from typing import Annotated, Any, cast

import pytest
from pydantic import Field

from heinzel.spec._signatures import annotation_texts, parameter_signature, whole_signature
from heinzel.testing import scaled

pytestmark = pytest.mark.unit


class Service:
    pass


class Result:
    pass


def operation(
    service: Service, limit: Annotated[int, Field(ge=1, description="How many.")] = 3, *, deep: bool = False
) -> Result:
    return Result()


def test_it_has_the_parameters_of_the_whole_signature_without_the_return_type() -> None:
    whole = inspect.signature(operation, eval_str=True)
    read = parameter_signature(operation)
    assert read.return_annotation is inspect.Signature.empty
    assert [(p.name, p.kind, p.default) for p in read.parameters.values()] == [
        (p.name, p.kind, p.default) for p in whole.parameters.values()
    ]
    assert read.parameters["service"].annotation is Service
    assert read.parameters["deep"].annotation is bool
    limit = read.parameters["limit"].annotation
    assert limit.__origin__ is int
    assert limit.__metadata__[0].description == "How many."
    assert parameter_signature(operation) is read  # read once, like Python keeps evaluated annotations


def test_closures_strings_and_unannotated_parameters_resolve_like_eval_str() -> None:
    def outer() -> object:
        local = Service

        def inner(first: local, second: "Service", third, *rest: int, **named: str) -> "Missing":  # type: ignore[valid-type, name-defined, no-untyped-def]  # noqa: F821
            return first, second, third, rest, named

        return inner

    inner = cast("Callable[..., Any]", outer())
    read = parameter_signature(inner)
    assert read.parameters["first"].annotation is Service
    assert read.parameters["second"].annotation is Service
    assert read.parameters["third"].annotation is inspect.Parameter.empty
    assert read.parameters["rest"].annotation is int
    assert read.parameters["named"].annotation is str
    with pytest.raises(NameError):
        inspect.signature(inner, eval_str=True)  # the whole signature names a type that does not exist


@pytest.mark.parametrize(
    "target",
    [Service, functools.partial(operation, Service()), Service().__repr__, functools.wraps(operation)(lambda *a: a)],
    ids=["class", "partial", "bound", "wrapped"],
)
def test_anything_but_a_plain_function_is_read_whole(target: Callable[..., Any]) -> None:
    whole = inspect.signature(target, eval_str=True)
    assert parameter_signature(target) == whole.replace(return_annotation=inspect.Signature.empty)


def test_a_function_whose_annotations_python_already_read_gives_the_same_types() -> None:
    def fresh(service: Service) -> Result:
        return Result()

    assert fresh.__annotations__["service"] is Service
    assert annotation_texts(fresh) == {"service": "Service", "return": "Result"}
    assert parameter_signature(fresh).parameters["service"].annotation is Service


def test_an_unreadable_annotation_falls_back_to_the_whole_signature() -> None:
    def broken(value: "Service[") -> None:  # type: ignore[valid-type]  # noqa: F722
        return None

    with pytest.raises(SyntaxError):
        parameter_signature(broken)


def test_the_return_type_s_lazy_import_stays_unresolved(tmp_path: Path) -> None:
    package = tmp_path / "probe_pkg"
    package.mkdir()
    (package / "__init__.py").write_text("")
    (package / "results.py").write_text("class Result: ...\n")
    (package / "services.py").write_text("class Service: ...\n")
    (package / "ops.py").write_text(
        textwrap.dedent(
            """\
            __lazy_modules__ = ["probe_pkg.results", "probe_pkg.services"]
            from probe_pkg.results import Result
            from probe_pkg.services import Service


            def operation(service: Service) -> Result:
                return Result()
            """
        )
    )
    code = (
        "import sys\n"
        f"sys.path.insert(0, {str(tmp_path)!r})\n"
        "from heinzel.spec._signatures import parameter_signature\n"
        "import probe_pkg.ops as ops\n"
        "parameters = parameter_signature(ops.operation).parameters\n"
        "assert parameters['service'].annotation.__name__ == 'Service'\n"
        "print(sorted(m for m in sys.modules if m.startswith('probe_pkg')))\n"
    )
    result = subprocess.run(
        [sys.executable, "-I", "-c", code], capture_output=True, text=True, check=False, timeout=scaled(60)
    )
    assert result.returncode == 0, result.stderr[-2000:]
    assert result.stdout.split() == ["['probe_pkg',", "'probe_pkg.ops',", "'probe_pkg.services']"]


def test_the_whole_signature_is_read_once_and_is_what_python_reads() -> None:
    known = whole_signature(operation)
    assert known == inspect.signature(operation, eval_str=True)
    assert known.return_annotation is Result
    assert whole_signature(operation) is known


def test_the_whole_signature_of_a_wrapper_is_that_of_what_it_wraps() -> None:
    @functools.wraps(operation)
    def wrapper(*args: Any, **kwargs: Any) -> Any:
        return operation(*args, **kwargs)

    assert whole_signature(wrapper) == inspect.signature(wrapper, eval_str=True) == whole_signature(operation)
    assert whole_signature(functools.partial(operation, deep=True)).parameters["deep"].default is True
