"""Pre-open planning binds the eventual GitHub merge without guessing its commit ID."""

import hashlib
import json
from pathlib import Path
from subprocess import CalledProcessError

import pytest

pytestmark = pytest.mark.unit
BASE, HEAD, MERGE, TREE, BLOB = (digit * 40 for digit in "abcde")
SOURCE_PATH = "src/heinzel/new.py"
TEST_PATH = "tests/unit/new_test.py"
DIFF = f":000000 100644 {'0' * 40} {BLOB} A\0{SOURCE_PATH}\0".encode()


@pytest.fixture
def focused_plan(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2]))
    from scripts import focused_plan

    return focused_plan


def _input(focused_plan, event, ref, manifest_ref):
    payload = {
        "pull_request": {
            "number": 5,
            "base": {"sha": BASE, "ref": "main", "repo": {"full_name": focused_plan.REPOSITORY}},
            "head": {"sha": HEAD},
        },
    }
    source = focused_plan.WorkloadSource(event, focused_plan.REPOSITORY, ref, payload, BASE, HEAD, DIFF)
    plan = {
        "schema": 1,
        "event": event,
        "ref": manifest_ref,
        "base": BASE,
        "head": HEAD,
        "tree": TREE,
        "diff_sha256": hashlib.sha256(DIFF).hexdigest(),
        "changed": {SOURCE_PATH: "A"},
        "mode": "pr-scoped",
        "config_blob": BLOB,
        "execution": dict.fromkeys(focused_plan.PROTECTED_FILES, BLOB),
        "production": {SOURCE_PATH: BLOB},
        "selection": {"python": [TEST_PATH]},
        "case_sha256": {"python": "f" * 64},
    }
    return source, plan


@pytest.fixture
def git_objects(focused_plan, monkeypatch):
    monkeypatch.setattr(focused_plan, "git_blob", lambda *_args: BLOB)
    monkeypatch.setattr(focused_plan, "object_id", lambda _ref: TREE)
    monkeypatch.setattr(focused_plan, "git", lambda *_args: f"{MERGE} {BASE} {HEAD}".encode())


def test_reviewed_plan_accepts_hyphenated_owning_web_paths(focused_plan, git_objects):
    paths = ["web/src/test/choices-standards.test.ts", "web/src/lib/pane-actions-standards.test.ts"]
    assert focused_plan._selections({"selection": {"web": paths}}, MERGE) == {"web": tuple(paths)}


@pytest.mark.parametrize(
    "path",
    [
        "-web/src/test/example.test.ts",
        "web/-option.test.ts",
        "web/src/../outside.test.ts",
        "web/src/test/example.test.ts;id",
        "tests/unit/example-test.py",
        "web/src/test/not-a-test.ts",
    ],
)
def test_reviewed_plan_rejects_unsafe_or_non_owning_hyphenated_paths(focused_plan, git_objects, path):
    with pytest.raises(focused_plan.CandidateError):
        focused_plan._selections({"selection": {"web": [path]}}, MERGE)


def test_reviewed_tree_can_be_provisioned_before_pr_number_and_merge_sha_exist(focused_plan, git_objects):
    source, plan = _input(focused_plan, "pull_request", "refs/pull/5/merge", focused_plan.PREOPEN_PR_REF)
    scope = focused_plan.resolve(source, MERGE, json.dumps({f"pull_request:{HEAD}": plan}))
    assert isinstance(scope, focused_plan.Scope)
    assert scope.commit == MERGE
    assert scope.tree == TREE
    assert scope.workload.ref == "refs/pull/5/merge"


def test_the_covered_files_limit_never_binds_a_real_change(focused_plan):
    root = Path(__file__).resolve().parents[2]
    files = list((root / "src").rglob("*.py")) + list((root / "scripts").rglob("*.py"))
    assert 2 * len(files) < focused_plan.MAX_COVERED_FILES


def test_only_canonical_python_lane_accepts_the_expanded_selection(focused_plan, git_objects):
    limit = focused_plan.PYTHON_CI_MAX_IDS
    ids = [f"tests/unit/ci_test.py::test_case_{i}" for i in range(limit + 1)]
    assert focused_plan._selections({"selection": {"python": ids[:limit]}}, MERGE)["python"] == tuple(ids[:limit])
    with pytest.raises(focused_plan.CandidateError, match="broad focused lane python"):
        focused_plan._selections({"selection": {"python": ids}}, MERGE)
    for lane in ("macos", "macos-notifier", "web", "managed", "browser", "macos-browser"):
        with pytest.raises(focused_plan.CandidateError, match="broad focused lane"):
            focused_plan._selections({"selection": {lane: ids[: focused_plan.MAX_IDS + 1]}}, MERGE)
    with pytest.raises(focused_plan.CandidateError, match="duplicate selection"):
        focused_plan._selections({"selection": {"python": ids[:31] + ids[:1]}}, MERGE)


@pytest.mark.parametrize(
    "defect", ["tree", "parents", "commit", "production", "ref", "base", "diff_sha256", "execution"]
)
def test_plan_cannot_cover_other_source_or_omit_new_production(focused_plan, git_objects, monkeypatch, defect):
    source, plan = _input(focused_plan, "pull_request", "refs/pull/5/merge", focused_plan.PREOPEN_PR_REF)
    if defect == "parents":
        monkeypatch.setattr(focused_plan, "git", lambda *_args: f"{MERGE} {HEAD} {BASE}".encode())
    else:
        plan[defect] = {
            "tree": BLOB,
            "commit": BLOB,
            "production": {},
            "ref": "refs/pull/9/merge",
            "base": BLOB,
            "diff_sha256": "0" * 64,
            "execution": dict.fromkeys(focused_plan.PROTECTED_FILES, HEAD),
        }[defect]
    with pytest.raises(focused_plan.CandidateError, match=r".+"):
        focused_plan.resolve(source, MERGE, json.dumps({f"pull_request:{HEAD}": plan}))


@pytest.mark.parametrize(
    ("defect", "error"),
    [
        ("none", ""),
        ("unrelated-base", "outside the tested main history"),
        ("future-base", "outside the tested main history"),
        ("wrong-base-ref", "event differs from the exact ref and source"),
        ("wrong-base-repo", "event differs from the exact ref and source"),
        ("wrong-pr-ref", "event differs from the exact ref and source"),
        ("wrong-head", "ordered base and head"),
        ("third-parent", "ordered base and head"),
        ("wrong-checkout", "unexpected CI checkout"),
    ],
)
def test_actions_checkout_supplies_exact_base_despite_cached_event_metadata(
    focused_plan, monkeypatch, tmp_path, defect, error
):
    ref = "refs/pull/5/merge"
    source, plan = _input(focused_plan, "pull_request", ref, focused_plan.PREOPEN_PR_REF)
    reported = "f" * 40 if defect != "future-base" else "1" * 40
    pr = source.payload["pull_request"]
    pr["base"]["sha"] = reported
    if defect == "wrong-base-ref":
        pr["base"]["ref"] = "other"
    elif defect == "wrong-base-repo":
        pr["base"]["repo"]["full_name"] = "someone/fork"
    elif defect == "wrong-head":
        pr["head"]["sha"] = reported
    event_path = tmp_path / "event.json"
    event_path.write_text(json.dumps(source.payload))
    env = {
        "GITHUB_EVENT_NAME": "pull_request",
        "GITHUB_REF": "refs/pull/9/merge" if defect == "wrong-pr-ref" else ref,
        "GITHUB_EVENT_PATH": str(event_path),
        "GITHUB_SHA": BLOB if defect == "wrong-checkout" else MERGE,
        "GITHUB_REPOSITORY": focused_plan.REPOSITORY,
    }
    parents = f"{MERGE} {BASE} {HEAD}"
    if defect == "third-parent":
        parents += f" {reported}"

    def git(*args):
        if args == ("merge-base", "--is-ancestor", reported, BASE) and defect in {"unrelated-base", "future-base"}:
            raise CalledProcessError(1, args)
        return {
            ("rev-list", "--parents", "-n", "1", MERGE): parents.encode(),
            ("merge-base", "--is-ancestor", reported, BASE): b"",
            ("diff-tree", "--no-commit-id", "-r", "--raw", "--no-abbrev", "--no-renames", "-z", BASE, MERGE): DIFF,
        }[args]

    monkeypatch.setattr(focused_plan, "object_id", lambda ref: MERGE if ref == "HEAD" else TREE)
    monkeypatch.setattr(focused_plan, "git_blob", lambda *_args: BLOB)
    monkeypatch.setattr(focused_plan, "git", git)

    def resolve_event():
        actual, commit, dispatch_pr = focused_plan.event_source(env, lambda _: pytest.fail("unexpected API read"))
        assert actual.payload["pull_request"]["base"]["sha"] == reported
        return focused_plan.resolve(actual, commit, json.dumps({f"pull_request:{HEAD}": plan}), dispatch_pr)

    if error:
        with pytest.raises(focused_plan.CandidateError, match=error):
            resolve_event()
    else:
        scope = resolve_event()
        assert scope.workload.base == BASE
        assert scope.commit == MERGE


def test_preopen_planning_ref_is_accepted_only_for_a_pull_request(focused_plan, git_objects):
    source, plan = _input(focused_plan, "push", "refs/heads/main", focused_plan.PREOPEN_PR_REF)
    with pytest.raises(focused_plan.CandidateError, match="reviewed ref"):
        focused_plan.resolve(source, HEAD, json.dumps({f"push:{HEAD}": plan}))


def test_main_squash_can_preprovision_the_exact_base_and_result_tree(focused_plan, git_objects):
    source, plan = _input(focused_plan, "push", "refs/heads/main", "refs/heads/main")
    del plan["head"]
    scope = focused_plan.resolve(source, HEAD, json.dumps({f"push-tree:{TREE}": plan}))
    assert isinstance(scope, focused_plan.Scope)
    assert scope.workload.head == HEAD
    assert scope.workload.base == BASE
    assert scope.tree == TREE
    plan["base"] = BLOB
    with pytest.raises(focused_plan.CandidateError, match="exact event, ref and diff"):
        focused_plan.resolve(source, HEAD, json.dumps({f"push-tree:{TREE}": plan}))


def test_tree_registry_key_does_not_replace_exact_head_for_a_pr(focused_plan, git_objects):
    source, plan = _input(focused_plan, "pull_request", "refs/pull/5/merge", focused_plan.PREOPEN_PR_REF)
    with pytest.raises(focused_plan.CandidateError, match="independently reviewed scope manifest"):
        focused_plan.resolve(source, MERGE, json.dumps({f"push-tree:{TREE}": plan}))


def test_reviewed_plan_accepts_the_whole_vitest_suite_alone_in_the_web_lane(focused_plan, git_objects, monkeypatch):
    blobs = []
    monkeypatch.setattr(focused_plan, "git_blob", lambda *args: blobs.append(args))
    selection = focused_plan._selections({"selection": {"web": [focused_plan.VITEST_ALL]}}, MERGE)
    assert selection == {"web": ("web/ALL",)}
    assert blobs == []  # the sentinel names no file to pin


@pytest.mark.parametrize(
    "selection",
    [
        {"web": ["web/ALL", "web/src/test/choices-standards.test.ts"]},
        {"web": ["web/src/test/choices-standards.test.ts", "web/ALL"]},
        {"web": ["web/ALL", "web/ALL"]},
        {"python": ["web/ALL"]},
        {"browser": ["web/ALL"]},
        {"managed": ["web/ALL"]},
        {"web": ["ALL"]},
    ],
)
def test_reviewed_plan_refuses_the_whole_vitest_suite_mixed_or_outside_the_web_lane(
    focused_plan, git_objects, selection
):
    with pytest.raises(focused_plan.CandidateError):
        focused_plan._selections({"selection": selection}, MERGE)


def _bump_plan(focused_plan, monkeypatch, pyproject_head):
    """A focused rc plan of a pyproject.toml and uv.lock bump whose head pyproject.toml is `pyproject_head`."""
    from scripts import release_candidate

    files = {
        "pyproject.toml": ('[project]\nversion = "0.9.17"\n', pyproject_head),
        "uv.lock": ('name = "heinzel"\nversion = "0.9.17"\n', 'name = "heinzel"\nversion = "0.9.18rc1"\n'),
    }
    monkeypatch.setattr(focused_plan, "release_file", lambda path, ref: files[path][ref == HEAD])
    raw = "".join(f":100644 100644 {'1' * 40} {'2' * 40} M\0{path}\0" for path in files).encode()
    source = focused_plan.WorkloadSource("pull_request", focused_plan.REPOSITORY, "refs/x", {}, BASE, HEAD, raw)
    jobs = tuple(sorted(release_candidate.focused_jobs("pull_request").items()))
    plan = focused_plan.CandidatePlan("0.9.18rc1", (), focused_jobs=jobs)
    return focused_plan.focused_by_content(source, plan)


def test_the_merge_gate_plan_keeps_a_focused_inventory_only_for_the_version_bump_in_content(focused_plan, monkeypatch):
    """F2 at the merge gate: a release file that changes more than the version drops the focused inventory."""
    assert _bump_plan(focused_plan, monkeypatch, '[project]\nversion = "0.9.18rc1"\n').focused_jobs
    widened = '[project]\nversion = "0.9.18rc1"\ndependencies = ["x"]\n'
    assert _bump_plan(focused_plan, monkeypatch, widened).focused_jobs == ()
