"""Whether a folder is a bundle as the Open Knowledge Format 0.3 wants it, and what to mend if not (ADR 0218).

Only two things make a bundle wrong, as the format has it: a head that can't be read, and an `index.md` or `log.md` that
is not what these names stand for. Everything else is told so that somebody can look at it, and refuses nothing.

A file of its own, which no published hz has loaded (ADR 0180).
"""

__lazy_modules__ = [
    "heinzel.modules.heinzel._okf_head",
    "heinzel.modules.heinzel._okf_links",
]

import re
from collections.abc import Iterator
from datetime import UTC, date, datetime
from typing import Final, Literal

from heinzel.modules.heinzel._okf_head import COMPUTATION, INDEX, LOG, RESERVED, VERSION
from heinzel.modules.heinzel._okf_links import computation_in, footnotes, heading, without_code
from heinzel.modules.heinzel._okf_models import MOST_FOUND, BundleCheck, BundleFinding, BundleType
from heinzel.modules.heinzel._okf_read import Bundle, Page

_ENTRY: Final = re.compile(r"\s*[*+-]\s+\[")
_DAY: Final = re.compile(r"\d{4}-\d{2}-\d{2}", re.ASCII)

type _Found = tuple[Literal["wrong", "look"], str]


def checked(bundle: Bundle, now: datetime | None = None) -> BundleCheck:
    """Look through a whole bundle.

    Raises:
        HeinzelError: If the folder can't be read any more.
    """
    now, pages, concepts = now or datetime.now(UTC), bundle.pages, bundle.concepts
    found = [
        BundleFinding(file=page.path, kind=kind, says=says)
        for page in pages.values()
        for kind, says in dict.fromkeys(_of(bundle, page, now))
    ]
    found += _of_the_whole(bundle)
    found.sort(key=lambda each: each.kind != "wrong")
    about, tiers = bundle.about, [each.facts.tier for each in concepts]
    return BundleCheck(
        folder=str(bundle.folder.place / bundle.root),
        conformant=not any(each.kind == "wrong" for each in found),
        version=about.version,
        title=about.title,
        description=about.description,
        license=about.license,
        concepts=len(concepts),
        types=[BundleType(type=kind, concepts=count) for kind, count in bundle.types.items()],
        others=sum(not each.is_concept and each.name not in RESERVED for each in pages.values()),
        assets=len(bundle.files) - len(pages) - bundle.away - bundle.left_out,
        by_people=tiers.count("human-reviewed"),
        by_machines=tiers.count("machine-confirmed"),
        stale=sum(each.facts.fresh(now) in {"stale", "unclear"} for each in concepts),
        computations=sum(each.facts.kind == COMPUTATION for each in concepts),
        findings=found[:MOST_FOUND],
        more=max(0, len(found) - MOST_FOUND),
        not_read=bundle.away + bundle.left_out,
    )


def _of_the_whole(bundle: Bundle) -> list[BundleFinding]:
    found = list[BundleFinding]()
    if INDEX not in bundle.pages:
        says = f'there is no such list at the root; with `okf_version: "{VERSION}"` it says that this is a bundle'
        found.append(BundleFinding(file=INDEX, kind="look", says=says))
    letters = dict[str, str]()
    for path in bundle.files:
        other = letters.setdefault(path.casefold(), path)
        if other != path:
            says = f"is called like “{other}” but for large and small letters; many computers take both for one file"
            found.append(BundleFinding(file=path, kind="look", says=says))
    return found


def _of(bundle: Bundle, page: Page, now: datetime) -> Iterator[_Found]:
    """What there is to say about one Markdown file.

    Yields:
        Each finding, in the order of the file.
    """
    if page.problem:
        yield "wrong", page.problem
        return
    if page.taken.wrong:
        yield "wrong", page.taken.wrong
        return
    for name in page.taken.twice:
        yield "wrong", f"its head has `{name}` twice"
    if page.name == INDEX:
        yield from _index(bundle, page)
    elif page.name == LOG:
        yield from _log(page)
    elif not page.is_concept:
        why = "has no head" if page.taken.fields is None else "has no `type` in its head"
        yield "look", f"{why}, so it is no concept and readers skip it"
    else:
        yield from _concept(bundle, page, now)


def _index(bundle: Bundle, page: Page) -> Iterator[_Found]:
    if page.folder and page.taken.fields is not None:
        yield "wrong", "a list below the root has no head; only the one at the root has"
    if not page.folder:
        if not bundle.about.version:
            yield "look", f'does not name the version of the format: `okf_version: "{VERSION}"`'
        elif not isinstance((page.taken.fields or {}).get("okf_version"), str):
            yield "look", f'`okf_version` is a number; write it as text: "{VERSION}"'
        elif bundle.about.version != VERSION:
            yield "look", f"names version {bundle.about.version[:20]}; hz reads it by the rules of {VERSION}"
    above, entries = False, False
    for line in without_code(page.taken.body).split("\n"):
        above = above or heading(line) is not None
        if _ENTRY.match(line) and not entries:
            entries = True
            if not above:
                yield "wrong", "its list stands below no heading; each group of entries needs one"
    if not above and not entries:
        yield "wrong", "it has no section: a heading, and below it a list of links"
    yield from _links(bundle, page)


def _log(page: Page) -> Iterator[_Found]:
    if page.taken.fields is not None:
        yield "wrong", "a log has no head"
    before: date | None = None
    for line in without_code(page.taken.body).split("\n"):
        found = heading(line)
        if found is None or found[0] != 2:  # noqa: PLR2004 - the days are headings of the second level
            continue
        day = _day(found[1])
        if day is None:
            yield "wrong", f"“{found[1][:60]}” is no day; a day is written as 2027-01-31"
        elif before is not None and day > before:
            yield "wrong", f"{day} stands below {before}; the newest day comes first"
        before = day or before


def _day(said: str) -> date | None:
    try:
        return date.fromisoformat(said) if _DAY.fullmatch(said) else None
    except ValueError:
        return None


def _concept(bundle: Bundle, page: Page, now: datetime) -> Iterator[_Found]:
    facts, fields = page.facts, page.taken.fields or {}
    if not isinstance(fields.get("type"), str):
        yield "look", "`type` is no text; put it into quotes"
    for key, says in facts.odd:
        yield "look", f"`{key}` {says}"
    if facts.fresh(now) == "stale":
        yield "look", f"is to be looked at again since {facts.stale_after}"
    yield from _fields(bundle, page)
    used, _ = footnotes(page.taken.body)
    ids = {each.id for each in facts.sources if each.id}
    for label in used if ids else ():
        if label not in ids:
            yield "look", f"the footnote [^{label[:60]}] names no `id` of its `sources`"
    if facts.kind == COMPUTATION:
        yield from _computation(bundle, page)
    yield from _links(bundle, page)


def _fields(bundle: Bundle, page: Page) -> Iterator[_Found]:
    for there in bundle.fields_of(page):
        if there.way.kind == "outside":
            yield "look", f"`{there.said}` leads out of the bundle; hz does not open it"
        elif there.way.kind == "inside" and not there.there:
            yield "look", f"`{there.said}` names {there.way.path}, which is not there"
        elif there.said == "superseded_by" and (there.page is None or not there.page.is_concept):
            yield "look", "`superseded_by` leads to no concept"


def _computation(bundle: Bundle, page: Page) -> Iterator[_Found]:
    if missing := missing_for_a_check(bundle, page):
        yield "look", f"nobody can check a value of this computation: {missing}"
    if page.facts.computation and computation_in(page.taken.body) is not None:
        yield "look", "names a file in `computation` and has the computation in its text as well; the file counts"


def missing_for_a_check(bundle: Bundle, page: Page) -> str:
    """What a computation lacks before a value of it could be attested by anybody; empty if it has everything."""
    facts, lacks = page.facts, list[str]()
    if not facts.runtime:
        lacks.append("it names no `runtime`")
    if not facts.attester:
        lacks.append("it names no `attester`")
    if facts.computation:
        there = bundle.lead(facts.computation, page, older=True)
        if there.way.kind != "inside" or not there.there:
            lacks.append("the file of `computation` is not there")
    elif computation_in(page.taken.body) is None:
        lacks.append("it has no block of code below “Computation”")
    return ", and ".join(lacks)


def _links(bundle: Bundle, page: Page) -> Iterator[_Found]:
    for there in bundle.links_of(page):
        if there.way.kind == "outside":
            yield "look", f"a link leads out of the bundle: {there.way.path[:120]}"
        elif there.way.kind == "inside" and not there.there:
            yield "look", f"a link leads to {there.way.path[:120]}, which nobody has written yet"


def in_words(check: BundleCheck, most: int = 20) -> list[str]:
    """The findings as lines a Heinzel hears, those that are wrong first."""
    lines = [f"{each.file} ({each.kind}): {each.says}" for each in check.findings[:most]]
    left = len(check.findings) + check.more - len(lines)
    return [*lines, *([f"and {left} more"] if left else [])]


__all__ = ["checked", "in_words", "missing_for_a_check"]
