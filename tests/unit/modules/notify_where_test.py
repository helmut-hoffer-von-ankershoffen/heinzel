"""A notice that was ordered for the phone never comes nowhere (ADR 0176, 0206): the reviewer's cases."""

import json
from datetime import timedelta

import pytest

from heinzel import Delivery
from heinzel.modules.system.notify._text import silent
from heinzel.services.core._calendar_reminders import UNREAD
from tests.unit.modules.notify_push_later_test import _order, alerts, clock, job, popped, relay, service
from tests.unit.modules.notify_push_test import Device, _register

pytestmark = pytest.mark.unit
__all__ = ["clock", "popped", "relay", "service"]


@pytest.mark.parametrize("where", [None, "both", "phone"])
def test_the_computer_slept_two_hours(service, clock, relay, popped, where):
    _register(service, Device())
    _order(service, where)
    clock.now += timedelta(hours=2)
    job(service)
    job(service)
    assert popped or alerts(relay)


def test_heinzel_notices_are_not_pushed_by_a_setting(service, relay, popped):
    service.settings = service.settings.model_copy(update={"push_heinzel": False})
    service._refresh_settings = lambda: service.settings
    service._refresh_chat_settings = None
    _register(service, Device())
    _order(service, "phone")
    job(service)
    assert popped or alerts(relay)


def test_both_also_when_the_open_page_was_quicker(service, relay):
    _register(service, Device())
    service.watched()
    _order(service, "both")
    [notice] = service.due()
    service.deliver([notice.id], Delivery.WEB)
    job(service)
    assert alerts(relay) == 1


def test_both_is_not_taken_off_the_phone_by_the_open_page(service, relay):
    _register(service, Device())
    service.watched()
    _order(service, "both")
    job(service)
    [notice] = service.due()
    service.deliver([notice.id], Delivery.WEB)
    job(service)
    assert [push["kind"] for push in relay.pushes] == ["alert"]


@pytest.mark.parametrize("before", ["never sent", "arrived", "not taken"])
@pytest.mark.parametrize("wanted", [True, False])
@pytest.mark.parametrize("quiet", [True, False])
@pytest.mark.parametrize("phone", [True, False])
def test_what_is_left_to_the_phone(service, clock, before, wanted, quiet, phone):  # noqa: PLR0913, PLR0917 - the case
    """One that makes no sound never begins to go there; what is there already stays there, whatever is wanted now."""
    _order(service, "phone")
    [notice] = service.due()  # without a phone it is shown here
    if phone:
        _register(service, Device())
    notice = notice.model_copy(update={"key": f"{UNREAD}larch"}) if quiet else notice
    assert silent(notice) is quiet
    if before != "never sent":
        claim = {"at": clock.now.isoformat(), "devices": ["phone"], "answered": True}
        claim |= {"failed": ["phone"], "tried": clock.now.isoformat()} if before == "not taken" else {}
        with service.pusher.ledger.locked() as state:
            state["sent"][notice.id] = json.dumps(claim)
    there = {"never sent": wanted and not quiet, "arrived": True, "not taken": False}[before]
    assert service.pusher.leaves_to_phone(notice, lambda _kind: wanted, clock.now) is (phone and there)
