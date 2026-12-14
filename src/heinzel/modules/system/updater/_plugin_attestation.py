"""Whether a plugin file was built by the plugin repository's own release workflow (ADR 0137, amended 13 Dec).

On the edge channel, a first-party plugin release installs at once instead of after the plugins' minimum age, but only
when every file PyPI has of it carries a build provenance attestation that the release workflow of the first-party
plugin repository made: `actions/attest-build-provenance` in `heinzel-plugins`' `release.yml`, run on `main` on a
runner GitHub hosts. The attestation is read from GitHub's attestation store of that repository, by the file's
SHA-256, and its in-toto statement must name exactly that file, that repository, that workflow, that ref and a hosted
runner. Anything else, or anything that can't be read, is no proof: the release waits for the minimum age.

What this proves, and what it does not: the statement is read, but its Sigstore signature and certificate are NOT
verified here, so the workflow, ref, runner, repository and builder fields are only what the statement's writer wrote.
GitHub's API does not vouch for them: anyone with write access to the repository can store any attestation there (an
unsigned, hand-written statement passes `attested`). The gate therefore means "PyPI has these files AND someone with
write access to the plugin repository published a Release with them and stored a statement for them", not "the release
workflow built them". Verifying the signature and certificate chain on the Mac (`gh attestation verify`) is planned and
is what will make these fields authenticated; until then the path is for the owner's Macs on edge only. Immutable
releases for the plugin repository are a planned owner setting (a Release's assets can be changed today).
"""

import base64
import binascii
import json
import urllib.parse
from collections.abc import Callable
from typing import Any, cast

type JsonGetter = Callable[[str], Any]
"""Reads the GitHub API by path (`repos/o/r/...`); `plugin._sources.github_getter`, which this context can't import."""

OWNER = "helmut-hoffer-von-ankershoffen"
REPOSITORY = "heinzel-plugins"
"""The first-party plugin repository whose release workflow attests every file it publishes."""
WORKFLOW = ".github/workflows/release.yml"
"""The workflow that builds, attests and publishes a plugin release."""
REF = "refs/heads/main"
"""The plugin release workflow publishes only when dispatched on `main`."""
OWNER_ID = "1826050"
REPOSITORY_ID = "1438605731"
"""GitHub's numeric ids of the owner and the plugin repository: a renamed or recreated one has other ids."""
PROVENANCE = "https://slsa.dev/provenance/v1"
BUILD_TYPE = "https://actions.github.io/buildtypes/workflow/v1"
IN_TOTO = "application/vnd.in-toto+json"
HOSTED = "github-hosted"
MAX_ATTESTATIONS = 100
"""At most this many attestations of one file are read: one page, the most GitHub gives."""

BASE = f"repos/{OWNER}/{REPOSITORY}"
"""The GitHub API path of the first-party plugin repository."""


def attested(github: JsonGetter, digest: str) -> bool:
    """Whether a stored statement says the first-party plugin release workflow built the file with SHA-256 `digest`.

    The signature is not verified (see the module text): this checks what the statement says, written by someone
    with write access to the plugin repository, not that the workflow ran. Fail closed: a missing attestation, an
    unreadable answer, a statement for another file, repository, workflow, ref or runner, and any error reading
    GitHub count as no proof.
    """
    try:
        answer: object = github(
            f"{BASE}/attestations/sha256:{urllib.parse.quote(digest)}"
            f"?per_page={MAX_ATTESTATIONS}&predicate_type={urllib.parse.quote(PROVENANCE, safe='')}"
        )
    except (OSError, ValueError, LookupError):
        return False
    items = cast("dict[str, Any]", answer).get("attestations") if isinstance(answer, dict) else None
    if not isinstance(items, list):
        return False
    return any(_proves(entry, digest) for entry in cast("list[object]", items)[:MAX_ATTESTATIONS])


def _proves(entry: object, digest: str) -> bool:
    """Whether one attestation's statement says the release workflow built the file `digest`."""
    bundle = cast("dict[str, Any]", entry).get("bundle") if isinstance(entry, dict) else None
    envelope = cast("dict[str, Any]", bundle).get("dsseEnvelope") if isinstance(bundle, dict) else None
    if not isinstance(envelope, dict):
        return False
    item = cast("dict[str, Any]", envelope)
    payload = item.get("payload")
    if item.get("payloadType") != IN_TOTO or not isinstance(payload, str):
        return False
    try:
        statement: object = json.loads(base64.b64decode(payload, validate=True))
    except (binascii.Error, ValueError):
        return False
    return isinstance(statement, dict) and statement_proves(cast("dict[str, Any]", statement), digest)


def statement_proves(statement: dict[str, Any], digest: str) -> bool:
    """Whether an in-toto SLSA v1 statement names the file `digest` as built by the first-party release workflow."""
    if statement.get("predicateType") != PROVENANCE:
        return False
    subjects = statement.get("subject")
    if not isinstance(subjects, list) or not any(
        isinstance(subject, dict) and cast("dict[str, Any]", subject).get("digest") == {"sha256": digest}
        for subject in cast("list[object]", subjects)
    ):
        return False
    predicate = _dict(statement.get("predicate"))
    definition = _dict(predicate.get("buildDefinition"))
    workflow = _dict(_dict(definition.get("externalParameters")).get("workflow"))
    github = _dict(_dict(definition.get("internalParameters")).get("github"))
    details = _dict(predicate.get("runDetails"))
    builder = _dict(details.get("builder"))
    invocation = _dict(details.get("metadata")).get("invocationId")
    repository = f"https://github.com/{OWNER}/{REPOSITORY}"
    sources = definition.get("resolvedDependencies")
    return (
        definition.get("buildType") == BUILD_TYPE
        and workflow == {"ref": REF, "repository": repository, "path": WORKFLOW}
        and github.get("runner_environment") == HOSTED
        and github.get("repository_id") == REPOSITORY_ID
        and github.get("repository_owner_id") == OWNER_ID
        and builder.get("id") == f"{repository}/{WORKFLOW}@{REF}"
        and isinstance(invocation, str)
        and invocation.startswith(f"{repository}/actions/runs/")
        and isinstance(sources, list)
        and any(
            isinstance(source, dict) and cast("dict[str, Any]", source).get("uri") == f"git+{repository}@{REF}"
            for source in cast("list[object]", sources)
        )
    )


def _dict(value: object) -> dict[str, Any]:
    return cast("dict[str, Any]", value) if isinstance(value, dict) else {}
