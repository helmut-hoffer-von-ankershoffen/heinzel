"""The web step of `hz system doctor fix`: finish a transition, migrate, restart a stale server."""

from pathlib import Path
from types import SimpleNamespace

import pytest

from heinzel import HeinzelError, __version__
from heinzel.modules.system.lifecycle._web_models import WebStatus
from heinzel.modules.system.lifecycle._web_support import UNANSWERED, web_finding

pytestmark = pytest.mark.unit

RECORD = {"port": 8737}


class Web:
    """The web service as the finding uses it: what it reports and what was asked of it."""

    def __init__(self, *, historical=False, status=None, refreshed="verified"):
        self.historical, self.observed, self.refreshed = historical, status, refreshed
        self.asked: list[str] = []

    def historical_record(self, record, /, *, content=True):
        return self.historical

    def install(self, port):
        self.asked.append(f"install {port}")

    def uninstall(self):
        self.asked.append("uninstall")

    def status(self):
        return self.observed or WebStatus(installed=True, loaded=True, ready=True, version=__version__)

    def refresh(self, target):
        self.asked.append(f"refresh {target}")
        return SimpleNamespace(status=self.refreshed, detail="" if self.refreshed == "verified" else "no answer")


def journal(tmp_path: Path, kind: str | None = None):
    path = tmp_path / "launcher-transition.json"
    if kind is not None:
        path.write_text("{}")
    return SimpleNamespace(path=path, load=lambda: SimpleNamespace(kind=kind, old={"port": 8737}))


@pytest.mark.parametrize(
    ("kind", "asked", "said"),
    [
        ("web-launcher-migrate", "install 8737", "finished the launcher migration"),
        ("web-launcher-retire", "uninstall", "finished the launcher retirement"),
    ],
)
def test_an_unfinished_transition_is_finished_by_its_own_command(tmp_path, kind, asked, said):
    web = Web()
    finding = web_finding(None, web, journal(tmp_path, kind))
    assert finding is not None
    assert finding.automatic
    assert finding.apply is not None
    assert finding.apply() == said
    assert web.asked == [asked]


def test_a_historical_launcher_is_migrated_on_its_port(tmp_path):
    web = Web(historical=True)
    finding = web_finding(RECORD, web, journal(tmp_path))
    assert finding is not None
    assert finding.action == "Migrate it: hz ui install --port 8737"
    assert finding.apply is not None
    assert finding.apply() == "migrated the web launcher on port 8737"


def test_no_launcher_or_a_current_one_needs_nothing(tmp_path):
    assert web_finding(None, Web(), journal(tmp_path)) is None
    assert web_finding(RECORD, Web(), journal(tmp_path)) is None


def test_a_server_of_an_older_version_is_restarted_into_the_installed_one(tmp_path):
    web = Web(status=WebStatus(installed=True, loaded=True, ready=True, version="0.9.51"))
    finding = web_finding(RECORD, web, journal(tmp_path))
    assert finding is not None
    assert "still runs hz 0.9.51" in finding.problem
    assert finding.apply is not None
    assert finding.apply() == f"restarted the web server into hz {__version__}"
    assert web.asked == [f"refresh {__version__}"]


def test_a_loaded_server_that_does_not_answer_is_restarted_and_a_failed_restart_says_why(tmp_path):
    silent = WebStatus(installed=True, loaded=True, ready=False, pid=4242, problem=UNANSWERED)
    finding = web_finding(RECORD, Web(status=silent, refreshed="failed"), journal(tmp_path))
    assert finding is not None
    assert "(pid 4242) is loaded but does not answer" in finding.problem
    assert finding.apply is not None
    with pytest.raises(HeinzelError, match="no answer"):
        finding.apply()
