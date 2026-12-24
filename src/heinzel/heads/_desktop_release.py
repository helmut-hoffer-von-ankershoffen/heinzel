"""Retrieve and verify the desktop assets from the official Core release."""

import hashlib
import re
import shutil
import subprocess
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum
from http.client import HTTPException, HTTPMessage
from pathlib import Path
from typing import IO, Any, Literal, cast, override
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

from pydantic import ConfigDict, Field, TypeAdapter, ValidationError

from heinzel import HeinzelError
from heinzel.heads import _desktop_kept
from heinzel.heads import _desktop_messages as copy
from heinzel.heads._desktop_archive import MAX_ARCHIVE_BYTES
from heinzel.heads._desktop_log import step
from heinzel.heads._desktop_report import SILENT, Advance, Reporter
from heinzel.heads._release_source import ReleaseSourceError, check_release_ref, check_stamp
from heinzel.services.core import _github_limit
from heinzel.spec._model import BaseModel


class DesktopFlavor(StrEnum):
    """The desktop client packaged for a Heinzel release: the native app on a Mac, the Electron app on Linux.

    A Mac can still have hz's Electron app, from a release before hz made only the native one for it. `swift`, the
    earlier name of `native`, still reads as native, so old install records and scripts keep working.
    """

    ELECTRON = "electron"
    NATIVE = "native"

    @classmethod
    def _missing_(cls, value: object) -> "DesktopFlavor | None":
        return cls.NATIVE if value == "swift" else None


NATIVE_MACOS_ONLY = "The native app is macOS only: use --flavor electron here."
NO_ELECTRON_ON_MACOS = "Heinzel no longer makes an Electron app for the Mac: use the native app, --flavor native."


def platform_flavor(asked: DesktopFlavor | None, system: str | None = None) -> DesktopFlavor | None:
    """The flavor for this platform: on macOS the native app (none stays none), elsewhere Electron.

    Raises:
        HeinzelError: If the other platform's app is asked for.
    """
    if (system or sys.platform) == "darwin":
        if asked == DesktopFlavor.ELECTRON:
            raise HeinzelError(NO_ELECTRON_ON_MACOS)
        return asked
    if asked == DesktopFlavor.NATIVE:
        raise HeinzelError(NATIVE_MACOS_ONLY)
    return DesktopFlavor.ELECTRON


REPOSITORY = "helmut-hoffer-von-ankershoffen/heinzel"
# A published release: a final X.Y.Z or a release candidate X.Y.ZrcN, each with its own desktop assets, or a build
# X.Y.Z.devN, which has none. GitHub flags the last two, and a candidate that has a plain number, as pre-releases.
VERSION = re.compile(
    r"(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)(?:rc[1-9][0-9]*|\.dev(?:0|[1-9][0-9]*))?"
)
MANIFEST_NAME = "desktop-swift-artifact-manifest.json"
CORE_MANIFEST_NAME = "artifact-manifest.json"
PROOF_NAME = "provenance.sigstore.json"
ACCEPTANCE_NAME = "acceptance.json"
MAX_MARKER = 4096
API_TIMEOUT = 20
"""Seconds GitHub's API may stay silent before the request counts as stalled."""
DOWNLOAD_TIMEOUT = 30
"""Seconds a release asset download may stay silent before it counts as stalled."""
VERIFY_TIMEOUT = 60
"""Seconds the GitHub CLI may take to verify one attestation."""
ATTEMPTS = 3
RETRY_PAUSE = 1.0
LATER = "Run `hz system update` to look for a newer release, or try again later."
HINT = "Check your network connection and proxy settings, then run hz app install again."
GATEWAY_HINT = "Check https://www.githubstatus.com and your network or proxy, then retry hz app install."


class _Archive(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    name: str
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    size: int = Field(gt=0, le=MAX_ARCHIVE_BYTES)


class _Manifest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    schema_version: Literal[1] = Field(alias="schema")
    version: str
    commit: str = Field(pattern=r"^[0-9a-f]{40}$")
    platform: Literal["darwin"]
    arch: Literal["arm64"]
    archive: _Archive


class _Producer(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    run_id: int = Field(gt=0)
    attempt: int = Field(gt=0)
    source_ref: str
    workflow: str


class _CoreManifest(BaseModel):
    model_config = ConfigDict(strict=True)

    version: str
    commit: str = Field(pattern=r"^[0-9a-f]{40}$")
    producer: _Producer


@dataclass(frozen=True)
class _AssetIdentity:
    tag: str
    identifier: int | None
    """GitHub's number of the asset; None: its API is no other way to it."""
    sha256: str


class _NotFoundError(HeinzelError):
    """GitHub has no such resource."""


class ReleaseGoneError(HeinzelError):
    """This release has no app to download, or not any more: another version of hz is needed, not another try."""


class GitHubLimitError(HeinzelError):
    """GitHub's limit for requests without a login is used up; `until` says when hz asks again (since 1970)."""

    def __init__(self, until: float) -> None:
        """Say so in a sentence a person can act on."""
        super().__init__(_github_limit.sentence(until))
        self.until = until


def _reason(exc: Exception) -> str:
    if isinstance(exc, HTTPError):
        return f"HTTP {exc.code}"
    cause = exc.reason if isinstance(exc, URLError) else exc
    if isinstance(cause, TimeoutError):
        return "no answer in time"
    return str(cause) or type(cause).__name__


def _gateway_timeout(exc: Exception) -> bool:
    return isinstance(exc, HTTPError) and exc.code == 504  # noqa: PLR2004 - HTTP status


def _retrying[T](
    action: Callable[[], T], what: str, reporter: Reporter, *, gateway_fallback: Callable[[], T] | None = None
) -> T:
    """Run a network step; transient failures are retried with a visible note, the rest fail with advice.

    An official asset fallback may take one of the existing attempts after a gateway timeout.

    Raises:
        _NotFoundError: If the primary route answers 404.
        HeinzelError: If GitHub refuses, or the network still fails after the last attempt.
    """
    failure: Exception = TimeoutError()
    current = action
    for attempt in range(1, ATTEMPTS + 1):
        try:
            return current()
        except HTTPError as exc:
            exc.close()
            if exc.code == 404 and current is action:  # noqa: PLR2004 - HTTP status
                raise _NotFoundError(what) from exc
            if exc.code in {401, 403, 429} and current is action:
                msg = (
                    f"GitHub refused {what} (HTTP {exc.code}), probably its limit for requests without a login. "
                    "Wait a few minutes, then run hz app install again."
                )
                raise HeinzelError(msg) from exc
            failure = exc
        except (OSError, HTTPException) as exc:
            failure = exc
        if attempt == ATTEMPTS:
            break
        current, route = action, "retrying"
        if gateway_fallback is not None and _gateway_timeout(failure):
            current, gateway_fallback = gateway_fallback, None
            route = "trying the official GitHub release API"
        reporter.note(f"{what} failed ({_reason(failure)}); {route}, attempt {attempt + 1} of {ATTEMPTS}.")
        time.sleep(RETRY_PAUSE)
    hint = GATEWAY_HINT if _gateway_timeout(failure) else HINT
    msg = f"{what} failed: {_reason(failure)}. {hint}"
    raise HeinzelError(msg) from failure


def _api(resource: str, reporter: Reporter = SILENT) -> dict[str, Any]:
    url = f"https://api.github.com/repos/{REPOSITORY}/{resource}"
    request = Request(url, headers={"Accept": "application/vnd.github+json"})

    if (until := _github_limit.waits_until()) is not None:
        raise GitHubLimitError(until)

    def fetch() -> bytes:
        try:
            with build_opener(_ReleaseRedirects()).open(request, timeout=API_TIMEOUT) as response:
                return cast("bytes", response.read(4 * 1024 * 1024 + 1))
        except HTTPError as exc:
            if (until := _github_limit.refused(exc.code, dict(exc.headers.items()) if exc.headers else None)) is None:
                raise
            exc.close()
            raise GitHubLimitError(until) from None

    data = _retrying(fetch, "Asking GitHub about the release", reporter)
    if len(data) > 4 * 1024 * 1024:
        msg = "The GitHub release identity response is too large."
        raise HeinzelError(msg)
    return TypeAdapter(dict[str, Any]).validate_json(data, strict=True)


def _release_assets(tag: str, names: set[str], reporter: Reporter = SILENT) -> dict[str, _AssetIdentity]:
    try:
        release = _api(f"releases/tags/{tag}", reporter)
    except _NotFoundError as exc:
        msg = f"No desktop app is published for hz {tag.removeprefix('v')} yet: GitHub has no release {tag}. {LATER}"
        raise ReleaseGoneError(msg) from exc
    # A release candidate (`vX.Y.ZrcN`) is published as a GitHub pre-release and carries its own desktop assets,
    # verified like stable's (ADR 0114). A build (`vX.Y.Z.devN`) has none, and nobody asks for one. A plain number
    # flagged pre-release is a candidate for Beta once its acceptance marker is there, and held until then.
    candidate = "rc" in tag or ".dev" in tag or _accepted(tag, release, reporter)
    flagged = release.get("prerelease")
    if (
        release.get("tag_name") != tag
        or release.get("draft") is not False
        or not (flagged is False or (candidate and flagged is True))
    ):
        msg = (
            "The requested desktop release candidate is not published."
            if candidate
            else "The requested desktop release is not published as stable."
        )
        raise HeinzelError(msg)
    assets: dict[str, _AssetIdentity] = {}
    for asset in release["assets"]:
        name = asset["name"]
        if name not in names:
            continue
        identifier, digest = asset["id"], asset["digest"]
        if (
            name in assets
            or type(identifier) is not int
            or identifier <= 0
            or not re.fullmatch(r"sha256:[0-9a-f]{64}", digest)
        ):
            msg = "The official desktop release asset identity is invalid or ambiguous."
            raise HeinzelError(msg)
        assets[name] = _AssetIdentity(tag, identifier, digest.removeprefix("sha256:"))
    if not assets:
        msg = f"No desktop app is published for hz {tag.removeprefix('v')} yet: release {tag} has no macOS app. {LATER}"
        raise HeinzelError(msg)
    if assets.keys() != names:
        msg = "The official release does not provide the complete desktop artifact."
        raise HeinzelError(msg)
    return assets


def _accepted(tag: str, release: dict[str, Any], reporter: Reporter) -> bool:
    """Whether the flagged release `tag` carries an acceptance marker that accepts exactly this version."""
    if release.get("prerelease") is not True or all(asset["name"] != ACCEPTANCE_NAME for asset in release["assets"]):
        return False
    request = Request(f"https://github.com/{REPOSITORY}/releases/download/{tag}/{ACCEPTANCE_NAME}")

    def fetch() -> bytes:
        with build_opener(_ReleaseRedirects()).open(request, timeout=API_TIMEOUT) as response:
            return cast("bytes", response.read(MAX_MARKER + 1))

    data = _retrying(fetch, "Asking GitHub whether the release is accepted", reporter)
    if len(data) > MAX_MARKER:
        return False
    try:
        marker = TypeAdapter(dict[str, Any]).validate_json(data, strict=True)
    except ValidationError:
        return False
    return (
        marker.get("project") == "heinzel"
        and marker.get("version") == tag.removeprefix("v")
        and marker.get("accepted") is True
    )


def _digest(path: Path) -> str:
    with path.open("rb") as source:
        return hashlib.file_digest(source, "sha256").hexdigest()


def _check_producer(core: _CoreManifest, tag: str, reporter: Reporter = SILENT) -> None:
    producer = core.producer
    main = producer.source_ref == "refs/heads/main"
    workflow = ".github/workflows/release-tag.yml" if main else ".github/workflows/publish.yml"
    if producer.source_ref not in {"refs/heads/main", f"refs/tags/{tag}"} or producer.workflow != workflow:
        msg = "The desktop release was built outside the official release workflow."
        raise HeinzelError(msg)
    branch = _api("branches/main", reporter)
    run = _api(f"actions/runs/{producer.run_id}/attempts/{producer.attempt}", reporter)
    tagged = _api(f"commits/{tag}", reporter)
    ancestry = _api(f"compare/{core.commit}...main?per_page=1", reporter)
    if not main and tagged.get("sha") == core.commit and ancestry.get("status") not in {"ahead", "identical"}:
        # A release built from a release branch (ADR 0114): one stamp commit whose parent is on main.
        parent = _check_release_branch(tagged, tag, core.commit, reporter)
        ancestry = _api(f"compare/{parent}...main?per_page=1", reporter)
    if (
        branch.get("protected") is not True
        or tagged.get("sha") != core.commit
        or ancestry.get("status") not in {"ahead", "identical"}
        or run.get("id") != producer.run_id
        or run.get("run_attempt") != producer.attempt
        or run.get("head_sha") != core.commit
        or run.get("path") != workflow
        or run.get("head_branch") != ("main" if main else tag)
        or run.get("repository", {}).get("full_name") != REPOSITORY
        or run.get("event") not in ({"push", "workflow_dispatch"} if main else {"push"})
        or run.get("status") != "completed"
        or run.get("conclusion") != "success"
    ):
        msg = "The desktop release does not match a successful protected Core release."
        raise HeinzelError(msg)


def _check_release_branch(tagged: dict[str, Any], tag: str, commit: str, reporter: Reporter) -> str:
    """The parent of a release-branch stamp (ADR 0114), after the release source rule held for it.

    Raises:
        HeinzelError: The tagged commit is not one stamp on `release/TAG`; its parent's ancestry is the caller's.
    """
    try:
        parent = check_stamp(tagged, tag.removeprefix("v"), lambda resource: _api(resource, reporter))
        try:
            branch = _api(f"branches/release/{tag}", reporter)
        except _NotFoundError:
            branch = {}
        check_release_ref(branch, tag, commit)
    except ReleaseSourceError as exc:
        raise HeinzelError(str(exc)) from exc
    return parent


class _ReleaseRedirects(HTTPRedirectHandler):
    @override
    def redirect_request(
        self, req: Request, fp: IO[bytes], code: int, msg: str, headers: HTTPMessage, newurl: str
    ) -> Request:
        del fp, code, msg, headers
        parsed = urlsplit(newurl)
        if parsed.scheme != "https" or parsed.netloc not in {"github.com", "release-assets.githubusercontent.com"}:
            detail = "The desktop release redirected outside the official asset hosts."
            raise HeinzelError(detail)
        return Request(newurl, method=req.get_method())  # noqa: S310 - official HTTPS host checked above


class _Unfollowed(HTTPRedirectHandler):
    @override
    def redirect_request(
        self, req: Request, fp: IO[bytes], code: int, msg: str, headers: HTTPMessage, newurl: str
    ) -> None:
        del req, fp, code, msg, headers, newurl


def _ignore(amount: int) -> None:
    del amount


def _download(
    target: Path,
    limit: int,
    asset: _AssetIdentity,
    reporter: Reporter = SILENT,
    advance: Advance | None = None,
) -> None:
    url = f"https://github.com/{REPOSITORY}/releases/download/{asset.tag}/{target.name}"
    api_request = Request(
        f"https://api.github.com/repos/{REPOSITORY}/releases/assets/{asset.identifier}",
        headers={"Accept": "application/octet-stream"},
    )
    count: Advance = advance or _ignore

    def fetch(request: str | Request) -> None:
        target.unlink(missing_ok=True)
        sent = 0
        try:
            with (
                build_opener(_ReleaseRedirects()).open(request, timeout=DOWNLOAD_TIMEOUT) as response,
                target.open("xb") as output,
            ):
                remaining = limit
                while chunk := response.read(min(1024 * 1024, remaining + 1)):
                    remaining -= len(chunk)
                    if remaining < 0:
                        msg = "The desktop release asset exceeds the allowed size."
                        raise HeinzelError(msg)  # noqa: TRY301 - aborts the attempt, never retried
                    output.write(chunk)
                    sent += len(chunk)
                    count(len(chunk))
            if request is api_request and _digest(target) != asset.sha256:
                msg = "The desktop release API returned bytes that do not match the published asset."
                raise HeinzelError(msg)  # noqa: TRY301 - an integrity mismatch is never retried
        except Exception:
            count(-sent)
            raise

    def fetch_from_api() -> None:
        with step("install", "release_fallback", tag=asset.tag, asset=target.name):
            fetch(api_request)

    other = None if asset.identifier is None else fetch_from_api
    try:
        _retrying(lambda: fetch(url), f"Downloading {target.name}", reporter, gateway_fallback=other)
    except _NotFoundError as exc:
        version = asset.tag.removeprefix("v")
        msg = f"No desktop app is published for hz {version} yet: {target.name} is missing from its release. {LATER}"
        raise ReleaseGoneError(msg) from exc


def _verify(gh: str, asset: Path, proof: Path, core: _CoreManifest) -> None:
    try:
        result = _run_gh(gh, asset, proof, core)
    except subprocess.TimeoutExpired as exc:
        msg = (
            f"GitHub CLI did not finish verifying {asset.name} within {VERIFY_TIMEOUT} seconds. "
            f"Check your network connection and that `gh auth status` works, then run hz app install again."
        )
        raise HeinzelError(msg) from exc
    producer = core.producer
    invocation = f"https://github.com/{REPOSITORY}/actions/runs/{producer.run_id}/attempts/{producer.attempt}"
    verified = [] if result.returncode else TypeAdapter(list[dict[str, Any]]).validate_json(result.stdout, strict=True)
    if not any(
        entry["verificationResult"]["signature"]["certificate"].get("runInvocationURI") == invocation
        and entry["verificationResult"]["statement"]["predicate"]["runDetails"]["metadata"].get("invocationId")
        == invocation
        for entry in verified
    ):
        lines = result.stderr.decode(errors="replace").strip().splitlines()
        detail = f" GitHub CLI said: {lines[-1]}" if result.returncode and lines else ""
        msg = f"The official desktop release provenance could not be verified.{detail}"
        raise HeinzelError(msg)


def _run_gh(gh: str, asset: Path, proof: Path, core: _CoreManifest) -> subprocess.CompletedProcess[bytes]:
    commit, producer = core.commit, core.producer
    return subprocess.run(  # noqa: S603 - fixed CLI, release asset and validated commit
        [
            gh,
            "attestation",
            "verify",
            str(asset),
            "--bundle",
            str(proof),
            "--repo",
            REPOSITORY,
            "--signer-workflow",
            f"{REPOSITORY}/.github/workflows/publish.yml",
            "--signer-digest",
            commit,
            "--source-digest",
            commit,
            "--source-ref",
            producer.source_ref,
            "--deny-self-hosted-runners",
            "--format",
            "json",
        ],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        check=False,
        timeout=VERIFY_TIMEOUT,
    )


def fetch_archive(
    version: str, directory: Path, reporter: Reporter = SILENT, *, flavor: DesktopFlavor = DesktopFlavor.NATIVE
) -> Path:
    """The authenticated archive of the exact published version in `directory`, asked for and proven only once.

    Raises:
        HeinzelError: If the official release is unavailable, any identity check fails or `flavor` is not the Mac's.
    """
    platform_flavor(flavor, "darwin")
    if (name := _desktop_kept.name(version, flavor)) is not None:
        _refuse_withdrawn(version, name)
        if (kept := _desktop_kept.take(version, flavor, directory)) is not None:
            return kept  # proven before; the installer still checks the app in it
    archive = _fetch_signed(version, directory, reporter) or _fetch_published(version, directory, reporter)
    _desktop_kept.keep(version, flavor, archive)
    return archive


def _refuse_withdrawn(version: str, name: str) -> None:
    """Drop the kept archive when its release is no longer public: github.com's download address says so.

    One request that is not followed and costs none of the API's hourly limit. Any other answer, or none, keeps the
    file: an update must also work without a network.

    Raises:
        ReleaseGoneError: If the release or its archive is gone.
    """
    url = f"https://github.com/{REPOSITORY}/releases/download/v{version}/{name}"
    try:
        with build_opener(_Unfollowed()).open(Request(url, method="HEAD"), timeout=API_TIMEOUT):
            return
    except HTTPError as exc:
        exc.close()
        if exc.code not in {404, 410, 451}:  # a redirect to the storage means that it is there
            return
    except (OSError, HTTPException):
        return
    _desktop_kept.forget()
    msg = f"The desktop app of hz {version} was withdrawn: its release is no longer public. {LATER}"
    raise ReleaseGoneError(msg)


def _fetch_signed(version: str, directory: Path, reporter: Reporter) -> Path | None:
    """The archive the signed channel file names, from github.com; None when no usable file names it.

    The release side proved these very bytes before it signed (docs/CHANNEL_FILE.md), so only the digest is left to
    check: no request to GitHub's API and no GitHub CLI. The name is the one hz builds itself (`_channel_file`).

    Raises:
        HeinzelError: If the download fails or is not what was signed; it is never replaced by a way around the file.
    """
    from heinzel.heads._install_channel import release_source  # noqa: PLC0415 - only when an app is fetched
    from heinzel.kernel import Settings  # noqa: PLC0415 - as above

    if (named := release_source(Settings()).signed_app(version, DesktopFlavor.NATIVE, API_TIMEOUT)) is None:
        return None
    name, sha256, size = named
    archive = directory / name
    with reporter.phase(copy.DOWNLOAD.format(megabytes=size / 1e6), size) as advance:
        _download(archive, size, _AssetIdentity(f"v{version}", None, sha256), reporter, advance)
    with reporter.phase(copy.VERIFY_CHECKSUM):
        if archive.stat().st_size != size or _digest(archive) != sha256:
            archive.unlink()
            msg = "The downloaded desktop bundle differs from the one Heinzelmännchen signed."
            raise HeinzelError(msg)
    return archive


def _fetch_published(version: str, directory: Path, reporter: Reporter) -> Path:
    """Download the exact published version, stable or a release candidate, and authenticate the app and its manifest.

    Raises:
        HeinzelError: If the official release is unavailable or any identity check fails.
    """
    if not VERSION.fullmatch(version):
        msg = "Desktop installation requires a published Heinzel release version."
        raise HeinzelError(msg)
    gh = shutil.which("gh")
    if gh is None:
        msg = (
            "Install GitHub CLI (https://cli.github.com) to verify the desktop release, then run hz app install again."
        )
        raise HeinzelError(msg)
    manifest_path = directory / MANIFEST_NAME
    core_path = directory / CORE_MANIFEST_NAME
    proof = directory / PROOF_NAME
    archive = directory / f"heinzel-desktop-swift-{version}-darwin-arm64.tar.gz"
    paths = (manifest_path, core_path, proof, archive)
    names = {path.name for path in paths}
    tag = f"v{version}"
    try:
        with reporter.phase(copy.RESOLVE.format(tag=tag)):
            assets = _release_assets(tag, names, reporter)
        with reporter.phase(copy.FETCH_MANIFEST):
            _download(manifest_path, 16 * 1024, assets[manifest_path.name], reporter)
            _download(proof, 2 * 1024 * 1024, assets[proof.name], reporter)
            _download(core_path, 32 * 1024, assets[core_path.name], reporter)
            core = _CoreManifest.model_validate_json(core_path.read_bytes())
            manifest = _Manifest.model_validate_json(manifest_path.read_bytes())
            if (
                core.version != version
                or manifest.version != version
                or manifest.commit != core.commit
                or manifest.archive.name != archive.name
            ):
                msg = "The desktop release manifest names a different artifact."
                raise HeinzelError(msg)
        with reporter.phase(copy.VERIFY_MANIFEST):
            _verify(gh, core_path, proof, core)
            _verify(gh, manifest_path, proof, core)
        with reporter.phase(copy.CHECK_PRODUCER):
            _check_producer(core, tag, reporter)
        with reporter.phase(
            copy.DOWNLOAD.format(megabytes=manifest.archive.size / 1e6), manifest.archive.size
        ) as advance:
            _download(archive, manifest.archive.size, assets[archive.name], reporter, advance)
        with reporter.phase(copy.VERIFY_CHECKSUM):
            if archive.stat().st_size != manifest.archive.size or _digest(archive) != manifest.archive.sha256:
                msg = "The downloaded desktop bundle differs from its release manifest."
                raise HeinzelError(msg)
        with reporter.phase(copy.VERIFY_APP):
            _verify(gh, archive, proof, core)
        with reporter.phase(copy.CONFIRM_ASSETS):
            if any(_digest(path) != assets[path.name].sha256 for path in paths) or assets != _release_assets(
                tag, names, reporter
            ):
                msg = "The desktop release assets changed or differ from their published identities."
                raise HeinzelError(msg)
    except (  # an answer of another shape is no release: AttributeError is a field that is null instead of an object
        OSError,
        ValueError,
        KeyError,
        TypeError,
        AttributeError,
        ValidationError,
        subprocess.SubprocessError,
    ) as exc:
        msg = f"Could not retrieve and verify the official desktop bundle for hz {version}: {type(exc).__name__}."
        raise HeinzelError(msg) from exc
    return archive


def version_parts(version: str) -> tuple[int, ...]:
    """The ordering of a release version: X.Y.Z.devN before X.Y.ZrcN before the final X.Y.Z, each by its number."""
    final, build, number = version.partition(".dev")
    if not build:
        final, _, number = version.partition("rc")
    return (*(int(part) for part in final.split(".")), 0 if build else 1 if number else 2, int(number or 0))
