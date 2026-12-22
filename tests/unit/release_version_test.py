"""A candidate SDK version can become its final release without an extra bump or a downgrade."""

import importlib.util
from pathlib import Path

import pytest

from heinzel.testing import scaled

pytestmark = pytest.mark.unit

spec = importlib.util.spec_from_file_location(
    "release_version", Path(__file__).resolve().parents[2] / "scripts/release_version.py"
)
assert spec
assert spec.loader
release_version = importlib.util.module_from_spec(spec)
spec.loader.exec_module(release_version)


@pytest.mark.parametrize(
    ("current", "suggested", "expected"),
    [
        ("0.9.0", "0.8.2", "0.9.0"),
        ("0.8.1", "0.8.2", "0.8.2"),
        ("0.8.1", "0.9.0", "0.9.0"),
        ("0.9.0", "0.10.0", "0.10.0"),
        ("0.10.0", "0.9.9", "0.10.0"),
    ],
)
def test_reserved_sdk_versions_and_ordinary_releases(current, suggested, expected):
    assert release_version.select_version(current, suggested) == expected


@pytest.mark.parametrize(
    ("current", "suggested", "released", "expected"),
    [
        ("0.9.1", "0.10.0", "0.9.0", "0.9.1"),
        ("0.9.1", "0.9.1", "0.9.0", "0.9.1"),
        ("0.9.0", "0.10.0", "0.9.0", "0.10.0"),
        ("0.9.0", "0.9.1", "0.9.0", "0.9.1"),
    ],
)
def test_explicit_candidate_is_finalized_while_released_versions_advance(current, suggested, released, expected):
    assert release_version.select_version(current, suggested, released) == expected


@pytest.mark.parametrize("invalid", ["v0.9.0", "00.9.0", "0.9.0rc1", "0.9", "../0.9.0"])
def test_noncanonical_release_identity_is_refused(invalid):
    with pytest.raises(ValueError, match="canonical"):
        release_version.select_version(invalid, "0.9.0")


def test_noncanonical_published_identity_is_refused():
    with pytest.raises(ValueError, match="canonical"):
        release_version.select_version("0.9.1", "0.10.0", "v0.9.0")


@pytest.mark.parametrize(
    ("tags", "expected"),
    [
        ("v0.7.30\nv0.9.0\nv0.8.1", "0.9.0"),
        ("v0.9.99\nv0.10.1\nv0.10.0", "0.10.1"),
        ("v0.9.0\nv0.10.0rc1\nv01.0.0\nheinzel-clock/v2.0.0", "0.9.0"),
        ("v0.9.0rc1\nheinzel-clock/v2.0.0", None),
        ("", None),
    ],
)
def test_highest_canonical_core_release_is_selected_from_reachable_tags(tags, expected):
    assert release_version.latest_release(tags) == expected


def test_the_exact_order_is_the_one_of_pep_440():
    from packaging.version import Version

    versions = ["0.9.98", "0.9.99rc1", "0.9.99rc2", "0.9.99rc10", "0.9.99", "0.9.100rc1", "0.10.0rc1", "1.0.0"]
    assert sorted(versions, key=release_version.order_key) == sorted(versions, key=Version) == versions


@pytest.mark.parametrize("wanted", ["0.9.99rc0", "0.9.99RC1", "0.9.99rc01", "0.9.99rc", "1.0rc1", "0.9.99.dev1"])
def test_an_exact_version_is_canonical(wanted):
    with pytest.raises(ValueError, match="no exact version"):
        release_version.check_exact("0.9.98", wanted, "0.9.98")


@pytest.mark.parametrize(
    ("wanted", "used"),
    [
        ("0.9.100", []),
        ("0.9.102", ["v0.9.100", "v0.9.101"]),  # two failed candidates used up their numbers
        ("0.9.101", ["release/v0.9.100"]),
        ("0.9.101rc1", ["v0.9.100"]),
        ("0.10.0", []),
    ],
)
def test_a_gap_is_allowed_for_numbers_that_failed_candidates_used_up(wanted, used):
    assert release_version.check_exact("0.9.99", wanted, "0.9.99", used) == wanted


@pytest.mark.parametrize(
    ("wanted", "used"),
    [
        ("0.9.101", []),  # a slip of the finger is no gap
        ("0.9.102", ["v0.9.101"]),
        ("0.9.101", ["v0.9.100rc1", "app-v0.9.100", "v0.9.100-x"]),  # none of these is the plain number
        ("0.10.1", ["v0.10.0"]),
        ("0.11.0", []),
    ],
)
def test_a_gap_over_a_free_number_is_refused(wanted, used):
    with pytest.raises(ValueError, match="is not \\(a release candidate of\\) the next patch, minor or major"):
        release_version.check_exact("0.9.99", wanted, "0.9.99", used)


@pytest.mark.parametrize(
    ("tags", "branches", "expected"),
    [
        (["v0.9.98", "v0.9.99rc27", "v0.9.99"], [], "0.9.100"),
        (["v0.9.99", "v0.9.100"], [], "0.9.101"),  # 0.9.100 failed: its number is gone
        (["v0.9.99"], ["release/v0.9.100", "release/topic"], "0.9.101"),  # a branch left without its tag
        (["v0.9.99", "v0.9.100rc1-probe", "heinzel-clock/v3.0.0", "nightly-v0.9.120.dev4"], [], "0.9.100"),
        ([], [], "0.0.1"),
    ],
)
def test_a_candidate_takes_the_next_plain_number(tags, branches, expected):
    assert release_version.next_number(tags, branches) == expected


def test_no_plain_candidate_before_the_last_rc_series_is_released():
    with pytest.raises(ValueError, match=r"0\.9\.99 is still a release candidate"):
        release_version.next_number(["v0.9.98", "v0.9.99rc27"], ["release/v0.9.99"])


@pytest.mark.parametrize(
    ("names", "count", "expected"),
    [
        (["v0.9.99", "v0.9.100"], 31, "0.9.101.dev31"),
        (["v0.9.99"], 1, "0.9.100.dev1"),
        (["v0.9.98", "v0.9.99rc27"], 7, "0.9.100.dev7"),
        (["v0.9.99", "release/v0.9.100"], 2, "0.9.101.dev2"),
    ],
)
def test_a_build_sorts_between_the_candidates_around_it(names, count, expected):
    from packaging.version import Version

    build = release_version.next_build(names, count)
    assert build == expected
    assert all(Version(name.removeprefix("release/v").removeprefix("v")) < Version(build) for name in names)
    assert Version(build) < Version(build.partition(".dev")[0])


def test_a_build_is_counted_from_one():
    with pytest.raises(ValueError, match="counted from 1"):
        release_version.next_build(["v0.9.99"], 0)


def test_the_command_line_takes_the_used_numbers_beside_the_merged_tags():
    import subprocess
    import sys

    def run(*arguments):
        return subprocess.run(
            [sys.executable, "-I", str(spec.origin), *arguments],
            capture_output=True,
            text=True,
            check=False,
            timeout=scaled(60),
        )

    done = run("exact", "0.9.99", "0.9.101", "v0.9.99", "v0.9.99\nv0.9.100")
    assert (done.returncode, done.stdout.strip()) == (0, "0.9.101")
    assert "0.9.100 is not used up" in run("exact", "0.9.99", "0.9.101", "v0.9.99", "v0.9.99").stderr
    assert run("next", "v0.9.99\nv0.9.100").stdout.strip() == "0.9.101"
