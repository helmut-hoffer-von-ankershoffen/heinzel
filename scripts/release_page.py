# /// script
# requires-python = ">=3.15"
# dependencies = []
# ///
"""Keep the newest stable release where installed versions of hz look for it.

hz 0.9.66 to 0.9.98 look for it on the first page of the public release list only, 30 releases in at most 1,000,000
bytes. Thirty candidates before it, or long notes, and `hz system update` finds no release and changes nothing. These
versions are out there, so the page has to fit them.

After an accepted release (release-page.yml) this reads the page as they do. When the newest stable release stands
behind place LAST_PLACE or the page has more than WANTED_BYTES, it turns superseded candidates into drafts, oldest
first, until both hold. A draft is not on the public list and nobody can install it; its tag and its wheel on PyPI stay,
and `gh release edit TAG --draft=false` brings it back. Nothing is ever deleted. These always stay public:

- every release that is not a candidate: stable ones, and builds, which `dev_build.py tidy` looks after;
- the newest NEWEST candidates, and every one whose tail, promotion or proof of the update is not completed;
- the newest ACCEPTED accepted ones, so that there is one to go back to;
- of the accepted ones the first of each three hours for 30 hours and the first of each day for 8 days, by the UTC
  clock; a plain X.Y.Z goes before an rcN of the same slot, so that one release serves Beta and Dev;
- for each age in AGES the newest accepted one that is at least so old, as `release_feed.py` picks them;
- whatever the channel file online now names.

Someone with a minimum age and a promotion after a day need a release that *becomes* so old. The first of a slot stays
the first, and the first of a day is also the first of its three hours: so a new candidate never pushes out one that is
needed later, and at four candidates an hour at most 20 stay.

While a run of channel-file.yml is open it hides nothing, for that run may already have read what it will name; it
starts this again when it is done.

Then it measures again, once GitHub's copy of the page is renewed, and fails when an installed version could still not
read the stable release.
"""

from __future__ import annotations

import base64
import importlib.util
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from datetime import UTC, datetime, timedelta
from http import HTTPStatus
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Callable

PLACES = 30
LAST_PLACE = 26
WANTED_BYTES = 850_000
MOST_BYTES = 950_000
"""An installed hz refuses 1,000,000."""
WORTH_BYTES = 1_000
"""Another release moves up for each one hidden: for the bytes, one that frees less than this goes for nothing."""
NEWEST, ACCEPTED = 3, 2
SLOT_HOURS, SLOTS_FOR, DAYS_FOR = 3, timedelta(hours=30), timedelta(days=8)
AGES = tuple(timedelta(hours=hours) for hours in (3, 6, 12, 24, 48, 96, 168))
"""The ages of `release_feed.py`; a test compares them once it names them."""
PAUSES = (75, 60, 60)
"""Seconds before each new look at the page: GitHub keeps its public copy for about a minute."""
CHANNELS = "channels"
CHANNEL_FILE = "channel-file.yml"
USERS = ("release-tail.yml", "promote.yml", "stable-update.yml")
USED = re.compile(r"(?:Release tail|Promote|Stable update) (v\S+)")
"""The workflows that need one candidate public to their end, and the titles of their runs, which name it."""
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
    """The newest public releases, in GitHub's order: the signed-in answer without its drafts, which it lists first."""
    return [row for row in chain.release_rows(chain.get, lambda _: True) if row.get("draft") is False]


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
    """The tags that the channel file online now offers; none before the file is switched on.

    Raises:
        ChainError: It is switched on, but not there: nobody knows what it names.
    """
    if chain.get(f"releases/tags/{CHANNELS}") is None:
        if os.environ.get("CHANNEL_FILE") == "on":
            msg = "the channel file is switched on, but its release is not there"
            raise chain.ChainError(msg)
        return set()
    url = f"https://github.com/{chain.REPOSITORY}/releases/download/{CHANNELS}/channels.json"
    content = json.loads(base64.b64decode(json.loads(chain.fetch(url))["payload"], validate=True))
    offers = [*content["channels"].values(), *content.get("earlier", [])]
    return {f"v{offer['version']}" for offer in offers if offer}


# ------------------------------------------------------------------------------------------------ deciding
def open_runs(workflow: str) -> list[dict[str, Any]]:
    """The runs of a workflow that are queued, waiting or running."""
    runs = chain.get(f"actions/workflows/{workflow}/runs?per_page=100")["workflow_runs"]
    return [run for run in runs if run["status"] != "completed"]


def in_use() -> set[str]:
    """The tags that an open release tail, promotion or proof of the update names."""
    titles = [USED.match(str(run["display_title"])) for workflow in USERS for run in open_runs(workflow)]
    return {title[1] for title in titles if title}


def file_is_being_written() -> bool:
    """Whether a run of channel-file.yml is open, other than the one that started this run once its file was done."""
    return any(str(run["id"]) != os.environ.get("STARTED_BY") for run in open_runs(CHANNEL_FILE))


def moment(release: Release) -> datetime:
    """When it was published, by the UTC clock."""
    return datetime.fromisoformat(str(release["published_at"])).astimezone(UTC)


def is_plain(release: Release) -> bool:
    """A candidate under its plain number X.Y.Z, which Beta gets too."""
    return chain.FINAL.fullmatch(version(release)) is not None


def firsts(accepted: list[Release], slot: Callable[[datetime], object], since: datetime) -> list[Release]:
    """The first release of each slot of the clock that is younger than `since`; a plain number goes before an rc."""
    found: dict[object, Release] = {}
    for row in sorted(accepted, key=lambda row: (not is_plain(row), moment(row))):
        found.setdefault(slot(moment(row)), row)
    return [row for row in found.values() if moment(row) > since]


def by_age(accepted: list[Release], now: datetime) -> list[Release]:
    """For each age the newest of `accepted` (newest first) that is at least so old, and the newest plain one."""
    found = []
    for age in AGES:
        old = [row for row in accepted if moment(row) <= now - age]
        found += old[:1] + [row for row in old if is_plain(row)][:1]
    return found


def kept(public: list[Release], needed: set[str], now: datetime) -> set[str]:
    """The tags of the candidates that stay public: those `needed` elsewhere, and those the rules above name.

    One whose marker cannot be read stays too, and counts for nothing.
    """
    candidates = sorted((row for row in public if is_candidate(row)), key=order, reverse=True)
    keep, accepted = needed | {row["tag_name"] for row in candidates[:NEWEST]}, list[Release]()
    for row in candidates:
        try:
            marker = chain.marker_of(row)
        except chain.ChainError as error:
            chain.say(f"note: {row['tag_name']} stays: {error}")
            keep.add(row["tag_name"])
        else:
            accepted += [row] if marker and marker["accepted"] else []
    stable = max((order(row) for row in public if is_stable(row)), default=None)
    chosen = [
        *accepted[:ACCEPTED],
        *firsts(accepted, lambda at: (at.date(), at.hour // SLOT_HOURS), now - SLOTS_FOR),
        *firsts(accepted, lambda at: at.date(), now - DAYS_FOR),
        *by_age([row for row in accepted if stable is None or order(row) > stable], now),
    ]
    return keep | {row["tag_name"] for row in chosen}


def superseded(public: list[Release], keep: set[str]) -> list[Release]:
    """The candidates to hide, oldest first: as few as make the page fit, or all that may go."""
    left, hidden = list(public), list[Release]()
    while True:
        at = place(left)
        before = left[:at] if LAST_PLACE < at <= len(left) else []
        least = size(left[PLACES : PLACES + 1]) + WORTH_BYTES
        page = [row for row in left[:PLACES] if size([row]) > least] if size(left[:PLACES]) > WANTED_BYTES else []
        free = [[row for row in rows if is_candidate(row) and row["tag_name"] not in keep] for rows in (before, page)]
        if not (choices := free[0] or free[1]):
            return hidden
        oldest = min(choices, key=order)
        left.remove(oldest)
        hidden.append(oldest)


def spare() -> list[Release]:
    """The candidates to hide now, oldest first; none while the channel file is being written."""
    public = listing()
    found = superseded(public, kept(public, named_by_channel_file() | in_use(), datetime.now(UTC)))
    if found and file_is_being_written():
        chain.say("note: the channel file is being written; nothing is hidden, and that run starts this again")
        return []
    return found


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
        for release in spare():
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
