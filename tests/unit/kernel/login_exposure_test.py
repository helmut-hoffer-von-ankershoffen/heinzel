"""Without a login an operation runs only when it declares itself an open read (bfd7): the default is closed."""

from types import SimpleNamespace

import pytest

from heinzel import Exposure, Module
from heinzel.kernel import _exposure
from heinzel.kernel._lets import OperationLet

pytestmark = pytest.mark.unit


def _operation(module: Module) -> OperationLet:
    return next(let for let in module.lets if isinstance(let, OperationLet))


def test_an_operation_that_declares_nothing_is_closed_even_though_it_reads():
    module = Module("notes", "Test-only operations.")

    @module.operation
    def peek() -> str:
        """Read something."""
        return "peeked"

    operation = _operation(module)
    assert operation.read_only is True
    assert operation.exposure is Exposure.CLOSED
    assert _exposure.without_login(operation) is Exposure.CLOSED


def test_a_declared_read_is_open():
    module = Module("notes", "Test-only operations.")

    @module.operation(exposure=Exposure.READ_ONLY)
    def peek() -> str:
        """Read something."""
        return "peeked"

    assert _exposure.without_login(_operation(module)) is Exposure.READ_ONLY


@pytest.mark.parametrize("options", [{"read_only": False}, {"private": True}])
def test_only_a_read_that_is_not_private_may_open_itself(options):
    module = Module("notes", "Test-only operations.")
    with pytest.raises(ValueError, match="without a login"):

        @module.operation(exposure=Exposure.READ_ONLY, **options)
        def touch() -> str:
            """Change something."""
            return "touched"


def test_the_exposure_is_typed():
    module = Module("notes", "Test-only operations.")
    with pytest.raises(TypeError, match="use an Exposure"):

        @module.operation(exposure="read-only")  # type: ignore[arg-type]
        def peek() -> str:
            """Read something."""
            return "peeked"


@pytest.mark.parametrize(
    "operation",
    [
        SimpleNamespace(read_only=True, private=False),  # an operation of a release without the declaration
        SimpleNamespace(read_only=1, private=False, exposure=Exposure.READ_ONLY),  # truthy is not a read
        SimpleNamespace(read_only=True, exposure=Exposure.READ_ONLY),  # private unknown
        SimpleNamespace(read_only=False, private=False, exposure=Exposure.READ_ONLY),
        SimpleNamespace(read_only=True, private=True, exposure=Exposure.READ_ONLY),
        SimpleNamespace(read_only=True, private=False, exposure="open"),
        object(),
    ],
)
def test_anything_short_of_a_declared_open_read_stays_closed(operation):
    assert _exposure.without_login(operation) is Exposure.CLOSED
