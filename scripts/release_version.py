# /// script
# requires-python = ">=3.15"
# dependencies = []
# ///
"""Finalize a version already used by candidate SDK artifacts without downgrading their public version."""

import re
import sys

FINAL = re.compile(r"(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)")
EXACT = re.compile(r"(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)(?:rc([1-9][0-9]*))?")
"""An exact version given by hand: a final X.Y.Z or a release candidate X.Y.ZrcN (N from 1)."""


def latest_release(tags: str) -> str | None:
    """Select the highest canonical final core release, independent of Git's graph distance."""
    versions = {
        tag[1:]: tuple(int(part) for part in tag[1:].split("."))
        for tag in tags.splitlines()
        if tag.startswith("v") and FINAL.fullmatch(tag[1:])
    }
    return max(versions, key=lambda value: versions[value], default=None)


def select_version(current: str, suggested: str, released: str | None = None) -> str:
    """Finalize a staged candidate or apply the conventional-commit version.

    Raises:
        ValueError: If any version is not a canonical final semantic version.
    """
    versions: dict[str, tuple[int, ...]] = {}
    for value in (current, suggested, *([released] if released else [])):
        if not FINAL.fullmatch(value):
            msg = "Release versions must be canonical final semantic versions"
            raise ValueError(msg)
        versions[value] = tuple(int(part) for part in value.split("."))
    if released and versions[current] > versions[released]:
        return current
    return max((current, suggested), key=lambda value: versions[value])


def order_key(version: str) -> tuple[int, int, int, int, int]:
    """Sort key of an exact version, in the order of PEP 440: X.Y.ZrcN < X.Y.Z < X.Y.(Z+1)rc1.

    Raises:
        ValueError: If the version is not X.Y.Z or X.Y.ZrcN.
    """
    match = EXACT.fullmatch(version)
    if match is None:
        msg = f"{version!r} is no exact version X.Y.Z or X.Y.ZrcN"
        raise ValueError(msg)
    final = match[4] is None
    return int(match[1]), int(match[2]), int(match[3]), int(final), 0 if final else int(match[4])


def check_exact(current: str, wanted: str, released: str | None = None) -> str:
    """The exact version `wanted` if a release may move to it: up from `current`, the next version after `released`.

    `wanted` equal to `current` is the retry of a cut whose tag is missing (release.sh refuses it when the tag exists).
    Above the newest released final, `wanted` (or the final of a release candidate) is its next patch, minor or major.

    Raises:
        ValueError: A version is malformed, or `wanted` goes down, sideways past a release, or skips a version.
    """
    if order_key(wanted) < order_key(current):
        msg = f"{wanted} is lower than the current version {current}"
        raise ValueError(msg)
    if released is None:
        return wanted
    if order_key(wanted) <= order_key(released):
        msg = f"{wanted} is not above the released {released}"
        raise ValueError(msg)
    major, minor, patch, _, _ = order_key(released)
    base = wanted.partition("rc")[0]
    if base not in {f"{major}.{minor}.{patch + 1}", f"{major}.{minor + 1}.0", f"{major + 1}.0.0"}:
        msg = f"{wanted} is not (a release candidate of) the next patch, minor or major after {released}"
        raise ValueError(msg)
    return wanted


if __name__ == "__main__":
    try:
        if sys.argv[1:2] == ["exact"]:
            current, wanted, *tag_lists = sys.argv[2:]
            print(check_exact(current, wanted, latest_release("\n".join(tag_lists))))
        else:
            current, suggested, *tag_lists = sys.argv[1:]
            print(select_version(current, suggested, latest_release("\n".join(tag_lists))))
    except ValueError as error:
        sys.exit(f"error: {error}")
