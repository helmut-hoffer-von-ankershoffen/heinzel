"""The release hold gate, the release/<stage> status ledger and the stage table (ADR 0172)."""

import json
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit
ROOT = Path(__file__).resolve().parents[2]
COMMIT = "c" * 40
ENV = {"GITHUB_REPOSITORY": "helmut-hoffer-von-ankershoffen/heinzel", "GITHUB_RUN_ID": "123"}


@pytest.fixture
def control(monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT / "scripts"))
    import release_control

    return release_control


@pytest.fixture
def status(monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT / "scripts"))
    import release_status

    return release_status


@pytest.mark.parametrize(
    ("hold", "stage", "expected"),
    [
        ("", "tag", False),
        ("all", "tag", True),
        ("sign-swift, ios", "ios", True),
        ("sign-swift ios", "tag", False),
        ("verdict", "verdict", True),
    ],
)
def test_the_gate_holds_exactly_the_named_stages(control, hold, stage, expected):
    assert control.held(stage, hold) is expected


@pytest.mark.parametrize(("hold", "stage"), [("tagg", "tag"), ("", "deploy")])
def test_a_misspelt_hold_or_stage_fails_closed(control, hold, stage):
    with pytest.raises(control.ControlError, match="unknown"):
        control.held(stage, hold)


def test_main_gate_exits_held(control, monkeypatch, capsys):
    monkeypatch.setenv("RELEASE_HOLD", "all")
    assert control.main(["gate", "github"]) == control.HELD
    assert "held" in capsys.readouterr().err
    monkeypatch.setenv("RELEASE_HOLD", "")
    assert control.main(["gate", "github"]) == 0


def test_status_posts_the_stage_context_with_the_notary_id(control, monkeypatch, tmp_path):
    record = tmp_path / "notary.json"
    record.write_text(json.dumps({"id": "5bc7e4c9-80a3-4fb6-bdf6-9c1250bcc053", "status": "In Progress"}))
    calls = []
    text = "v0.9.59" + control.notary_text(str(record))
    control.post_status("sign-swift", "pending", COMMIT, text, env=ENV, run=lambda argv: calls.append(argv) or 0)
    (argv,) = calls
    assert argv[:5] == ["gh", "api", "--method", "POST", f"repos/{ENV['GITHUB_REPOSITORY']}/statuses/{COMMIT}"]
    fields = dict(field.split("=", 1) for field in argv[6::2])
    assert fields["context"] == "release/sign-swift"
    assert fields["state"] == "pending"
    assert fields["description"] == "v0.9.59 notary 5bc7e4c9-80a3-4fb6-bdf6-9c1250bcc053 In Progress"
    assert fields["target_url"] == f"https://github.com/{ENV['GITHUB_REPOSITORY']}/actions/runs/123"


@pytest.mark.parametrize(
    ("stage", "state", "commit", "message"),
    [("tag", "done", COMMIT, "unknown"), ("nope", "success", COMMIT, "unknown"), ("tag", "success", "abc", "full SHA")],
)
def test_status_refuses_unknown_input(control, stage, state, commit, message):
    with pytest.raises(control.ControlError, match=message):
        control.post_status(stage, state, commit, "x", env=ENV, run=lambda argv: 0)


def test_a_failed_post_is_an_error(control):
    with pytest.raises(control.ControlError, match="failed"):
        control.post_status("tag", "success", COMMIT, "x", env=ENV, run=lambda argv: 1)


def test_missing_or_broken_record_adds_nothing(control, tmp_path):
    broken = tmp_path / "broken.json"
    broken.write_text("{")
    assert control.notary_text(str(tmp_path / "missing.json")) == ""
    assert control.notary_text(str(broken)) == ""


def test_the_table_takes_the_newest_status_per_stage_and_the_primary_facts(status):
    answers = {
        "git/ref/tags/v0.9.59": {"object": {"sha": "f" * 40, "type": "tag"}},
        f"git/tags/{'f' * 40}": {"object": {"sha": COMMIT}},
        f"commits/{COMMIT}/statuses?per_page=100": [
            {"context": "release/sign-swift", "state": "success", "description": "notary x Accepted"},
            {"context": "release/sign-swift", "state": "pending", "description": "notary x In Progress"},
            {"context": "release/tag", "state": "success", "description": "v0.9.59 create"},
            {"context": "ci/other", "state": "failure"},
        ],
        "releases/tags/v0.9.59": {"draft": False, "assets": [{"name": "artifact-manifest.json"}]},
        "releases/latest": {"tag_name": "v0.9.58"},
    }
    rows = status.gather("0.9.59", answers.get, lambda version: True)
    table = {row.stage: row.state for row in rows}
    assert [row.stage for row in rows][:3] == ["fact:tag", "tag", "sign-swift"]
    assert table["sign-swift"] == "success"
    assert "ci/other" not in table
    assert table["fact:github-release"] == "yes"
    assert table["fact:acceptance-marker"] == "no"
    assert table["fact:latest"] == "no (v0.9.58)"
    assert table["fact:pypi"] == "yes"
    assert "sign-swift" in status.render(rows)


def test_a_forged_status_never_stands_in_for_a_fact(status):
    """A success status for the GitHub stage does not make an unpublished release published."""
    answers = {
        "git/ref/tags/v0.9.59": {"object": {"sha": COMMIT, "type": "commit"}},
        f"commits/{COMMIT}/statuses?per_page=100": [{"context": "release/github", "state": "success"}],
        "releases/tags/v0.9.59": None,
        "releases/latest": {},
    }
    table = {row.stage: row.state for row in status.gather("0.9.59", answers.get, lambda version: False)}
    assert table["github"] == "success"
    assert table["fact:github-release"] == "no"


def test_no_tag_is_one_row(status):
    assert [row.stage for row in status.gather("0.9.59", lambda path: None, lambda version: False)] == ["fact:tag"]
