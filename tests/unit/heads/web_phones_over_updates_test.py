"""An update that goes back signs out no paired phone, and an older hz's link is taken over by no newer one (ADR 0046).

A phone keeps a key of its own (`Devices`). The sign-in link beside it goes from process to process at a restart; an hz
that doesn't know who holds a link passes it on without saying so, and then a newer one makes a new link.
"""

import json
import os
from datetime import datetime
from pathlib import Path

import pytest
from pydantic import AwareDatetime, BaseModel, TypeAdapter

from heinzel.heads import web
from heinzel.heads.web import _resume
from heinzel.heads.web._sign_ins import SignIns, key_of
from heinzel.modules.system.client._devices import SHARED_SIGN_IN, Devices, digest
from heinzel.modules.system.updater._trial import trial_environment

pytestmark = pytest.mark.unit


class Earlier(BaseModel):
    """What an hz up to 0.9.99rc36 reads of a paired device, strictly; it ignores what it doesn't know."""

    id: str
    name: str
    created: AwareDatetime
    last_used: AwareDatetime
    sha256: str
    widget: None = None
    widget_fence: None = None


def earlier_hz_knows(devices: Devices, token: str) -> bool:
    """Whether that hz lets the phone with `token` in, by the list a newer one wrote."""
    records = TypeAdapter(list[Earlier]).validate_json(devices.path.read_bytes(), strict=True)
    assert all(isinstance(record.last_used, datetime) for record in records)
    return digest(token) in {record.sha256 for record in records}


def earlier_hz_passes_on(resume: str) -> str:
    """The restart into an hz that knows of no holders, and its own restart later: only the token goes on."""
    listener, _, reader = resume.partition(":pipe-")
    content = os.read(int(reader), 4096)
    os.close(int(reader))
    return f"{listener}:{json.loads(content)['token']}"


@pytest.fixture
def devices(tmp_path) -> Devices:
    return Devices(tmp_path / "state/web")


def test_after_an_update_that_goes_back_and_comes_again_every_phone_is_still_in(devices):
    phone, tablet = devices.pair("phone"), devices.pair("tablet")
    shared, renewed = devices.pair_shared(), devices.pair_shared()  # and with keys that were renewed
    assert shared[0].id == renewed[0].id
    assert renewed[0].name == SHARED_SIGN_IN
    links = SignIns("t" * 43, devices)
    session = links.accept("t" * 43)
    links.holds(session, phone[0].id)
    listener = os.dup(0)  # stands for the socket
    resume, _ = _resume.offer(listener, links.current(), None, links.handover())
    os.close(listener)
    # The older hz is back: it reads the list, takes the token, and updates again later.
    for _, token in (phone, tablet, renewed):
        assert earlier_hz_knows(devices, token)
    passed_on, handed = earlier_hz_passes_on(resume), []
    token, _ = _resume.accept(passed_on, None, handed)
    again = SignIns(token.partition(":")[2], devices, handed=handed or None)
    assert again.accept("t" * 43) is None  # nobody can say who holds that link by now, so it is over
    assert key_of(again.token) != session
    for device, own in (phone, tablet, renewed):
        assert devices.check(own).id == device.id  # and each page goes on with its own key


def test_a_phone_removed_meanwhile_stays_out(devices):
    device, own = devices.pair("phone")
    links = SignIns("t" * 43, devices)
    links.holds(links.accept("t" * 43), device.id)
    devices.revoke(device.id)
    again = SignIns("t" * 43, devices, handed=None)
    assert devices.check(own) is None
    assert again.accept("t" * 43) is None


def test_a_trial_start_never_opens_the_list_of_phones(tmp_path, monkeypatch):
    monkeypatch.setenv("HZ_STATE_DIR", str(tmp_path / "live"))
    live = web.devices_for_user()
    live.pair("phone")
    before = {path.name: path.read_bytes() for path in live.directory.iterdir()}
    for name, value in trial_environment(tmp_path / "trial", os.environ, tmp_path / "config").items():
        monkeypatch.setenv(name, value)
    tried, tokens = web.devices_for_user(), web.tokens_for_user()
    assert tried.paired() == []
    tried.pair("the trial's own")
    tried.revoke("all")
    for used in (tried.directory, tokens.directory):
        assert Path(used).is_relative_to(tmp_path / "trial")
    assert {path.name: path.read_bytes() for path in live.directory.iterdir()} == before
