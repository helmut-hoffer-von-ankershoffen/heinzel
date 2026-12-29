"""The affected-tests selector narrows only what it knows and selects everything otherwise."""

import importlib.util
import json
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from heinzel.testing import scaled
from tests._make import printed

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("affected", ROOT / "scripts" / "affected.py")
assert spec
assert spec.loader
affected = importlib.util.module_from_spec(spec)
sys.modules["affected"] = affected
spec.loader.exec_module(affected)

pytestmark = [pytest.mark.unit, pytest.mark.timeout(60)]  # the import graph parses the tree: ~1 s idle, more loaded

# Each case is (name, changed files, expectations). `<key>_has` / `<key>_not` check containment, so the repo may grow.
CASES: list[tuple[str, list[str], dict[str, Any]]] = [
    (
        "web-only page",
        ["web/src/pages/Home.tsx", "web/src/pages/Home.test.tsx"],
        {
            "full": False,
            "jobs_has": ["lint", "web-tests", "e2e-web-1"],
            "jobs_not": ["test-linux", "coverage", "e2e-cli"],
            "vitest_has": ["web/src/pages/Home.test.tsx"],
            "pytest": [],
        },
    ),
    (
        "web shared i18n",
        ["web/src/i18n.ts", "web/src/layout/SearchPalette.tsx"],
        {"full": False, "vitest": ["ALL"], "jobs_not": ["test-linux"]},
    ),
    (
        "web shared messages",
        ["web/src/messages/chat.ts", "web/src/layout/SearchPalette.tsx"],
        {"full": False, "vitest": ["ALL"], "jobs_not": ["test-linux"]},
    ),
    (
        "docs only",
        ["docs/guides/install.md", "README.md"],
        {
            "full": False,
            "jobs_has": ["site-tests"],
            "jobs_not": ["lint", "web-tests", "test-linux", "e2e-web-1"],
            "pytest_has": ["tests/unit/documentation_test.py"],
        },
    ),
    ("kernel = full", ["src/heinzel/kernel/session/_session_store.py"], {"full": True, "pytest": ["ALL"]}),
    ("workflow = full", [".github/workflows/ci.yml"], {"full": True}),
    ("lockfile = full", ["uv.lock"], {"full": True}),
    ("daemon module = full", ["src/heinzel/modules/system/daemon/_service.py"], {"full": True}),
    (
        "notify module",
        ["src/heinzel/modules/system/notify/_store.py", "tests/unit/modules/notify_recovery_test.py"],
        {
            "full": False,
            "jobs_has": ["test-linux", "coverage", "e2e-web-1", "macos-smoke"],
            "jobs_not": ["e2e-cli"],
            "pytest_has": ["tests/unit/modules/notify_recovery_test.py"],
        },
    ),
    (
        "cli head",
        ["src/heinzel/heads/cli/_overview.py", "tests/unit/heads/cli_overview_test.py"],
        {
            "full": False,
            "jobs_has": ["e2e-cli", "e2e-supervised", "consumers"],
            "pytest_has": ["tests/unit/heads/cli_overview_test.py"],
        },
    ),
    (
        "one unit test",
        ["tests/unit/standards_test.py"],
        {"full": False, "pytest_has": ["tests/unit/standards_test.py"], "jobs_has": ["site-tests"]},
    ),
    (
        "integration test only",
        ["tests/integration/installation_test.py"],
        {
            "full": False,
            "pytest": ["tests/integration/installation_test.py"],
            "jobs_has": ["test-linux"],
            "jobs_not": ["e2e-web-1"],
        },
    ),
    (
        "e2e script",  # of a file whose tests run in four browser lanes
        ["web/e2e/mobile-responsive.mjs"],
        {"full": False, "e2e_lanes": ["web-1", "web-3", "web-4", "web-8"], "jobs_not": ["test-linux"]},
    ),
    (
        "e2e python test",
        ["tests/e2e/web_chat_inside_test.py"],
        {"full": False, "e2e_lanes": ["web-2", "web-3", "web-6", "web-8"]},
    ),
    ("rebalanced e2e", ["tests/e2e/connector_bindings_test.py"], {"full": False, "e2e_lanes": ["web-4"]}),
    ("fifth browser lane", ["tests/e2e/widget_detail_test.py"], {"full": False, "e2e_lanes": ["web-5"]}),
    ("sixth browser lane", ["tests/e2e/scheduled_connected_test.py"], {"full": False, "e2e_lanes": ["web-6"]}),
    ("timed browser lane", ["tests/e2e/look_times_test.py"], {"full": False, "e2e_lanes": ["web-7"]}),
    (
        "desktop",
        ["desktop/src/main.js", "desktop/test/window.test.js"],
        {"full": False, "jobs_has": ["electron"], "jobs_not": ["test-linux", "lint"]},
    ),
    ("conftest = full", ["tests/conftest.py"], {"full": True}),
    ("legacy shared testing module = full", ["src/heinzel/testing.py"], {"full": True}),
    ("shared testing package = full", ["src/heinzel/testing/heads.py"], {"full": True}),
    ("unknown path = full", ["something/new.txt"], {"full": True}),
    (
        "openapi",
        ["web/openapi.json", "web/src/api/schema.d.ts"],
        {"full": False, "jobs_has": ["test-linux", "e2e-web-2"], "vitest": ["ALL"]},
    ),
    (
        "heinzel module",
        ["src/heinzel/modules/heinzel/_autonomous_schedule.py"],
        {
            "full": False,
            "pytest_has": ["tests/unit/modules/autonomous_schedule_test.py"],
            "jobs_has": ["e2e-web-1"],
            "jobs_not": ["e2e-cli", "macos-smoke"],
        },
    ),
    ("empty", [], {"full": False, "jobs": list(affected.JOBS_ALWAYS)}),
    *[
        (
            f"setup gate {path}",  # L12: every driver opens the app through the setup dialog these files gate
            [path],
            {
                "full": False,
                "e2e_lanes_has": [
                    "supervised",
                    "web-1",
                    "web-2",
                    "web-3",
                    "web-4",
                    "web-5",
                    "web-6",
                    "web-7",
                    "web-8",
                    "web-9",
                ],
                "jobs_has": ["macos-e2e", *(f"e2e-web-{n}" for n in range(1, 10)), "e2e-supervised"],
                "jobs_not": ["test-linux"],
            },
        )
        for path in (
            "web/src/onboarding/OnboardingWizard.tsx",
            "web/src/layout/Shell.tsx",
            "web/src/layout/navigation.ts",
            "web/src/lib/navigation.ts",
            "web/src/messages/onboarding.ts",
            "web/e2e/chat-ready.mjs",
        )
    ],
    (
        "a page outside setup keeps the narrow web lanes",
        ["web/src/pages/Home.tsx"],
        {"full": False, "jobs_has": ["e2e-web-1"], "jobs_not": ["macos-e2e", "e2e-supervised"]},
    ),
]


@pytest.fixture(scope="module")
def repo() -> Any:
    return affected.Repo(ROOT)


def test_affected_browser_lanes_match_make_allocation(repo):
    names = " ".join(f"'$(E2E_WEB_{number})'" for number in range(1, 10))
    recipe = f"show-lanes:\n\t@printf '%s\\n' {names}"
    lanes = printed("-f", "Makefile", "-f", "-", "show-lanes", stdin=recipe + "\n")
    first, second, third, fourth, fifth, sixth, seventh, eighth, ninth = [
        set(line.split()) for line in lanes.splitlines()
    ]
    assert set(repo.lanes["web-1"]) == first
    assert set(repo.lanes["web-2"]) == second
    assert set(repo.lanes["web-3"]) == third
    assert set(repo.lanes["web-4"]) == fourth
    assert set(repo.lanes["web-5"]) == fifth
    assert set(repo.lanes["web-6"]) == sixth
    assert set(repo.lanes["web-7"]) == seventh
    assert set(repo.lanes["web-8"]) == eighth
    assert set(repo.lanes["web-9"]) == ninth
    assert "tests/e2e/self_chat_ui_test.py" in repo.lanes["cli"]


def test_a_file_whose_tests_run_in_several_lanes_selects_them_all(repo):
    """A lane left out would skip those tests on a pull request, and nothing would say so."""
    assert repo.lanes_of("tests/e2e/web_ui_test.py") == ["web-1", "web-3", "web-4", "web-8"]
    assert repo.lanes_of("tests/e2e/web_chat_inside_test.py") == ["web-2", "web-3", "web-6", "web-8"]
    assert repo.lanes_of("tests/e2e/pane_close_mobile_test.py") == ["web-2"]
    assert repo.lanes_of("tests/e2e/ui_service_test.py") == ["supervised"]
    assert repo.lanes_of("tests/e2e/no_such_test.py") == []


def problems(got: dict[str, Any], want: dict[str, Any]) -> list[str]:
    found = []
    for key, value in want.items():
        if key.endswith("_has"):
            missing = [v for v in value if v not in got[key[:-4]]]
            if missing:
                found.append(f"{key[:-4]} lacks {missing}")
        elif key.endswith("_not"):
            present = [v for v in value if v in got[key[:-4]]]
            if present:
                found.append(f"{key[:-4]} should not have {present}")
        elif got[key] != value:
            found.append(f"{key} = {got[key]!r}, want {value!r}")
    return found


@pytest.mark.parametrize(("files", "want"), [case[1:] for case in CASES], ids=[case[0] for case in CASES])
def test_selection_matches_the_expectation(repo, files, want):
    got = affected.classify(repo, files)
    assert problems(got, want) == []
    assert not (got["full"] is False and got["pytest"] == ["ALL"]), "pytest ALL without full"


def test_every_e2e_file_has_a_lane(repo):
    files = sorted(str(p.relative_to(ROOT)) for p in (ROOT / affected.E2E_DIR).glob("*_test.py"))
    assert [f for f in files if not repo.lanes_of(f)] == []


def test_the_selector_itself_is_a_script_change_so_it_selects_everything(repo):
    assert affected.classify(repo, ["scripts/affected.py"])["full"] is True


def test_a_mixed_change_with_one_unknown_path_selects_everything(repo):
    got = affected.classify(repo, ["docs/guides/install.md", "something/new.txt"])
    assert got["full"] is True
    assert got["pytest"] == ["ALL"]
    assert got["jobs"] == [*affected.JOBS_ALWAYS, *affected.JOBS_FULL]
    assert any("something/new.txt" in reason for reason in got["reasons"])


def test_a_directory_that_is_not_a_checkout_is_refused(tmp_path):
    with pytest.raises(affected.UnusableRepoError, match="not a core checkout"):
        affected.Repo(tmp_path)


def test_the_cli_prints_json_for_the_repo_it_lives_in():
    out = subprocess.run(
        [sys.executable, "-I", str(ROOT / "scripts/affected.py"), "--json", "docs/guides/install.md"],
        check=True,
        capture_output=True,
        text=True,
        timeout=scaled(60),
    )
    result = json.loads(out.stdout)
    assert result["full"] is False
    assert "site-tests" in result["jobs"]


def test_the_cli_exits_two_for_an_unusable_repo(tmp_path):
    out = subprocess.run(
        [sys.executable, "-I", str(ROOT / "scripts/affected.py"), "--repo", str(tmp_path), "README.md"],
        check=False,
        capture_output=True,
        text=True,
        timeout=scaled(60),
    )
    assert out.returncode == 2
    assert "not a core checkout" in out.stderr


@pytest.mark.parametrize("base", ["--output=/tmp/x", "-p", "main;rm", "a b", ""])
def test_a_base_that_is_not_a_revision_never_reaches_git(base):
    with pytest.raises(SystemExit, match="not a git revision"):
        affected.changed_from_git(ROOT, base)


def test_a_base_that_names_no_commit_is_refused():
    with pytest.raises(SystemExit, match="is not a commit"):
        affected.changed_from_git(ROOT, "no-such-branch-for-affected-test")


def test_a_base_is_diffed_as_its_commit_id():
    assert isinstance(affected.changed_from_git(ROOT, "HEAD"), list)


def test_makefile_variables_are_read_by_line():
    text = "E2E_SUPERVISED := a b\n\tE2E_SUPERVISED := recipe\nOTHER = x\n"
    assert affected.make_variable(text, "E2E_SUPERVISED") == "a b"
    assert affected.make_variable(text, "OTHER") is None


def test_web_imports_are_found_in_each_form():
    text = 'import a from "./a"\nexport { b } from \'./b\'\nconst c = await import("./c")\nimport "./d.css"\n'
    found = sorted(spec for pattern in affected.WEB_IMPORTS for spec in pattern.findall(text))
    assert found == ["./a", "./b", "./c", "./d.css"]
