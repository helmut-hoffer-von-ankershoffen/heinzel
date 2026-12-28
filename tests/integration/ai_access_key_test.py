"""The Model API key typed in the web app goes only to the credentials store, never back out (owner 2026-11-08).

It travels in the paired web app's strict JSON body, is kept in the credential backend, is never in a response, a log
record, a configuration file or the OpenAPI document as a value, and can be replaced and removed.
"""

import logging

import pytest
from fastapi.testclient import TestClient

from heinzel import CredentialLet, Credentials, HeinzelError, ModelOffer, Module
from heinzel.heads import api
from heinzel.modules.ai import access
from heinzel.testing import MemoryBackend

pytestmark = pytest.mark.integration

SECRET = "fixture-model-api-key"  # made up and low-entropy, never a real key
HEADERS = {"Authorization": "Bearer fixture-session"}


@pytest.fixture
def web(make_kernel):
    kernel = make_kernel(builtins=True)
    backend = MemoryBackend()
    kernel.bind(Credentials, Credentials(backend, [(r.qualname, let) for r, let in kernel.lets(CredentialLet)]))
    client = TestClient(api.build(kernel, head="web", token="fixture-session"), base_url="http://localhost")
    return client, backend


def test_a_typed_key_is_kept_masked_replaced_and_removed_and_never_leaves(web, caplog, tmp_path):
    client, backend = web
    with caplog.at_level(logging.DEBUG):
        assert client.get("/ai/access/key", headers=HEADERS).json() == {"stored": False}
        stored = client.post("/ai/access/set-key", headers=HEADERS, json={"value": SECRET})
        assert stored.status_code == 200, stored.text
        assert stored.json() == {"stored": True}
        assert backend.get("ai.access", "api-key") == SECRET
        assert client.get("/ai/access/key", headers=HEADERS).json() == {"stored": True}
        listing = client.get("/ai/access/list", headers=HEADERS).text
        replaced = client.post("/ai/access/set-key", headers=HEADERS, json={"value": SECRET + "-new"})
        assert backend.get("ai.access", "api-key") == SECRET + "-new"
        removed = client.post("/ai/access/remove-key", headers=HEADERS)
        assert removed.json() == {"stored": False}
        assert backend.get("ai.access", "api-key") is None
    for text in (stored.text, listing, replaced.text, removed.text):
        assert SECRET not in text
    logged = "\n".join(f"{r.getMessage()} {r.__dict__}" for r in caplog.records)
    assert SECRET not in logged
    events = [(r.event, r.outcome) for r in caplog.records if getattr(r, "event", "").startswith("ai.access.key")]
    assert events == [("ai.access.key.set", "ok"), ("ai.access.key.set", "ok"), ("ai.access.key.remove", "ok")]
    for path in tmp_path.rglob("*"):
        if path.is_file():
            assert SECRET not in path.read_text(errors="ignore")


def test_the_key_is_never_taken_from_a_query_or_by_an_unpaired_caller(web):
    client, backend = web
    assert client.post("/ai/access/set-key", json={"value": SECRET}).status_code == 401
    query = client.post("/ai/access/set-key", headers=HEADERS, params={"value": SECRET})
    assert query.status_code == 422
    assert SECRET not in query.text
    assert backend.get("ai.access", "api-key") is None


@pytest.mark.parametrize(
    "body",
    [{"value": SECRET * 200}, {"value": [SECRET]}, {"value": {"key": SECRET}}, {"value": SECRET, "extra": SECRET}],
    ids=["too-long", "list", "object", "extra-field"],
)
def test_a_refused_body_never_echoes_the_key(web, caplog, body):
    client, backend = web
    with caplog.at_level(logging.DEBUG):
        refused = client.post("/ai/access/set-key", headers=HEADERS, json=body)
    assert refused.status_code == 422
    assert refused.json()["detail"]
    assert SECRET not in refused.text
    assert SECRET not in "\n".join(f"{r.getMessage()} {r.__dict__}" for r in caplog.records)
    assert backend.get("ai.access", "api-key") is None


def test_a_backend_that_refuses_logs_the_failure_without_the_key(make_kernel, caplog):
    class Refusing(MemoryBackend):
        def set(self, service: str, name: str, value: str) -> None:
            message = f"keychain locked for {value}"  # a careless backend that echoes the value
            raise OSError(message)

    kernel = make_kernel(builtins=True)
    kernel.bind(Credentials, Credentials(Refusing(), [(r.qualname, let) for r, let in kernel.lets(CredentialLet)]))
    client = TestClient(api.build(kernel, head="web", token="fixture-session"), base_url="http://localhost")
    with caplog.at_level(logging.DEBUG):
        failed = client.post("/ai/access/set-key", headers=HEADERS, json={"value": SECRET})
    assert failed.status_code == 400
    assert SECRET not in failed.text
    assert SECRET not in "\n".join(f"{r.getMessage()} {r.__dict__}" for r in caplog.records)
    events = [(r.event, r.outcome) for r in caplog.records if getattr(r, "event", "").startswith("ai.access.key")]
    assert events == [("ai.access.key.set", "error")]


keyed = Module("keyed", "A made-up plugin whose models need a key.")
KEY = keyed.credential("api-key", purpose="The made-up key.", required=False)


@keyed.provides("ai-models", modes={"read"}, hosts=["ai.example.invalid"], name="keyed-models")
class KeyedModels:
    title = "Keyed models"
    summary = "Shown when the plugin says nothing about its sign-in."

    def __init__(self, credentials: Credentials) -> None:
        self.credentials = credentials

    def models(self) -> list[ModelOffer]:
        return [ModelOffer(id="one")]

    def model(self, model_id: str) -> object:
        raise AssertionError(model_id)

    def sign_in(self) -> dict[str, object]:
        kept = self.credentials.has(KEY)
        return {
            "signed_in": kept,
            "says": "Uses the key from your keychain." if kept else "Add a key first.",
            "needs": "" if kept else "Add an API key",
            "key": "kept" if kept else "missing",
            "new-in-a-later-interface": 1,
        }

    def keep_key(self, key: str) -> None:
        self.credentials.set(KEY, key)

    def forget_key(self) -> None:
        self.credentials.delete(KEY)


@pytest.fixture
def plugin_web(make_kernel):
    def build(module: Module):
        kernel = make_kernel(builtins=True, keyed=module)
        backend = MemoryBackend()
        kernel.bind(Credentials, Credentials(backend, [(r.qualname, let) for r, let in kernel.lets(CredentialLet)]))
        client = TestClient(api.build(kernel, head="web", token="fixture-session"), base_url="http://localhost")
        return client, backend

    return build


def row(client: TestClient, name: str) -> dict[str, object]:
    options = client.get("/ai/access/list", headers=HEADERS).json()["options"]
    return next(option for option in options if option["name"] == name)


def test_a_plugins_option_says_how_it_is_signed_in_and_takes_its_key_in_settings(plugin_web, caplog):
    client, backend = plugin_web(keyed)
    before = row(client, "keyed-models")
    assert (before["status"], before["needs"], before["key"]) == ("not signed in", "Add an API key", "missing")
    assert (before["summary"], before["setup"]) == ("Add a key first.", "plugin-model")
    body = {"value": f" {SECRET} ", "option": "keyed-models"}
    with caplog.at_level(logging.DEBUG):
        kept = client.post("/ai/access/set-plugin-key", headers=HEADERS, json=body)
        assert kept.json() == {"stored": True}
        assert backend.get("keyed", "api-key") == SECRET
        assert backend.get("ai.access", "api-key") is None, "the Model API's key is another one"
        after = row(client, "keyed-models")
        assert (after["status"], after["needs"], after["key"]) == ("signed in", "", "kept")
        removed = client.post("/ai/access/remove-plugin-key", headers=HEADERS, json={"option": "keyed-models"})
    assert removed.json() == {"stored": False}
    assert backend.get("keyed", "api-key") is None
    assert SECRET not in kept.text
    assert SECRET not in "\n".join(f"{r.getMessage()} {r.__dict__}" for r in caplog.records)


def test_a_plugin_that_fails_or_takes_no_key_answers_without_the_key(plugin_web, caplog, monkeypatch):
    def broken(_self, key: str = "") -> None:
        msg = f"cannot keep {key}"
        raise RuntimeError(msg)

    client, _backend = plugin_web(keyed)
    monkeypatch.setattr(KeyedModels, "sign_in", broken)
    monkeypatch.setattr(KeyedModels, "keep_key", broken)
    told = row(client, "keyed-models")
    assert (told["summary"], told["status"]) == (KeyedModels.summary, "not tested"), "it is listed as before"
    body = {"value": SECRET, "option": "keyed-models"}
    with caplog.at_level(logging.DEBUG):
        refused = client.post("/ai/access/set-plugin-key", headers=HEADERS, json=body)
        monkeypatch.delattr(KeyedModels, "keep_key")
        none = client.post("/ai/access/set-plugin-key", headers=HEADERS, json=body)
        missing = client.post("/ai/access/set-plugin-key", headers=HEADERS, json={"value": SECRET, "option": "nobody"})
    assert "was not kept" in refused.text
    assert "takes no key" in none.text
    assert missing.status_code >= 400
    for answer in (refused, none, missing):
        assert answer.status_code >= 400
        assert SECRET not in answer.text
    assert SECRET not in "\n".join(f"{r.getMessage()} {r.__dict__}" for r in caplog.records)


def place_of(kernel, option: str) -> dict[str, object]:
    return kernel.call(access.key_place, option=option).model_dump()


def test_the_mac_app_learns_where_a_plugins_key_is_kept_and_nothing_of_the_key(make_kernel, plugin_web):
    kernel = make_kernel(builtins=True, keyed=keyed)
    backend = MemoryBackend()
    kernel.bind(Credentials, Credentials(backend, [(r.qualname, let) for r, let in kernel.lets(CredentialLet)]))
    backend.set("keyed", "api-key", SECRET)
    told = place_of(kernel, "keyed-models")
    assert told == {
        "option": "keyed-models",
        "title": "Keyed models",
        "service": "keyed",
        "name": "api-key",
        "keychain": False,
    }
    with pytest.raises(HeinzelError):
        place_of(kernel, "nobody")
    client, _backend = plugin_web(keyed)
    assert client.get("/ai/access/key-place", headers=HEADERS, params={"option": "keyed-models"}).status_code == 404


def test_only_the_usual_entries_of_the_os_keychain_are_for_the_mac_app(make_kernel, monkeypatch):
    kernel = make_kernel(builtins=True, keyed=keyed)
    backend = MemoryBackend()
    monkeypatch.setattr(backend, "os_keychain", True, raising=False)
    kernel.bind(Credentials, Credentials(backend, [(r.qualname, let) for r, let in kernel.lets(CredentialLet)]))
    monkeypatch.delenv("HZ_KEYCHAIN_NAME", raising=False)
    assert place_of(kernel, "keyed-models")["keychain"] is True
    monkeypatch.setenv("HZ_KEYCHAIN_NAME", "heinzel-try-out")  # its entries begin with that, not with heinzel/
    assert place_of(kernel, "keyed-models")["keychain"] is False


def test_a_module_with_a_second_credential_names_neither(make_kernel):
    two = Module("two", "A made-up plugin with a key and another secret.")
    two.credential("api-key", purpose="The made-up key.", required=False)
    two.credential("other", purpose="Something else.", required=False)
    two.provides("ai-models", modes={"read"}, hosts=["ai.example.invalid"], name="two-models")(KeyedModels)
    kernel = make_kernel(builtins=True, two=two)
    with pytest.raises(HeinzelError, match="together with others"):
        place_of(kernel, "two-models")
