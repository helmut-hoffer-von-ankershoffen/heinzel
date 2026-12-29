"""Who signed the desktop app, whether macOS will open it, and honest quarantine handling.

macOS on Apple silicon refuses to run arm64 code without a valid signature. A quarantined bundle whose
signature is missing or broken is reported as "damaged" with only a Move to Trash choice. A bundle with a
valid ad-hoc signature is merely "not notarized": it opens directly when it is not quarantined, and otherwise
macOS offers its standard Open Anyway path in System Settings.

Heinzel downloads the release itself, so macOS adds no quarantine and never asks Apple about the app. The installer
therefore asks itself, whatever vouched for the download: only an app signed with this project's Developer ID and
notarized by Apple is installed (`require_release`). Nothing is ever sealed here: that would hide a changed app.
Nothing here ever launches the app.
"""

import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from heinzel import HeinzelError
from heinzel.heads import _desktop_kept
from heinzel.heads import _desktop_messages as say

_CODESIGN = "/usr/bin/codesign"
_XATTR = "/usr/bin/xattr"
_SPCTL = "/usr/sbin/spctl"
QUARANTINE = "com.apple.quarantine"
AGENT = "Heinzel"
"""The quarantine agent name the installer writes, so only our own mark is ever removed."""
_OUR_MARK = f"0081;00000000;{AGENT};"
_TIMEOUT = 120
_UNREAD = ("Permission denied", "Input/output error", "cannot be read by the verifier")
"""What codesign says with the exit status of a refusal when it could not read a file of the app."""
TEAM = "FTG4WSW86A"
"""The project's team at Apple, as every published app names it. Nothing a user sets changes it."""
_SIGNED_BY_US = (
    "anchor apple generic and certificate 1[field.1.2.840.113635.100.6.2.6] exists"
    f' and certificate leaf[field.1.2.840.113635.100.6.1.13] exists and certificate leaf[subject.OU] = "{TEAM}"'
)
"""Apple's rule for a Developer ID application, with our team."""

type QuarantineState = Literal["none", "ours", "other"]


class DesktopSealError(HeinzelError):
    """The desktop app's signature or quarantine mark is not as it must be."""


class ForeignAppError(DesktopSealError):
    """The downloaded app is not one this project signed and Apple notarized; it is never installed."""

    def __init__(self, reason: str) -> None:
        """Keep `reason` for the log and tell a person what happened."""
        super().__init__(f"The desktop app was refused: {reason}")
        self.reason = reason
        self.problem = say.not_our_app(reason)


def _run(*command: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(  # noqa: S603 - fixed system executables and validated bundle paths
        command, check=False, capture_output=True, text=True, timeout=_TIMEOUT
    )


def _last_line(result: subprocess.CompletedProcess[str]) -> str:
    lines = [line.strip() for line in (result.stderr + result.stdout).splitlines() if line.strip()]
    return lines[-1] if lines else f"exit status {result.returncode}"


def _first_line(result: subprocess.CompletedProcess[str], bundle: Path) -> str:
    """What codesign found, without the temporary folder; the lines after it only name the processor."""
    lines = result.stderr.strip().splitlines()
    return lines[0].removeprefix(f"{bundle}: ") if lines else f"exit status {result.returncode}"


def seal_problem(bundle: Path) -> str | None:
    """Return why the bundle's signature is not valid, or None when `codesign --verify --deep --strict` passes."""
    result = _run(_CODESIGN, "--verify", "--deep", "--strict", str(bundle))
    return None if result.returncode == 0 else _last_line(result)


def _asked(*command: str) -> subprocess.CompletedProcess[str]:
    """`_run` for a verdict.

    Raises:
        CalledProcessError: If the check was killed or could not read the app: it gave none.
    """
    result = _run(*command)
    if result.returncode < 0 or (result.returncode and any(words in result.stderr for words in _UNREAD)):
        raise subprocess.CalledProcessError(result.returncode, command)
    return result


def require_release(bundle: Path) -> None:
    """Refuse an app that this project didn't sign, that changed since, or that Apple didn't notarize.

    It needs no network: a published app carries Apple's ticket (stapled). Gatekeeper's own switch doesn't matter
    either, because the signature is asked and not `spctl`, which accepts everything once someone turned it off.

    Raises:
        ForeignAppError: If any of the three is missing; with a cause if macOS could not check it, which says nothing
            about the app.
    """
    try:
        signed = _asked(_CODESIGN, "--verify", "--deep", "--strict", f"-R={_SIGNED_BY_US}", str(bundle))
        if signed.returncode:
            reason = f"it is not signed by this project, or was changed since ({_first_line(signed, bundle)})."
            raise ForeignAppError(reason)
        notarized = _asked(_CODESIGN, "--verify", f"-R={_SIGNED_BY_US} and notarized", str(bundle))
    except (OSError, subprocess.SubprocessError) as exc:
        reason = f"macOS could not check its signature ({type(exc).__name__})."
        raise ForeignAppError(reason) from exc
    if notarized.returncode:
        reason = f"Apple's notarization of it can't be confirmed ({_first_line(notarized, bundle)})."
        raise ForeignAppError(reason)


def require_download(bundle: Path) -> None:
    """`require_release` for a downloaded app; one that is refused is not kept for another try.

    Raises:
        ForeignAppError: If it is refused.
    """
    try:
        require_release(bundle)
    except ForeignAppError:
        _desktop_kept.forget()
        raise


def foreign(bundle: Path) -> str | None:
    """Why the bundle is not a published app of this project as it was signed; None when it is."""
    try:
        require_release(bundle)
    except ForeignAppError as exc:
        return exc.reason
    return None


def quarantine_state(bundle: Path) -> QuarantineState:
    """Say whether the bundle carries no quarantine, the installer's own mark or someone else's."""
    result = _run(_XATTR, "-p", QUARANTINE, str(bundle))
    if result.returncode:
        return "none"
    fields = result.stdout.strip().split(";")
    return "ours" if len(fields) > 2 and fields[2] == AGENT else "other"  # noqa: PLR2004 - flags;time;agent


def mark_quarantined(bundle: Path) -> None:
    """Mark the bundle as downloaded so macOS asks once before the first open.

    Raises:
        DesktopSealError: If the attribute cannot be written.
    """
    result = _run(_XATTR, "-w", QUARANTINE, _OUR_MARK, str(bundle))
    if result.returncode:
        msg = f"The desktop app could not be marked as downloaded ({_last_line(result)})."
        raise DesktopSealError(msg)


def clear_our_quarantine(bundle: Path) -> bool:
    """Remove the installer's own quarantine mark from the bundle root; never another program's.

    Returns:
        True when our mark was removed.

    Raises:
        DesktopSealError: If our mark is present but cannot be removed.
    """
    if quarantine_state(bundle) != "ours":
        return False
    result = _run(_XATTR, "-d", QUARANTINE, str(bundle))
    if result.returncode:
        msg = f"The desktop app's quarantine mark could not be removed ({_last_line(result)})."
        raise DesktopSealError(msg)
    return True


def gatekeeper_verdict(bundle: Path) -> str:
    """Return the `spctl --assess` verdict line, which never launches the app."""
    return _last_line(_run(_SPCTL, "--assess", "-vv", "--type", "exec", str(bundle)))


@dataclass(frozen=True)
class SealReport:
    """What macOS will make of the installed bundle, in plain words."""

    bundle: Path
    problem: str | None
    quarantine: QuarantineState
    gatekeeper: str
    foreign: str | None = None
    """Why it is no published app of this project, as it was signed; macOS may open it all the same."""

    @property
    def opens(self) -> bool:
        """Whether a double-click opens the app without the 'damaged' refusal."""
        return self.problem is None

    def as_dict(self) -> dict[str, object]:
        """The same facts for scripts and agents."""
        return {
            "app": str(self.bundle),
            "opens": self.opens,
            "signature_problem": self.problem,
            "foreign": self.foreign,
            "quarantine": self.quarantine,
            "gatekeeper": self.gatekeeper,
        }

    def lines(self) -> list[str]:
        """Describe the state for a person, one fact per line."""
        signature = (
            ("Signature: valid." if self.foreign is None else f"Signature: not the published app: {self.foreign}")
            if self.problem is None
            else f"Signature: broken ({self.problem}). macOS will call the app damaged."
        )
        quarantine = {
            "none": "Quarantine: none. A double-click opens the app.",
            "ours": "Quarantine: set by Heinzel. macOS asks once; open it via System Settings, Privacy & Security, "
            "Open Anyway.",
            "other": "Quarantine: set by another program. macOS asks once; open it via System Settings, "
            "Privacy & Security, Open Anyway.",
        }[self.quarantine]
        return [f"App: {self.bundle}", signature, quarantine, f"Gatekeeper assessment: {self.gatekeeper}"]


def inspect_bundle(bundle: Path) -> SealReport:
    """Check signature, quarantine and Gatekeeper's verdict without launching anything."""
    return SealReport(
        bundle, seal_problem(bundle), quarantine_state(bundle), gatekeeper_verdict(bundle), foreign(bundle)
    )
