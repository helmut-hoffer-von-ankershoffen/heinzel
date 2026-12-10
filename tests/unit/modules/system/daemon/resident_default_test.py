"""The background service is resident by default (ADR 0169), with a fake service manager.

The unit files, the install record and the manager live in the test's own directories; no real launchd or systemd
unit is touched.
"""

from datetime import timedelta

import pytest

from tests.fixtures.daemon_manager import RecordedManager as Runner
from tests.unit.modules.daemon_service_test import bin_dir, make  # noqa: F401 - fixtures

pytestmark = pytest.mark.unit

FIVE_MINUTES = timedelta(minutes=5)


def test_install_is_resident_by_default(make, bin_dir):  # noqa: F811
    service = make(runner=Runner(bin_dir), mode="resident")
    result = service.install(FIVE_MINUTES)
    assert (result.mode, service.status().mode) == ("resident", "resident")


def test_the_tick_setting_keeps_the_tick(make, bin_dir):  # noqa: F811
    service = make(runner=Runner(bin_dir), mode="tick")
    assert service.install(FIVE_MINUTES).mode == "tick"


def test_restart_keeps_the_installed_mode(make, bin_dir):  # noqa: F811
    service = make(runner=Runner(bin_dir), mode="resident")
    service.install(FIVE_MINUTES, mode="tick")
    assert service.restart().mode == "tick"
