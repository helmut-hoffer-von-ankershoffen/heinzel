"""In-process parity across the CLI, MCP, REST and authenticated web heads."""

from typing import TYPE_CHECKING, Annotated

import anyio
import pytest
from fastapi.testclient import TestClient
from mcp import Client
from pydantic import BaseModel, Field

from heinzel import Check, Exposure, HeinzelError, Module, ModuleRecord, Status
from heinzel.heads import api, mcp
from heinzel.kernel import Kernel, Origin
from heinzel.ports import ProcessRunner
from heinzel.testing import ScriptedProcessRunner, scaled
from heinzel.testing.heads import HEADS, FakeKernel, OperationNotExposedError, RealKernelFixture, operate

if TYPE_CHECKING:
    from heinzel.kernel._head_view import HeadKernel

pytestmark = pytest.mark.integration
ORIGIN = Origin("heinzel-test", "9.9.9", builtin=False)


class Greeting(BaseModel):
    text: str


def example() -> Module:
    module = Module("example", "An example.")

    @module.operation(exposure=Exposure.READ_ONLY)
    def greet(name: Annotated[str, Field(description="Who to greet.", min_length=1)] = "world") -> Greeting:
        """Greet someone."""
        return Greeting(text=f"Hello, {name}!")

    @module.operation(read_only=False)
    def fail() -> None:
        """Always fail."""
        msg = "this went wrong"
        raise HeinzelError(msg)

    @module.operation(heads={"cli"})
    def wizard() -> None:
        """Interactive only."""

    module.health(lambda: [Check(name="db", status=Status.DOWN, detail="unreachable")])
    return module


@pytest.fixture
def kernel(make_kernel):
    return make_kernel(builtins=True, example=example())


@pytest.mark.parametrize("head", HEADS)
@pytest.mark.parametrize("arguments", [{}, {"name": "Ada"}], ids=["default", "explicit"])
def test_typed_result_across_real_heads(settings, head, arguments, monkeypatch):
    real = RealKernelFixture(settings=settings, records=[ModuleRecord("example", example(), ORIGIN)])
    monkeypatch.setattr(Kernel, "__init__", lambda *a, **kw: pytest.fail("Concrete Kernel construction"))
    kernel = FakeKernel(settings=settings, records=[ModuleRecord("example", example(), ORIGIN)])
    expected = {"text": f"Hello, {arguments.get('name', 'world')}!"}
    result = operate(head, kernel, "example.greet", **arguments)
    assert result.status == (200 if head in {"api", "web"} else 0), result.detail
    assert result.error_kind is None, result.detail
    assert result.payload == expected
    assert result == operate(head, real, "example.greet", **arguments)


def test_web_fake_never_constructs_real_installation(settings, monkeypatch):
    from heinzel.kernel import Installation

    monkeypatch.setattr(Installation, "__init__", lambda *a, **kw: pytest.fail("Real installation construction"))
    kernel = FakeKernel(settings=settings, records=[ModuleRecord("example", example(), ORIGIN)])
    result = operate("web", kernel, "example.greet")
    assert result.error_kind is None, result.detail
    assert result.payload == {"text": "Hello, world!"}


@pytest.mark.parametrize("head", HEADS)
def test_declared_process_fake_is_used_by_every_head(settings, make_kernel, head):
    module = Module("probe", "An isolated process call.")

    @module.operation
    def echo(runner: ProcessRunner, text: str, upper: bool = False) -> Greeting:
        """Call an injected process runner and return the scripted text."""
        result = runner.run(("synthetic-probe", text.upper() if upper else text), timeout=scaled(1))
        return Greeting(text=result.stdout)

    fake_runner, real_runner = [
        ScriptedProcessRunner().on("synthetic-probe", "ADA", stdout="fixture response") for _ in range(2)
    ]
    fake = FakeKernel(
        settings=settings, records=[ModuleRecord("probe", module, ORIGIN)], services={ProcessRunner: fake_runner}
    )
    real = make_kernel(builtins=True, probe=module)
    real.bind(ProcessRunner, real_runner)
    outcomes = []
    for kernel, runner in ((fake, fake_runner), (real, real_runner)):
        result = operate(head, kernel, "probe.echo", text="Ada", upper=True)
        assert result.status == (200 if head in {"api", "web"} else 0), result.detail
        assert result.error_kind is None, result.detail
        assert runner.calls == [("synthetic-probe", "ADA")]
        outcomes.append(result.payload)
    assert outcomes == [{"text": "fixture response"}] * 2


@pytest.mark.parametrize("head", HEADS[1:])
def test_harness_refuses_operations_absent_from_the_head(settings, head):
    kernel = FakeKernel(settings=settings, records=[ModuleRecord("example", example(), ORIGIN)])
    with pytest.raises(OperationNotExposedError, match=r"example\.wizard"):
        operate(head, kernel, "example.wizard")


def test_mcp_tools(kernel):
    async def scenario() -> None:
        async with Client(mcp.build(kernel)) as client:
            tools = {tool.name: tool for tool in (await client.list_tools()).tools}
            assert {"example_greet", "example_fail", "system_doctor", "system_config_get"} <= set(tools)
            assert "example_wizard" not in tools
            assert "system_plugin_new" not in tools
            greet = tools["example_greet"]
            assert greet.input_schema["properties"]["name"]["description"] == "Who to greet."
            assert greet.annotations is not None
            assert greet.annotations.read_only_hint is True

            result = await client.call_tool("example_greet", {"name": "Ada"})
            assert not result.is_error
            assert result.structured_content == {"text": "Hello, Ada!"}

            failed = await client.call_tool("example_fail", {})
            assert failed.is_error
            assert "this went wrong" in failed.content[0].text  # type: ignore[union-attr]

            invalid = await client.call_tool("example_greet", {"name": ""})
            assert invalid.is_error

    anyio.run(scenario)


def test_rest_operation_results_and_errors(kernel):
    greeted = operate("api", kernel, "example.greet", name="Ada")
    assert (greeted.status, greeted.error_kind, greeted.payload) == (200, None, {"text": "Hello, Ada!"})
    invalid = operate("api", kernel, "example.greet", name="")
    assert (invalid.status, invalid.error_kind) == (400, "api")
    assert "Invalid arguments for greet" in invalid.payload["error"]
    failed = operate("api", kernel, "example.fail")
    assert (failed.status, failed.error_kind, failed.payload) == (400, "api", {"error": "this went wrong"})


def test_rest_endpoints(kernel):
    client = TestClient(api.build(kernel), base_url="http://localhost")
    assert client.get("/example/fail").status_code == 405  # state-changing operations are POST

    assert client.get("/system/doctor").status_code == 403  # closed without a credential (ADR 0176)
    private = TestClient(api.build(kernel, token="t"), base_url="http://localhost")
    doctor = private.get("/system/doctor", headers={"Authorization": "Bearer t"})
    assert doctor.status_code == 503  # the example module's check is down
    assert doctor.json()["status"] == "down"

    paths = client.get("/openapi.json").json()["paths"]
    assert "/example/wizard" not in paths
    assert paths["/example/greet"]["get"]["summary"] == "Greet someone."


def test_structural_fake_has_no_kernel_inheritance(settings):
    kernel: HeadKernel = FakeKernel(settings=settings)
    assert not isinstance(kernel, Kernel)
    assert not hasattr(kernel, "_inject")


@pytest.mark.parametrize(
    "case",
    [
        ("example.fail", {}, "this went wrong"),
        ("example.greet", {"name": ""}, "Invalid arguments"),
    ],
)
def test_structural_fake_preserves_transport_errors(settings, hz_head, case, monkeypatch):
    operation, arguments, detail = case
    real = RealKernelFixture(settings=settings, records=[ModuleRecord("example", example(), ORIGIN)])
    monkeypatch.setattr(Kernel, "__init__", lambda *a, **kw: pytest.fail("Concrete Kernel construction"))
    kernel = FakeKernel(settings=settings, records=[ModuleRecord("example", example(), ORIGIN)])
    result = hz_head(kernel, operation, **arguments)
    assert result == hz_head(real, operation, **arguments)
    assert result.error_kind is not None
    assert result.status != 0
    if operation == "example.greet" and result.error_kind == "mcp":
        assert "validation error" in result.detail
        assert "string_too_short" in result.detail
    else:
        assert detail in result.detail


@pytest.mark.parametrize("authorized", [True, False])
def test_private_transport_outcomes_match(settings, hz_head, authorized):
    from dataclasses import replace

    from heinzel.kernel import CurrentUser, Principal
    from heinzel.kernel._identity import LOCAL_PERMISSIONS, CallIdentity

    class FixtureUser(CurrentUser):
        def owner(self):
            return Principal("u-" + "0" * 32)

        def context(self):
            identity = CallIdentity(self.owner(), "cli", "local", "hz-local", LOCAL_PERMISSIONS)
            return identity if authorized else replace(identity, permissions=frozenset())

    module = Module("private", "Private fixture.")
    calls = []

    @module.operation(private=True)
    def secret() -> Greeting:
        """Read the authenticated fixture secret."""
        calls.append("secret")
        return Greeting(text="allowed")

    # The public API deliberately hides private operations. This public fixture
    # delegates to the same private invocation, exercising its error envelope too.
    from heinzel.kernel._lets import OperationLet

    private_operation = next(item for item in module.lets if isinstance(item, OperationLet))

    @module.operation
    def probe() -> Greeting:
        """Exercise the private invocation through each transport's public envelope."""
        return kernel.invoke(private_operation)

    outcomes = []
    for fixture in (FakeKernel, RealKernelFixture):
        user = FixtureUser(settings.state_dir / "unused-identity")
        kernel = fixture(
            settings=settings, records=[ModuleRecord("private", module, ORIGIN)], services={CurrentUser: user}
        )
        outcomes.append(hz_head(kernel, "private.probe"))
    assert outcomes[0] == outcomes[1]
    if authorized:
        assert outcomes[0].payload == {"text": "allowed"}
        assert outcomes[0].error_kind is None
        assert calls == ["secret", "secret"]
    else:
        assert outcomes[0].error_kind is not None
        assert "does not permit" in outcomes[0].detail
        assert calls == []
