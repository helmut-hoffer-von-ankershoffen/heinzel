"""What `hz app install`, `uninstall` and `doctor` say to a person, in one place.

Every failure is two lines: what happened, in the person's words (app, folder, download, open), and the one command
or action that fixes it. Internal names stay in the exception's details, shown only with `--details` or HZ_DEBUG=1.
Every folder is a full path with its plain name. Progress is step labels the installer reports, folded into
labelled rows by `install_rows`; code passes facts, never text. Design: the CLI install experience note of
2026-11-07.
"""

import shlex
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from heinzel.heads._desktop_archive import BUNDLE_NAME
from heinzel.heads._desktop_report import Row

# Every message the ownership checks and their recovery print, in one place (the CLI copy is being redesigned).
REPLACE_HINT = (
    "Run hz app install --replace: it moves that app to the Trash (nothing is deleted) and installs a verified copy."
)
MSG_NOT_PRIVATE = "{path} is not a private file owned by this user."
MSG_TOO_LARGE = "{path} is larger than an install record can be."
MSG_ORPHANED = "Found {found} but no app at {bundle}. Run hz app uninstall to clear the stale record."
MSG_NO_RECORD = "{bundle} has no install record ({missing} is missing): it was not installed by hz app install. "
MSG_MISMATCH = "{bundle} is not the copy recorded in {receipt}: it was replaced, restored or copied by hand. "
MSG_FOREIGN = (
    "{target} is already there and was not installed by hz app install. Run hz app install --replace to move it to "
    "the Trash (nothing is deleted) and install a verified copy."
)
MSG_BACKUP_EXISTS = "{backup} is already there; move it away, then run the command again."
MSG_TRASH_FAILED = "Move {bundle} to the Trash in Finder, then run hz app install again ({reason})."
MSG_JOURNAL_KEPT = "{error} An interrupted install left {journal}; it was kept as it is."

APP = "Heinzelmännchen"
BANNED_WORDS = ("bundle", "metadata", "receipt", "binding", "ownership", "journal", "seal", "lock")
"""Words a person never sees in the two lines; they belong under --details."""
MAX_LINE = 110


@dataclass(frozen=True)
class Problem:
    """A failure as the person reads it: what happened, then the one thing to do."""

    happened: str
    action: str

    def lines(self) -> list[str]:
        """The two lines, in order."""
        return [self.happened, self.action]


def plain_name(*, everyone: bool) -> str:
    """The plain name of an Applications folder; `everyone` for the system one."""
    return "for everyone on this Mac" if everyone else "your Applications folder"


def folder(path: Path, *, everyone: bool) -> str:
    """A folder as a full path plus its plain name; `everyone` for the system Applications folder."""
    return f"{path} ({plain_name(everyone=everyone)})"


FORGET_PROMPT = "Forget that install and continue?"
"""Asked in a terminal after the first line of `leftover_install`."""


def leftover_install(applications: Path, *, everyone: bool) -> Problem:
    """An earlier install is recorded, but its app is gone (moved to the Trash by hand)."""
    return Problem(
        f"An earlier install of {APP} is recorded, but the app is gone from {folder(applications, everyone=everyone)}.",
        "Run hz app install --yes, or hz app uninstall, to forget it.",
    )


def forgot_install(backup: Path) -> str:
    """The step row after the old record was set aside."""
    return f"Set aside  old install record ({backup})"


def foreign_copy(app: Path, *, everyone: bool) -> Problem:
    """A copy of the app that hz did not install sits where hz wants to install."""
    return Problem(
        f"There is already a {app.name} in {folder(app.parent, everyone=everyone)} that hz did not install.",
        "Run hz app install --replace to move it to the Trash (nothing is deleted) and install a verified copy.",
    )


REASON_SYMLINK = "it is a link to another place, not the app itself"


def reason_bundle_id(found: str | None, wanted: str) -> str:
    """Another app under the same name: its identifier is not Heinzel's."""
    return f"it is another app (identifier {found or 'unreadable'}, not {wanted})"


def reason_executable(found: str | None, wanted: str) -> str:
    """The app starts another program than Heinzel's."""
    return f"it starts {found or 'no program'}, not {wanted}"


REASON_SIGNATURE = "its signature is broken, so macOS would call it damaged"


def not_genuine(app: Path, reason: str, *, everyone: bool) -> Problem:
    """A copy hz did not install and will not replace unasked, with the reason."""
    return Problem(
        f"The {app.name} in {folder(app.parent, everyone=everyone)} was left alone: {reason}.",
        "Move it out of the folder in Finder, or run hz app install --replace to move it to the Trash.",
    )


def trashed_copy(app: Path, name: str) -> str:
    """The step row after a copy hz did not install was moved to the Trash."""
    return f"Moved      the copy hz did not install from {app.parent} to the Trash as {name}"


def taken_over(app: Path) -> str:
    """The step row after a genuine copy hz did not install was replaced."""
    return f"Kept       the copy that was in {app.parent} until the new app runs; then it goes to the Trash"


def not_trashed(app: Path) -> str:
    """The step row after an uninstall that macOS did not let move the app before to the Trash."""
    return f"Kept       the app you had before, for macOS did not take it into the Trash: {app}"


def not_told_apart(app: Path) -> str:
    """The step row about an app hz replaced and did not delete, for its note of the person's app can't be read."""
    return f"Kept       an app that may be your own, for hz can't read its note about it: {app}"


def trash_failed(app: Path, *, everyone: bool) -> Problem:
    """Such a copy could not be moved."""
    return Problem(
        f"The {app.name} in {folder(app.parent, everyone=everyone)} could not be moved to the Trash.",
        "Move it to the Trash in Finder, then run hz app install again.",
    )


def app_running(applications: Path, *, command: str = "install") -> Problem:
    """The app is open, so it cannot be replaced or removed now."""
    verb = "removed" if command == "uninstall" else "replaced"
    return Problem(
        f"{APP} is open, so the app in {applications} cannot be {verb} right now.",
        f"Quit it, then run hz app {command} again.",
    )


def other_account(app: Path) -> Problem:
    """This account may not replace the app, so it is not even asked to quit."""
    return Problem(
        f"This account may not replace the app in {app.parent}: another account installed it.",
        "Sign in to that account, then run hz app install.",
    )


def restart_deferred(seconds: float = 20.0) -> Problem:
    """The open app did not quit when asked, so it was not replaced and was left open."""
    return Problem(
        f"{APP} is still open after {seconds:g} s, so it was not replaced and was left open.",
        "Quit it, then run hz app install again.",
    )


def restart_refused() -> Problem:
    """The open app refused to quit: somebody came back to it while hz got its update ready."""
    return Problem(
        f"{APP} is in use, so it was not replaced and stays open.",
        "Quit it, then run hz app install again.",
    )


def interrupted(applications: Path, *, everyone: bool) -> Problem:
    """An earlier install stopped halfway and what is on disk no longer matches it."""
    return Problem(
        f"An earlier install into {folder(applications, everyone=everyone)} stopped halfway and cannot be finished "
        "safely.",
        "Run hz app install --details and report what it prints.",
    )


def untrusted_record(path: Path) -> Problem:
    """A file hz keeps about its install has the wrong owner, permissions or size, so hz does not trust it."""
    return Problem(
        f"hz does not trust its install notes at {path}: wrong owner, permissions or size.",
        "Move that file to the Trash, then run hz app install again.",
    )


def unsafe_folder(path: Path) -> Problem:
    """A folder hz would install into is not private to the person (wrong owner, permissions or kind)."""
    return Problem(
        f"hz will not install into {path}: it is not a plain folder that only you can change.",
        "Fix who owns it and who can write to it, then run hz app install again.",
    )


def no_safe_start() -> Problem:
    """The file that keeps two installs from running at once is not what hz expects."""
    return Problem(
        "hz could not start the install safely: a file it needs has the wrong owner or permissions.",
        "Run hz app install --details and report what it prints.",
    )


def not_matching() -> Problem:
    """The app or the files hz keeps about it do not match an install hz made."""
    return Problem(
        "The app in Applications and hz's record of its install do not match, so hz leaves them alone.",
        "Run hz app doctor, or run hz app install --details and report what it prints.",
    )


def bad_archive() -> Problem:
    """The downloaded app is not the Apple silicon app hz expected, so it was not installed."""
    return Problem(
        "The downloaded app is not the Apple silicon app hz expected, so nothing was installed.",
        "Run hz app install again, or run hz app install --details and report what it prints.",
    )


def not_our_app(reason: str) -> Problem:
    """The downloaded app is not signed by this project or not notarized; `reason` says which."""
    return Problem(
        f"The downloaded desktop app was not installed: {reason} Your present app is unchanged.",
        "Try again later. If it is refused again, report what this prints: hz app install --details.",
    )


def not_repaired(reason: str, why: Exception) -> str:
    """Why a changed app stayed as it is."""
    return f"The installed app is not the published one: {reason} It was not repaired, nothing was changed: {why}"


def kept_damaged(reason: str, why: Exception) -> Problem:
    """The published app could not be had for a reason of its own, told beside this, so the changed one stays."""
    return Problem(not_repaired(reason, why), "When that is solved, run hz app doctor --fix again.")


def damaged_without_network(reason: str, why: Exception) -> Problem:
    """GitHub could not be reached, so the changed app stays."""
    return Problem(not_repaired(reason, why), "Check the network, then run hz app doctor --fix again.")


def damaged_without_release(reason: str, why: Exception) -> Problem:
    """That release's app is gone, or not one that may be installed: trying again never helps."""
    advice = "Run hz system update for a newer version of Heinzel, then run hz app install."
    return Problem(not_repaired(reason, why), advice)


def installed_again(version: str, reason: str) -> str:
    """Doctor's line for the one repair of the app itself."""
    return f"The installed app was not the published one: {reason} Installed the published app {version} again."


def isolated_session() -> Problem:
    """The person explicitly opted out of the desktop app for this session."""
    return Problem(
        "The desktop app is disabled for this session.",
        "Run hz ui open to use Heinzel in your browser.",
    )


def needs_apple_silicon() -> Problem:
    """The desktop app is built for Apple silicon Macs only."""
    return Problem(
        "The Heinzelmännchen desktop app needs a Mac with Apple silicon (M1 or newer).",
        "Run hz ui open instead to use Heinzel in your browser.",
    )


NOT_STARTED = "The new Heinzelmännchen app did not start on this Mac."


def did_not_start() -> Problem:
    """The native app that replaced the Electron app did not start on this Mac, so the Electron app is back."""
    return Problem(
        "The new Heinzelmännchen app did not start on this Mac, so the app you had is back.",
        "hz tries its next version by itself. To try this one again, run hz app install --restart.",
    )


def not_put_back(kept: Path | None, trashed: Path | None = None) -> Problem:
    """As `did_not_start`, but the app before could not be put back: it is `kept` where it was, or `trashed` now."""
    where = f"It is still in {kept}. " if kept else f"It is in the Trash, as {trashed.name}. " if trashed else ""
    return Problem(
        "The new Heinzelmännchen app did not start on this Mac, and the app you had could not be put back.",
        f"{where}To try the new one again, run hz app open. Until then, run hz ui open for the browser.",
    )


def needs_stable_hz() -> Problem:
    """The installer only places a released hz and needs to find where it runs."""
    return Problem(
        "The desktop app can only be installed by a released hz that can be found on this Mac.",
        "Install a released hz, then run hz app install again.",
    )


def busy() -> Problem:
    """Another install holds the installer, or a leftover file name is taken."""
    return Problem("Another hz app install seems to be running.", "Wait for it, or run hz app install --details.")


def would_not_open(app: Path) -> Problem:
    """The installed copy's code signature is broken, so macOS would call it damaged; it is not launched."""
    return Problem(
        f"The app at {app} would not open: macOS would say it is damaged.",
        "Run hz app doctor --fix to repair it, then run hz app open again.",
    )


def asks_once() -> str:
    """The installed copy is marked as downloaded, so macOS asks before the first open."""
    return "macOS asks once before it opens this app (Open Anyway in Privacy & Security); hz app doctor explains."


def lost() -> Problem:
    """The install reported success, but the app is not where hz recorded it."""
    return Problem(f"{APP} was installed but cannot be found.", "Run hz app doctor.")


INSTALLING_FIRST = "Not installed yet, installing…"
"""What hz app open says before it installs the app."""


def opened(app: Path) -> str:
    """After hz app open."""
    return f"Opened {app}"


def open_failed(app: Path) -> Problem:
    """MacOS `open` refused the app."""
    return Problem(f"macOS did not open the app at {app}.", "Run hz app doctor to see why.")


# Steps, in the order an install runs them. They are what the installer reports; the CLI folds them into the rows
# below (`install_rows`), so a person sees one Downloading bar and four check-marked rows.
RESOLVE = "Resolving release {tag}"
FETCH_MANIFEST = "Downloading release manifest and provenance"
VERIFY_MANIFEST = "Verifying manifest provenance (GitHub attestation)"
CHECK_PRODUCER = "Checking the release came from the protected build"
DOWNLOAD = "Downloading the desktop app ({megabytes:.0f} MB)"
VERIFY_CHECKSUM = "Verifying checksum"
VERIFY_APP = "Verifying app provenance (GitHub attestation)"
CONFIRM_ASSETS = "Confirming the release assets did not change"
CHECK_RUNNING = "Checking whether the app is running"
EXTRACT = "Extracting the app"
CHECK_BUNDLE = "Checking the app bundle (identifier, version, Apple silicon)"
CHECK_SEAL = "Checking the app's signature and Apple's notarization"
WRITE_RECEIPT = "Writing the install receipt"
VERIFY_INSTALLED = "Verifying the installed app"
WAIT_FOR_LOCK = "Waiting for another Heinzelmännchen install, update or removal to finish..."
_INSTALL_INTO = "Installing into "


def install_into(folder: Path) -> str:
    """The step that moves the app into `folder`."""
    return f"{_INSTALL_INTO}{folder}"


def remove(bundle: Path) -> str:
    """The step that removes the app at `bundle`."""
    return f"Removing {bundle}"


# Rows: a 10-character past-tense label, one fact each.
DOWNLOADING = "Downloading"
VERIFIED = "checksum and build provenance match the GitHub release"
SEALED = "by this project, notarized by Apple; it opens with a double-click"
SEALED_KEEP_QUARANTINE = "by this project, notarized by Apple; marked as downloaded, so macOS asks once"
RECORDED = "hz owns this copy; hz app doctor checks it, hz app uninstall removes it"


def _template(step: str) -> str:
    return step.split("{", 1)[0]


_DOWNLOAD_STEPS = tuple(
    _template(step) for step in (RESOLVE, FETCH_MANIFEST, VERIFY_MANIFEST, CHECK_PRODUCER, DOWNLOAD)
)
_VERIFY_STEPS = (VERIFY_CHECKSUM, VERIFY_APP, CONFIRM_ASSETS, EXTRACT, CHECK_BUNDLE)


def install_rows(*, keep_quarantine: bool) -> Callable[[str], Row | None]:
    """Which row each install step belongs to; steps of no row (the running check) show nothing.

    Returns:
        A function from the installer's step description to its row.
    """
    verified = Row("Verified", VERIFIED)
    rows = {
        **dict.fromkeys(_VERIFY_STEPS, verified),
        CHECK_SEAL: Row("Signed", SEALED_KEEP_QUARANTINE if keep_quarantine else SEALED),
        WRITE_RECEIPT: Row("Installed"),
        VERIFY_INSTALLED: Row("Recorded", RECORDED),
    }

    started = False

    def row(step: str) -> Row | None:
        nonlocal started
        if step.startswith(_DOWNLOAD_STEPS):
            found: Row | None = Row(DOWNLOADING, download=True)
        elif step.startswith(_INSTALL_INTO):
            found = Row("Installed", str(Path(step.removeprefix(_INSTALL_INTO)) / BUNDLE_NAME))
        else:
            found = rows.get(step)
        if step == VERIFY_INSTALLED and not started:
            return None  # an install with nothing to do only checks the app it has: no rows
        started = started or found is not None
        return found

    return row


# Results.
def place(folder: Path, system: Path) -> str:
    """The plain name of an Applications folder."""
    return plain_name(everyone=folder == system)


def _why(folder: Path, system: Path, *, admin: bool) -> str:
    if folder == system:
        return f"{place(folder, system)}; you are an administrator" if admin else place(folder, system)
    if admin:
        return place(folder, system)
    return f"{place(folder, system)}; this account is not an administrator, so {system} would need a password"


def installing(version: str, previous: str | None, folder: Path, system: Path, *, admin: bool) -> str:
    """The first line of an install: what, where (full path and plain name) and why there."""
    why = _why(folder, system, admin=admin)
    if previous is None:
        return f"Installing Heinzelmännchen {version} into {folder} ({why})"
    if previous == version:
        return f"Reinstalling Heinzelmännchen {version} in {folder} ({why})"
    return f"Updating Heinzelmännchen {previous} → {version} in {folder} ({why})"


def current(version: str, bundle: Path) -> str:
    """The only line when the app is already this version."""
    return f"Heinzelmännchen {version} is already installed at {bundle}. Nothing to do."


def not_moved(bundle: Path, system: Path) -> str:
    """Why an app this user may move to `system` stayed at `bundle` this time."""
    return (
        f"It stayed in {bundle.parent} ({place(bundle.parent, system)}): Heinzelmännchen was open, or another "
        f"{bundle.name} is in {system}. Quit it, then run hz app install again."
    )


def done(bundle: Path) -> str:
    """The last line of an install: how to open the app."""
    return f"Done. Open it from Launchpad, or run: open {shlex.quote(str(bundle))}"


def removed(bundle: Path) -> str:
    """After an uninstall, after the check mark."""
    return f"Removed {bundle}"


PROFILE_KEPT = "Your Heinzel profile and settings are kept."


def doctor_app(bundle: Path, system: Path) -> str:
    """Doctor's first line: the app's full path and its folder's plain name."""
    return f"App: {bundle} ({place(bundle.parent, system)}; installed by hz)"


NO_APP_FOR_BUILDS = "Dev builds have no Mac app, and none is installed here. The next candidate or release brings one."
NOT_INSTALLED = "The Heinzelmännchen desktop app is not installed."
NOT_INSTALLED_FOR_DOCTOR = "The Heinzel desktop app is not installed. Run hz app install."
LOST = "The desktop app was installed but cannot be found. Run hz app doctor."
DEFERRED = "Quit the Heinzel desktop app, then run hz app install again."
DOCTOR_FIX = "Run hz app doctor --fix to repair it."

# Failures: a headline; the detail comes from the step that failed.
CANCELLED_INSTALL = "Cancelled. Nothing was installed; run hz app install to try again."
CANCELLED_UNINSTALL = "Cancelled. The app was left as it was."
INSTALL_FAILED = "Desktop installation failed."
UNINSTALL_FAILED = "Desktop uninstall failed."
CHECK_FAILED = "Desktop check failed."
UPDATE_FAILED = "Desktop update failed."
