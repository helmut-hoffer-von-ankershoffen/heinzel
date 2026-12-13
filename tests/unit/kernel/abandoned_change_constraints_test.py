"""A killed change's receipt constraints: only those it recorded before uv ran are released."""

import json
from types import SimpleNamespace

import pytest

from heinzel.modules.system.daemon._mutation_scope import CONSTRAINTS, MutationScope, added_by
from heinzel.services.install import _receipt_pins

pytestmark = pytest.mark.unit

TOKEN = "a" * 64


def entry(name: str, specifier: str) -> str:
    return _receipt_pins.transient_entry(f"{name}{specifier}")


def scope(tmp_path) -> MutationScope:
    authority = SimpleNamespace(pending_path=tmp_path / "mutation-pending.json", token_matches=lambda _token: True)
    return MutationScope(TOKEN, authority)


def data(*constraints: tuple[str, str], options=None) -> dict:
    tool = {"constraints": [{"name": name, "specifier": specifier} for name, specifier in constraints]}
    return {"tool": tool | ({"options": options} if options else {})}


def test_the_recorded_guards_go_and_a_pin_the_person_set_stays(tmp_path):
    options = {"exclude-newer": "2026-01-01T00:00:00Z"}
    mutation = scope(tmp_path)
    # A dependency too: an announced update holds every distribution of the tool folder.
    mutation.record_added((entry("heinzel-clock", "==0.9.17"),), {})
    mutation.record_added((entry("httpx", "==0.28.1"),), options)
    receipt = data(("heinzel", "==0.9.84"), ("heinzel-clock", "==0.9.17"), ("httpx", "==0.28.1"), options=options)
    left = added_by(tmp_path, TOKEN)
    assert _receipt_pins.released_view(receipt, left) == data(("heinzel", "==0.9.84"))


@pytest.mark.parametrize("record", [None, "not json", json.dumps({"token": "b" * 64}), json.dumps({"token": TOKEN})])
def test_without_its_own_record_nothing_is_released(tmp_path, record):
    if record is not None:
        (tmp_path / CONSTRAINTS).write_text(record, encoding="utf-8")
    receipt = data(("heinzel", "==0.9.84"))
    assert _receipt_pins.released_view(receipt, added_by(tmp_path, TOKEN)) == receipt
