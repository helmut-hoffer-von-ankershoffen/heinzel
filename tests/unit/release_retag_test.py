"""Release tag replaces a failed, unpublished tag itself, under the documented checks (ADR 0172)."""

import io
import json
import urllib.error
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit
ROOT = Path(__file__).resolve().parents[2]
TAG = "v0.9.59"
OLD, NEW, OBJECT = "a" * 40, "b" * 40, "f" * 40
REPO = "repos/helmut-hoffer-von-ankershoffen/heinzel"


@pytest.fixture
def retag(monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT / "scripts"))
    import release_retag

    return release_retag


def _failed(run_id=77, conclusion="failure", status="completed"):
    return {"id": run_id, "status": status, "conclusion": conclusion, "html_url": f"https://example.invalid/{run_id}"}


def _facts(retag, **changes):
    values = {"tag_object": OBJECT, "tag_commit": OLD, "runs": [_failed()], "descends": True}
    values.update(changes)
    return retag.Facts(**values)


def test_missing_tag_is_created(retag):
    decision = retag.decide(TAG, NEW, retag.Facts())
    assert decision.action == "create"
    assert retag.message(TAG, decision) == f"{TAG}\n"


def test_failed_unpublished_tag_on_an_older_commit_is_replaced_and_recorded(retag):
    decision = retag.decide(TAG, NEW, _facts(retag, runs=[_failed(70, "success"), _failed(77)]))
    assert decision.action == "replace"
    assert decision.record == {
        "schema": 1,
        "tag": TAG,
        "replaced_object": OBJECT,
        "replaced_commit": OLD,
        "failed_run": 77,
        "failed_run_url": "https://example.invalid/77",
        "commit": NEW,
    }
    text = retag.message(TAG, decision)
    assert OBJECT in text
    assert OLD in text
    assert "run 77" in text


@pytest.mark.parametrize(
    ("changes", "reason"),
    [
        ({"release": {"draft": True, "assets": []}}, "GitHub release (draft)"),
        ({"release": {"draft": False, "assets": [{"name": "artifact-manifest.json"}]}}, "GitHub release"),
        ({"pypi": True}, "PyPI"),
        ({"app": True}, "composed app"),
        ({"descends": False}, "does not descend"),
        ({"runs": []}, "no failed release run"),
        ({"runs": [_failed(77, "cancelled")]}, "no failed release run"),
        ({"runs": [_failed(77), _failed(80, "success")]}, "no failed release run"),  # a later run succeeded
        ({"runs": [_failed(77), _failed(80, None, "in_progress")]}, "still running"),
    ],
)
def test_an_older_tag_is_never_replaced_otherwise(retag, changes, reason):
    decision = retag.decide(TAG, NEW, _facts(retag, **changes))
    assert decision.action == "refuse"
    assert reason in decision.reason
    assert decision.record is None


def test_published_tag_on_this_commit_is_left_alone(retag):
    release = {"draft": False, "assets": [{"name": "artifact-manifest.json"}]}
    assert retag.decide(TAG, OLD, _facts(retag, release=release)).action == "noop"


def test_unpublished_tag_on_this_commit_after_a_failed_run_is_published_again(retag):
    decision = retag.decide(TAG, OLD, _facts(retag, current=[_failed(77)]))
    assert decision.action == "republish"
    assert decision.record is None


@pytest.mark.parametrize(
    ("changes", "reason"),
    [
        ({"current": [_failed(77, None, "in_progress")]}, "is running"),
        ({"current": [_failed(77, "success")]}, "succeeded but"),
        ({"pypi": True}, "partly published"),
    ],
)
def test_this_commit_is_not_published_again_otherwise(retag, changes, reason):
    decision = retag.decide(TAG, OLD, _facts(retag, **changes))
    assert decision.action == "refuse"
    assert reason in decision.reason


@pytest.mark.parametrize(
    ("tag", "sha"),
    [("0.9.59", NEW), ("v0.9", NEW), (TAG, "short"), *((f"v0.9.59{x}", NEW) for x in ("rc0", "RC1", "rc01", "rc"))],
)
def test_invalid_input_is_refused(retag, tag, sha):
    assert retag.decide(tag, sha, retag.Facts()).action == "refuse"


def test_a_missing_release_candidate_tag_is_created(retag):
    decision = retag.decide("v0.9.60rc1", NEW, retag.Facts())
    assert decision.action == "create"
    assert retag.message("v0.9.60rc1", decision) == "v0.9.60rc1\n"


class FakeGitHub:
    def __init__(self, *, annotated=True, release=None, app=False, compare="ahead"):
        self.answers = {
            f"{REPO}/git/ref/tags/{TAG}": {
                "object": {"sha": OBJECT if annotated else OLD, "type": "tag" if annotated else "commit"}
            },
            f"{REPO}/git/tags/{OBJECT}": {"object": {"sha": OLD, "type": "commit"}},
            f"{REPO}/releases?per_page=100": [release] if release else [{"tag_name": "v0.9.58"}],
            f"repos/helmut-hoffer-von-ankershoffen/heinzel-plugins/releases/tags/app-{TAG}": {} if app else None,
            f"{REPO}/compare/{OLD}...{NEW}": {"status": compare, "behind_by": 0},
        }

    def __call__(self, path):
        if "/actions/workflows/" in path:
            commit = path.split("head_sha=")[1].split("&")[0]
            if "release-tag.yml" in path and commit == OLD:
                return {"workflow_runs": [_failed(77), {"id": 99, "status": "in_progress"}]}
            return {"workflow_runs": []}
        return self.answers[path]


@pytest.mark.parametrize("annotated", [True, False])
def test_gather_reads_the_tag_runs_and_surfaces(retag, annotated):
    facts = retag.gather(TAG, NEW, run_id=99, get=FakeGitHub(annotated=annotated), pypi=lambda version: False)
    assert facts.tag_commit == OLD
    assert facts.tag_object == (OBJECT if annotated else OLD)
    assert facts.release is None
    assert not facts.app
    assert facts.descends
    assert [row["id"] for row in facts.runs] == [77]  # this run (99) is not evidence
    assert retag.decide(TAG, NEW, facts).action == "replace"


def test_gather_finds_the_release_behind_hundreds_of_drafts(retag):
    """GitHub lists all drafts first to a token with write rights."""
    github = FakeGitHub()
    drafts = [{"tag_name": f"v0.9.58rc{number}", "draft": True} for number in range(1, 101)]
    github.answers |= {f"{REPO}/releases?per_page=100": drafts, f"{REPO}/releases?per_page=100&page=2": drafts}
    github.answers[f"{REPO}/releases?per_page=100&page=3"] = [{"tag_name": TAG, "draft": False}]
    assert retag.gather(TAG, NEW, run_id=99, get=github, pypi=lambda version: False).release["tag_name"] == TAG


def test_gather_sees_a_draft_release_and_a_diverged_commit(retag):
    fake = FakeGitHub(release={"tag_name": TAG, "draft": True, "assets": []}, compare="diverged")
    facts = retag.gather(TAG, NEW, run_id=99, get=fake, pypi=lambda version: version == "0.9.59")
    assert facts.release["draft"]
    assert facts.pypi
    assert not facts.descends
    assert retag.decide(TAG, NEW, facts).action == "refuse"


def test_gather_without_a_tag_reads_nothing_else(retag):
    calls = []

    def get(path):
        calls.append(path)

    assert retag.gather(TAG, NEW, run_id=1, get=get, pypi=lambda version: pytest.fail("PyPI read")).tag_commit == ""
    assert len(calls) == 1


def test_main_writes_message_and_record_for_a_replacement(retag, monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(retag, "gather", lambda tag, sha, run_id: _facts(retag))
    record, message = tmp_path / "record.json", tmp_path / "message"
    assert retag.main(["decide", TAG, NEW, "--record", str(record), "--message", str(message)]) == 0
    assert capsys.readouterr().out.strip() == "action=replace"
    assert json.loads(record.read_text())["failed_run"] == 77
    assert OBJECT in message.read_text()


def test_main_refuses_with_exit_one_and_writes_nothing(retag, monkeypatch, tmp_path):
    monkeypatch.setattr(retag, "gather", lambda tag, sha, run_id: _facts(retag, pypi=True))
    record, message = tmp_path / "record.json", tmp_path / "message"
    assert retag.main(["decide", TAG, NEW, "--record", str(record), "--message", str(message)]) == 1
    assert not record.exists()
    assert not message.exists()


def test_unreadable_facts_refuse(retag, monkeypatch, tmp_path):
    def broken(tag, sha, run_id):
        error = "PyPI answered HTTP 503"
        raise retag.RetagError(error)

    monkeypatch.setattr(retag, "gather", broken)
    assert retag.main(["decide", TAG, NEW, "--record", str(tmp_path / "r"), "--message", str(tmp_path / "m")]) == 1


def test_a_draft_left_on_this_commit_is_deleted_and_published_again(retag):
    decision = retag.decide(TAG, OLD, _facts(retag, release={"draft": True, "assets": []}, current=[_failed(77)]))
    assert decision.action == "republish"
    assert decision.delete_draft


def test_a_draft_beside_pypi_is_still_a_partial_publication(retag):
    decision = retag.decide(TAG, OLD, _facts(retag, release={"draft": True, "assets": []}, pypi=True))
    assert decision.action == "refuse"


@pytest.mark.parametrize(
    ("status", "tries", "there"), [((503, 200), 2, True), ((503, 404), 2, False), ((404,), 1, False), ((403,), 1, None)]
)
def test_pypi_is_asked_again_only_after_a_server_error(retag, monkeypatch, status, tries, there):
    answers, asked = iter(status), []

    def urlopen(url, timeout):
        asked.append((url, timeout))
        code = next(answers)
        if code != 200:
            raise urllib.error.HTTPError(url, code, "x", None, io.BytesIO())
        return io.BytesIO(b"{}")

    monkeypatch.setattr(retag.urllib.request, "urlopen", urlopen)
    monkeypatch.setattr(retag.sibling("plugin_tooling").retried, "__defaults__", (lambda _seconds: None,))
    if there is None:
        with pytest.raises(retag.RetagError, match="HTTP 403"):
            retag.pypi_has("1.2.3")
    else:
        assert retag.pypi_has("1.2.3") is there
    assert len(asked) == tries


@pytest.mark.parametrize(
    ("said", "found"), [(b"gh: Not Found (HTTP 404)", None), (b"gh: Forbidden (HTTP 403)", "HTTP 403")]
)
def test_a_clear_answer_of_github_is_read_as_before(retag, monkeypatch, said, found):
    candidate = retag.sibling("release_candidate")

    def command(argv, _timeout):
        raise candidate.CommandFailedError(1, argv, b"", said)

    monkeypatch.setattr(candidate, "command", command)
    if found is None:
        assert retag.gh_api("repos/o/r/releases/1") is None
    else:
        with pytest.raises(retag.RetagError, match=found):
            retag.gh_api("repos/o/r/releases/1")
