"""The real CLI renders the doctor's hostname in JSON and text."""

import json

import pytest
from typer.testing import CliRunner

from heinzel import ModuleRecord, __version__
from heinzel.heads.cli import build
from heinzel.kernel import Origin
from heinzel.modules import system
from heinzel.modules.system import doctor
from heinzel.testing.heads import FakeKernel

pytestmark = pytest.mark.integration


def test_doctor_reports_the_server_hostname_in_json_and_text(settings, monkeypatch):
    monkeypatch.setattr(doctor, "gethostname", lambda: "workshop")
    origin = Origin("heinzel", __version__, builtin=True)
    kernel = FakeKernel(
        settings=settings,
        records=[ModuleRecord("system", system.module, origin), ModuleRecord("system.doctor", doctor.module, origin)],
    )
    app = build(kernel)
    report = CliRunner().invoke(app, ["system", "doctor", "--json"])
    checks = json.loads(report.stdout)["checks"]["system.doctor"]
    assert {"name": "hostname", "status": "up", "detail": "workshop", "fix": ""} in checks
    report = CliRunner().invoke(app, ["system", "doctor"])
    assert "workshop" in report.stdout
