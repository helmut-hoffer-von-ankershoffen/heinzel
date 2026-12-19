"""Release versions as GitHub's stable channel sees them, for tests that run on main and on an rc release PR."""

from packaging.version import Version


def stable_latest(installed: str) -> str:
    """The Latest release an installation of `installed` sees: itself for a final, the previous final for an rc.

    A release candidate is a GitHub pre-release and never Latest (ADR 0114), so on an rc release PR the live version
    can't be its own Latest; the previous final stands in, which an rc is newer than.
    """
    version = Version(installed)
    if not version.is_prerelease:
        return installed
    major, minor, micro = version.release
    return f"{major}.{minor}.{micro - 1}" if micro else f"{major}.{minor - 1}.0" if minor else f"{major - 1}.0.0"
