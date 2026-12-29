"""The command tree reads what a parameter takes from every Typer hz accepts: 0.31 renamed `is_list`."""

from types import SimpleNamespace

import pytest
from typer import _coercion

from heinzel.heads.cli import _discovery

pytestmark = pytest.mark.unit


def _descriptor(annotation: object, **shape: bool) -> SimpleNamespace:
    info = SimpleNamespace(parser=None)
    plain = {"choices": None, "is_path": False, "is_file": False, "is_ranged": False, "is_tuple": False}
    return SimpleNamespace(annotation=annotation, parameter_info=info, **plain | shape)


@pytest.fixture(autouse=True)
def _items(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(_coercion, "resolve_type_descriptor", lambda item, _: _descriptor(item, is_variadic=False))


@pytest.mark.parametrize(
    ("annotation", "shape", "name"),
    [
        (list[int], {"is_list": True}, "int"),  # up to Typer 0.30
        (list[int], {"is_variadic": True}, "int"),  # from Typer 0.31 on
        (set[bool], {"is_variadic": True}, "boolean"),
        (tuple[int, ...], {"is_variadic": True, "is_tuple": True}, "int"),
        (tuple[int, str], {"is_variadic": False, "is_tuple": True}, "<int str>"),
        (tuple[int, str], {"is_list": False, "is_tuple": True}, "<int str>"),
        (str, {"is_variadic": False}, "str"),
    ],
)
def test_the_type_of_a_parameter_has_its_name_in_old_and_new_typer(annotation, shape, name) -> None:
    assert _discovery._descriptor_metadata(_descriptor(annotation, **shape)) == (name, None)
