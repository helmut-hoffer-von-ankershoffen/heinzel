"""On edge, an attested first-party plugin release installs at once; everything else waits (ADR 0137, 13 Dec)."""

import base64
import json
from datetime import UTC, datetime, timedelta

import pytest

from heinzel.kernel import CorePin, Installation, PluginRelease
from heinzel.modules.system.updater import _plugin_attestation as attestation
from heinzel.modules.system.updater._plugin_releases import PyPIPluginReleases
from heinzel.modules.system.updater._schedule_policy import AgeGate

pytestmark = pytest.mark.unit
NAME = "heinzel-weather"
WHEEL, SDIST = "1" * 64, "2" * 64
UPLOADED = datetime(2026, 12, 13, 9, 0, tzinfo=UTC)
NOW = UPLOADED + timedelta(minutes=4)
REPOSITORY = "https://github.com/helmut-hoffer-von-ankershoffen/heinzel-plugins"
API = "repos/helmut-hoffer-von-ankershoffen/heinzel-plugins"


class Receipt(Installation):
    def __init__(self):
        """Only what announcing reads: the plugin pins and their versions."""

    def plugin_pins(self):
        return [CorePin("index", NAME)]

    def installed_versions(self, names):
        return {NAME: "0.4.0"} if NAME in names else {}


def pypi(*digests, uploaded=UPLOADED):
    """PyPI's JSON for `heinzel-weather` 0.5.0 with files of `digests`, uploaded at `uploaded`."""
    files = [{"upload_time_iso_8601": uploaded.isoformat(), "yanked": False, "digests": {"sha256": d}} for d in digests]

    def fetch(url, timeout):
        if url.endswith("/0.5.0/json"):
            return {"urls": files, "info": {"requires_dist": []}}
        return {"releases": {"0.4.0": files, "0.5.0": files}}

    return fetch


def statement(digest, **changes):
    """The SLSA v1 statement `actions/attest-build-provenance` writes in the plugin release workflow."""
    workflow = {"ref": "refs/heads/main", "repository": REPOSITORY, "path": ".github/workflows/release.yml"}
    workflow.update(changes.pop("workflow", {}))
    made = {
        "_type": "https://in-toto.io/Statement/v1",
        "subject": [{"name": f"{NAME}-0.5.0.whl", "digest": {"sha256": changes.pop("subject", digest)}}],
        "predicateType": changes.pop("predicate_type", "https://slsa.dev/provenance/v1"),
        "predicate": {
            "buildDefinition": {
                "buildType": "https://actions.github.io/buildtypes/workflow/v1",
                "externalParameters": {"workflow": workflow},
                "internalParameters": {
                    "github": {
                        "runner_environment": changes.pop("runner", "github-hosted"),
                        "repository_id": changes.pop("repository_id", "1438605731"),
                        "repository_owner_id": changes.pop("owner_id", "1826050"),
                    }
                },
                "resolvedDependencies": [{"uri": changes.pop("source", f"git+{REPOSITORY}@refs/heads/main")}],
            },
            "runDetails": {
                "builder": {
                    "id": changes.pop("builder", f"{REPOSITORY}/.github/workflows/release.yml@refs/heads/main")
                },
                "metadata": {"invocationId": changes.pop("invocation", f"{REPOSITORY}/actions/runs/1/attempts/1")},
            },
        },
    }
    assert not changes
    return made


def bundle(made, payload_type="application/vnd.in-toto+json"):
    payload = base64.b64encode(json.dumps(made).encode()).decode()
    return {"bundle": {"dsseEnvelope": {"payloadType": payload_type, "payload": payload, "signatures": [{}]}}}


class GitHub:
    """The first-party plugin repository's Release and attestation store, by API path."""

    def __init__(self, *assets, attested=None, draft=False, prerelease=False):
        self.asked = []
        self.answers = {
            f"{API}/releases/tags/{NAME}/v0.5.0": {
                "draft": draft,
                "prerelease": prerelease,
                "published_at": UPLOADED.isoformat(),
                "assets": [{"name": f"file-{d[:4]}", "digest": f"sha256:{d}"} for d in assets],
            }
        }
        for digest, entries in (
            attested if attested is not None else {d: [bundle(statement(d))] for d in assets}
        ).items():
            self.answers[f"{API}/attestations/sha256:{digest}"] = {"attestations": entries}

    def __call__(self, path):
        self.asked.append(path)
        key = path.split("?")[0]
        if key not in self.answers:
            raise LookupError(path)
        return self.answers[key]


def news(github, *, edge=True, fetch=None):
    releases = PyPIPluginReleases(Receipt(), fetch or pypi(WHEEL, SDIST), github=github, requires=lambda name: [])
    return releases.announceable(5.0, AgeGate(24, NOW, edge=edge))


def test_on_edge_an_attested_first_party_release_is_announced_at_once():
    found = news(GitHub(WHEEL, SDIST))
    assert found.releases == {NAME: PluginRelease("0.5.0", UPLOADED, attested_until=UPLOADED)}
    assert found.held == []  # no "not accepted yet" line for a release that moves now


def test_on_edge_a_third_party_release_waits_the_minimum_age():
    github = GitHub()
    github.answers.clear()  # the first-party repository never released it
    found = news(github)
    assert found.releases == {}
    assert found.held == [f"{NAME} 0.5.0 is not accepted yet: automatic updates install it from 2026-12-14 09:00 UTC."]


def test_on_stable_a_first_party_release_waits_and_no_attestation_is_asked():
    github = GitHub(WHEEL, SDIST)
    found = news(github, edge=False)
    assert found.releases == {}
    assert len(found.held) == 1
    assert github.asked == []


def test_on_edge_a_release_already_old_enough_is_not_asked_about_its_attestation():
    github = GitHub()
    found = news(github, fetch=pypi(WHEEL, uploaded=NOW - timedelta(days=2)))
    assert list(found.releases) == [NAME]
    assert github.asked == []


@pytest.mark.parametrize(
    "attested",
    [
        pytest.param({}, id="none"),
        pytest.param({WHEEL: [bundle(statement(WHEEL))]}, id="sdist-unattested"),
        pytest.param({WHEEL: [bundle(statement(SDIST))], SDIST: [bundle(statement(SDIST))]}, id="other-file"),
        pytest.param(
            {d: [bundle(statement(d, workflow={"path": ".github/workflows/other.yml"}))] for d in (WHEEL, SDIST)},
            id="other-workflow",
        ),
        pytest.param(
            {d: [bundle(statement(d, workflow={"ref": "refs/heads/feature"}))] for d in (WHEEL, SDIST)},
            id="other-ref",
        ),
        pytest.param(
            {
                d: [bundle(statement(d, workflow={"repository": "https://github.com/someone-else/heinzel-plugins"}))]
                for d in (WHEEL, SDIST)
            },
            id="other-repository",
        ),
        pytest.param({d: [bundle(statement(d, runner="self-hosted"))] for d in (WHEEL, SDIST)}, id="self-hosted"),
        pytest.param({d: [bundle(statement(d, repository_id="1"))] for d in (WHEEL, SDIST)}, id="other-repository-id"),
        pytest.param({d: [bundle(statement(d, owner_id="1"))] for d in (WHEEL, SDIST)}, id="other-owner-id"),
        pytest.param(
            {d: [bundle(statement(d, source="git+https://github.com/x/y@refs/heads/main"))] for d in (WHEEL, SDIST)},
            id="other-source",
        ),
        pytest.param(
            {d: [bundle(statement(d, invocation="https://github.com/x/y/actions/runs/1"))] for d in (WHEEL, SDIST)},
            id="other-run",
        ),
        pytest.param(
            {
                d: [bundle(statement(d, builder=f"{REPOSITORY}/.github/workflows/x.yml@refs/heads/main"))]
                for d in (WHEEL, SDIST)
            },
            id="other-builder",
        ),
        pytest.param(
            {d: [bundle(statement(d, predicate_type="https://spdx.dev/Document/v2.3"))] for d in (WHEEL, SDIST)},
            id="sbom-not-provenance",
        ),
        pytest.param({d: [bundle(statement(d), payload_type="text/plain")] for d in (WHEEL, SDIST)}, id="payload-type"),
        pytest.param(
            {
                d: [{"bundle": {"dsseEnvelope": {"payloadType": "application/vnd.in-toto+json", "payload": "%%"}}}]
                for d in (WHEEL, SDIST)
            },
            id="not-base64",
        ),
        pytest.param(
            {d: [{"bundle": None, "bundle_url": "https://example.test/b"}] for d in (WHEEL, SDIST)}, id="no-bundle"
        ),
    ],
)
def test_on_edge_a_release_without_a_verified_attestation_waits_the_minimum_age(attested):
    found = news(GitHub(WHEEL, SDIST, attested=attested))
    assert found.releases == {}
    assert len(found.held) == 1
    assert "not accepted yet" in found.held[0]


@pytest.mark.parametrize("flag", ["draft", "prerelease"])
def test_on_edge_a_draft_or_pre_release_github_release_is_never_eligible_at_once(flag):
    found = news(GitHub(WHEEL, SDIST, **{flag: True}))
    assert found.releases == {}


def test_on_edge_pypi_files_the_github_release_does_not_have_wait():
    found = news(GitHub(WHEEL), fetch=pypi(WHEEL, SDIST))
    assert found.releases == {}


def test_an_unreadable_attestation_store_counts_as_no_proof():
    def broken(path):
        if "/attestations/" in path:
            msg = "rate limited"
            raise OSError(msg)
        return GitHub(WHEEL)(path)

    assert attestation.attested(broken, WHEEL) is False
    assert attestation.attested(lambda path: ["not", "a", "dict"], WHEEL) is False
    assert attestation.attested(lambda path: {"attestations": [bundle(statement(WHEEL))]}, WHEEL) is True


def test_the_attestation_query_asks_for_one_full_page_of_provenance_only():
    github = GitHub(WHEEL)
    attestation.attested(github, WHEEL)
    assert github.asked == [
        f"{API}/attestations/sha256:{WHEEL}?per_page=100&predicate_type=https%3A%2F%2Fslsa.dev%2Fprovenance%2Fv1"
    ]


def test_the_cutoff_is_the_last_checked_upload_and_a_release_without_upload_times_waits():
    later = UPLOADED + timedelta(seconds=7)
    files = [
        {"upload_time_iso_8601": t.isoformat(), "yanked": False, "digests": {"sha256": d}}
        for t, d in ((UPLOADED, WHEEL), (later, SDIST))
    ]
    releases = PyPIPluginReleases(
        Receipt(), lambda url, timeout: {"urls": files}, github=GitHub(WHEEL, SDIST), requires=lambda n: []
    )
    assert releases.attested_until(NAME, "0.5.0", 5.0) == later
    files[0] = {**files[0], "upload_time_iso_8601": "garbage"}
    assert releases.attested_until(NAME, "0.5.0", 5.0) is None


def test_a_plan_carries_the_cutoff_of_an_at_once_plugin_only(tmp_path):
    from heinzel.modules.system.updater._announced import cutoffs

    stamped = [
        "heinzel-weather@2026-12-13T09:00:00.400+00:00",
        "heinzel-maps@2026-12-13T09:00:00+00:00",
        "bad@x",
        "other@2026-12-13T09:00:00+00:00",
    ]
    found = cutoffs(stamped, ["heinzel-weather==0.5.0", "heinzel-maps==1.0.0", "bad==1"])
    assert found == {
        "heinzel-weather": datetime(2026, 12, 13, 9, 0, 1, tzinfo=UTC),
        "heinzel-maps": datetime(2026, 12, 13, 9, 0, tzinfo=UTC),
    }
    assert (
        cutoffs(["heinzel-weather@2026-12-13T09:00:00"], ["heinzel-weather==0.5.0"]) == {}
    )  # no zone: dropped, closed
