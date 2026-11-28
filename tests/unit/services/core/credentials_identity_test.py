"""Credentials keep their kernel path, class homes and seams after moving to services (K4c, ADR 0030).

The service reaches values only through the `CredentialBackend` storage port, with the same authority as before: the
keychain backend stays in `system.credential`, and neither the kernel nor services nor spec may import keyring.
"""

import ast
import pickle
import tomllib
from pathlib import Path

import pytest

import heinzel.kernel
from heinzel.kernel import _credentials as published
from heinzel.services.core import _credentials as service
from heinzel.services.core import _environment
from heinzel.spec._basic_lets import CredentialLet

pytestmark = pytest.mark.unit

MODULE = "heinzel.kernel._credentials"
ROOT = Path(__file__).resolve().parents[4]


def test_the_historical_path_is_the_service_module():
    assert published is service
    for name in ("Credentials", "CredentialBackend", "EnvironmentBackend", "DeclaredCredential"):
        assert getattr(heinzel.kernel, name) is getattr(service, name), name
    assert service.subprocess_environment is _environment.subprocess_environment
    assert service.CredentialLet is heinzel.kernel.CredentialLet


@pytest.mark.parametrize(
    "name", ["Credentials", "CredentialBackend", "EnvironmentBackend", "DeclaredCredential", "environment_variable"]
)
def test_moved_definitions_keep_their_published_module_and_pickle_path(name):
    value = getattr(published, name)
    assert (value.__module__, value.__qualname__) == (MODULE, name)
    reference = f"c{MODULE}\n{name}\np0\n.".encode()
    assert pickle.dumps(value, protocol=0) == reference
    assert pickle.loads(reference) is value  # noqa: S301 - fixed reference in test


def test_no_keychain_client_is_reachable_from_the_kernel_layers():
    contracts = tomllib.loads((ROOT / "pyproject.toml").read_text())["tool"]["importlinter"]["contracts"]
    keyring = [contract for contract in contracts if contract.get("forbidden_modules") == ["keyring"]]
    assert len(keyring) == 1
    assert {"heinzel.kernel", "heinzel.services", "heinzel.spec"} <= set(keyring[0]["source_modules"])
    tree = ast.parse(Path(service.__file__).read_text())
    imported = {alias.name for node in ast.walk(tree) if isinstance(node, ast.Import) for alias in node.names} | {
        node.module or "" for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)
    }
    assert not any(name.split(".")[0] == "keyring" for name in imported)


class _Memory:
    name = "memory"

    def __init__(self) -> None:
        self.values: dict[tuple[str, str], str] = {}

    def get(self, service: str, name: str) -> str | None:
        return self.values.get((service, name))

    def set(self, service: str, name: str, value: str) -> None:
        self.values[service, name] = value

    def delete(self, service: str, name: str) -> bool:
        return self.values.pop((service, name), None) is not None


def test_only_declared_lets_reach_the_storage_port():
    declared = CredentialLet(name="token", purpose="fixture")
    stranger = CredentialLet(name="token", purpose="fixture")
    backend = _Memory()
    credentials = published.Credentials(backend, [("example", declared)])
    credentials.set(declared, "secret")
    assert backend.values == {("example", "token"): "secret"}
    assert credentials.require(declared) == "secret"
    with pytest.raises(heinzel.kernel.HeinzelError, match="not declared") as refused:
        credentials.get(stranger)
    assert "secret" not in str(refused.value)


def test_the_environment_backend_still_refuses_writes(monkeypatch):
    monkeypatch.setenv("HZ_CREDENTIAL_EXAMPLE_TOKEN", "from-env")
    backend = published.EnvironmentBackend()
    assert backend.get("example", "token") == "from-env"
    with pytest.raises(heinzel.kernel.HeinzelError, match="HZ_CREDENTIAL_EXAMPLE_TOKEN") as refused:
        backend.set("example", "token", "new-secret")
    assert "new-secret" not in str(refused.value)


def test_a_patched_prefix_at_the_historical_path_reaches_the_variable_names(monkeypatch):
    monkeypatch.setattr(published, "ENVIRONMENT_PREFIX", "FIXTURE_")
    assert service.environment_variable("a", "b") == "FIXTURE_A_B"
    monkeypatch.undo()
    assert service.environment_variable("a", "b") == "HZ_CREDENTIAL_A_B"
