# /// script
# requires-python = ">=3.15"
# dependencies = []
# ///
"""Keep the newest stable release where installed versions of hz look for it.

hz 0.9.66 to 0.9.98 look for it on the first page of the public release list only, 30 releases in at most 1,000,000
bytes. Thirty candidates before it, or long notes, and `hz system update` finds no release and changes nothing. These
versions are out there, so the page has to fit them.

After an accepted release (release-tail.yml, job `verdict`) this reads the page as they do. When the newest stable
release stands behind place LAST_PLACE or the page has more than WANTED_BYTES, it turns superseded candidates into
drafts, oldest first, until both hold. A draft is not on the public list; its tag, its files and its wheel on PyPI stay,
and `gh release edit TAG --draft=false` brings it back. Nothing is ever deleted. These always stay public:

- every release that is not a candidate: stable ones, and builds, which `dev_build.py tidy` looks after;
- the newest KEEP candidates;
- the newest two accepted ones, so that there is one to go back to, and the newest accepted one that is old enough to be
  promoted (`release_promote.py`);
- whatever the channel file online now names (`release_feed.py`): the next file would call it withdrawn.

Then it measures again, once GitHub's copy of the page is renewed, and fails when an installed version could still not
read the stable release.
"""

from __future__ import annotations

import base64
import importlib.util
import json
import sys
import time
import urllib.error
import urllib.request
from datetime import UTC, datetime, timedelta
from http import HTTPStatus
from pathlib import Path
from typing import Any

PLACES = 30
LAST_PLACE = 20
WANTED_BYTES = 850_000
MOST_BYTES = 950_000
"""An installed hz refuses 1,000,000."""
KEEP = 10
ACCEPTED_KEPT = 2
PROMOTED_AFTER = timedelta(hours=24)
LISTED_PAGES, LISTED = 3, 100
PAUSES = (75, 60, 60)
"""Seconds before each new look at the page: GitHub keeps its public copy for about a minute."""
CHANNELS = "channels"
READER = {"User-Agent": "heinzel/0.9.98", "Accept": "application/vnd.github+json"}
"""What an installed hz sends. To curl's own name GitHub answers with line breaks, a fifth more bytes."""
UNREADABLE = (RuntimeError, OSError, LookupError, ValueError, TypeError)

type Release = dict[str, Any]


def load_chain() -> Any:  # noqa: ANN401 - a reviewed sibling script, loaded by path
    """`scripts/release_chain.py`: its readers, its order of versions and its check of an acceptance marker.

    Raises:
        RuntimeError: It cannot be loaded.
    """
    spec = importlib.util.spec_from_file_location("_release_page_chain", Path(__file__).with_name("release_chain.py"))
    if spec is None or spec.loader is None:  # pragma: no cover - a file path always has a source loader
        msg = "scripts/release_chain.py cannot be loaded"
        raise RuntimeError(msg)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


chain = load_chain()


def version(release: Release) -> str:
    """The version a release's tag names."""
    return str(release.get("tag_name")).removeprefix("v")


def is_stable(release: Release) -> bool:
    """A published X.Y.Z that is no pre-release."""
    return release.get("prerelease") is False and chain.FINAL.fullmatch(version(release)) is not None


def is_candidate(release: Release) -> bool:
    """A public pre-release X.Y.ZrcN or, under its plain number, X.Y.Z; never a build."""
    return (
        release.get("draft") is False
        and release.get("prerelease") is True
        and chain.VERSION.fullmatch(version(release)) is not None
    )


def order(release: Release) -> Any:  # noqa: ANN401 - the chain's sort key
    """The order of candidates and stable releases by version."""
    return chain.vkey(version(release))


def size(releases: list[Release]) -> int:
    """The bytes of GitHub's answer with these releases."""
    return len(json.dumps(releases, separators=(",", ":"), ensure_ascii=False).encode())


def place(releases: list[Release]) -> int:
    """The place of the newest stable release, from 1; behind the last one when there is none."""
    newest = max((row for row in releases if is_stable(row)), key=order, default=None)
    return len(releases) + 1 if newest is None else releases.index(newest) + 1


# ------------------------------------------------------------------------------------------------ reading
def listing() -> list[Release]:
    """The newest public releases, in GitHub's order: the signed-in answer without its drafts.

    Raises:
        TypeError: An answer is no list.
    """
    found: list[Release] = []
    for page in range(1, LISTED_PAGES + 1):
        rows = chain.get(f"releases?per_page={LISTED}&page={page}")
        if not isinstance(rows, list):
            msg = "cannot read the releases"
            raise TypeError(msg)
        found += [row for row in rows if row.get("draft") is False]
        if len(rows) < LISTED:
            break
    return found


def public_page() -> tuple[list[Release], int]:
    """The first page and its bytes, as an installed hz gets it: without a token.

    A hosted machine shares its address, whose anonymous requests may be used up. The signed-in answer without its
    drafts has the same bytes.

    Raises:
        HTTPError: GitHub answers with another error.
    """
    url = f"https://api.github.com/repos/{chain.REPOSITORY}/releases?per_page={PLACES}"
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers=READER), timeout=60) as answer:
            body = answer.read()
    except urllib.error.HTTPError as error:
        error.close()
        if error.code not in {HTTPStatus.FORBIDDEN, HTTPStatus.TOO_MANY_REQUESTS}:
            raise
        chain.say("note: no anonymous requests left on this address; measured from the signed-in list without drafts")
        rows = listing()[:PLACES]
        return rows, size(rows)
    return json.loads(body), len(body)


def named_by_channel_file() -> set[str]:
    """The tags that the channel file online now offers; none when there is no such file."""
    if chain.get(f"releases/tags/{CHANNELS}") is None:
        return set()
    url = f"https://github.com/{chain.REPOSITORY}/releases/download/{CHANNELS}/channels.json"
    content = json.loads(base64.b64decode(json.loads(chain.fetch(url))["payload"], validate=True))
    offers = [*content["channels"].values(), *content.get("earlier", [])]
    return {f"v{offer['version']}" for offer in offers if offer}


# ------------------------------------------------------------------------------------------------ deciding
def kept(public: list[Release], named: set[str], now: datetime) -> set[str]:
    """The tags of the candidates that stay public; one whose marker cannot be read is among them."""
    candidates = sorted((row for row in public if is_candidate(row)), key=order, reverse=True)
    keep = named | {row["tag_name"] for row in candidates[:KEEP]}
    accepted, promotable = 0, False
    for row in candidates:
        if accepted >= ACCEPTED_KEPT and promotable:
            break
        try:
            marker = chain.marker_of(row)
        except chain.ChainError as error:
            chain.say(f"note: {row['tag_name']} stays: {error}")
            keep.add(row["tag_name"])
            continue
        if not (marker and marker["accepted"]):
            continue
        old = now - datetime.fromisoformat(str(row["published_at"])) >= PROMOTED_AFTER
        if accepted < ACCEPTED_KEPT or old:
            keep.add(row["tag_name"])
        accepted, promotable = accepted + 1, promotable or old
    return keep


def superseded(public: list[Release], keep: set[str]) -> list[Release]:
    """The candidates to hide, oldest first: as few as make the page fit, or all that may go."""
    left, hidden = list(public), list[Release]()
    while True:
        at = place(left)
        before = left[:at] if LAST_PLACE < at <= len(left) else []
        page = left[:PLACES] if size(left[:PLACES]) > WANTED_BYTES else []
        free = [[row for row in rows if is_candidate(row) and row["tag_name"] not in keep] for rows in (before, page)]
        if not (choices := free[0] or free[1]):
            return hidden
        oldest = min(choices, key=order)
        left.remove(oldest)
        hidden.append(oldest)


def hide(release: Release) -> None:
    """Turn one candidate into a draft.

    Raises:
        ChainError: GitHub shows something else under this id now, or refused.
    """
    path, tag = f"releases/{release['id']}", release["tag_name"]
    fresh = chain.get(path) or {}
    if fresh.get("tag_name") != tag or not is_candidate(fresh):
        msg = f"{tag} is no public candidate any more"
        raise chain.ChainError(msg)
    answer = chain.run(["gh", "api", "--method", "PATCH", f"repos/{chain.REPOSITORY}/{path}", "-F", "draft=true"])
    if json.loads(answer).get("draft") is not True:
        msg = f"{tag} is still public"
        raise chain.ChainError(msg)


def fault(page: list[Release], measured: int, last_place: int, most_bytes: int) -> str:
    """What is wrong with the page; "" when it is fine."""
    found = []
    if (at := place(page)) > last_place:
        found.append(f"the newest stable release is not among the first {last_place} of {len(page)} releases")
    if measured > most_bytes:
        found.append(f"the page has {measured:,} bytes, more than {most_bytes:,}")
    if not found:
        chain.say(f"ok   the newest stable release is number {at}, the page has {measured:,} bytes")
    return " and ".join(found)


def main() -> int:
    """Look, hide what is too much, look again."""
    failed, hidden = list[str](), 0
    try:
        wanted = fault(*public_page(), LAST_PLACE, WANTED_BYTES)
        if not wanted:
            return 0
        chain.say(f"note: {wanted}")
        public = listing()
        for release in superseded(public, kept(public, named_by_channel_file(), datetime.now(UTC))):
            try:
                hide(release)
            except UNREADABLE as error:
                failed.append(f"{release['tag_name']} could not be made a draft: {error}")
            else:
                hidden += 1
                chain.say(f"hid  {release['tag_name']}: a draft now, its files and its tag stay")
        problem = ""
        for pause in PAUSES if hidden else (0,):
            time.sleep(pause)
            problem = fault(*public_page(), PLACES, MOST_BYTES)
            if not problem:
                break
    except UNREADABLE as error:
        problem = f"the release page could not be put in order: {error}"
    if problem:
        failed.insert(0, f"hz 0.9.66 to 0.9.98 may not find the newest stable release: {problem}")
    for text in failed:
        chain.annotate(text)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
