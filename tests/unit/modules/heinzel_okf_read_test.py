"""Reading somebody else's bundle of the Open Knowledge Format 0.3: a test for each rule its readers have (ADR 0218)."""

from datetime import UTC, datetime
from pathlib import Path

import pytest

from heinzel import HeinzelError
from heinzel.modules.heinzel._okf_check import checked
from heinzel.modules.heinzel._okf_head import facts_of, moment_of, taken_apart
from heinzel.modules.heinzel._okf_links import computation_in, footnotes, leads, links_in, way_to
from heinzel.modules.heinzel._okf_read import Bundle, of_a_place, roots_in
from heinzel.modules.heinzel._thing_folder import SharedFolder

pytestmark = pytest.mark.unit

ROOT = (
    '---\nokf_version: "0.3"\ntitle: Choir\ndescription: Who sings what.\n---\n\n# People\n\n* [Nele](people/nele.md)\n'
)


class Shelf:
    """A folder with files, read as a bundle."""

    def __init__(self, place: Path) -> None:
        self.place = place / "Choir"
        self.place.mkdir()

    def put(self, path: str, text: str) -> None:
        file = self.place / path
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(text)

    def concept(self, path: str, head: str = "", text: str = "Words.\n") -> None:
        self.put(path, f"---\ntype: Person\n{head}\n---\n\n{text}")

    @property
    def folder(self) -> SharedFolder:
        return SharedFolder(self.place)

    @property
    def bundle(self) -> Bundle:
        return Bundle(self.folder)

    def facts(self, head: str):
        self.concept("one.md", head)
        return self.bundle.pages["one.md"].facts

    def says(self) -> list[str]:
        return [f"{each.file} {each.kind} {each.says}" for each in checked(self.bundle).findings]


@pytest.fixture
def shelf(tmp_path) -> Shelf:
    return Shelf(tmp_path)


# The rules of section 11.2 --------------------------------------------------------------------------------------------


def test_both_forms_of_links_and_path_fields_are_resolved(shelf):
    shelf.concept(
        "people/nele.md", "status: deprecated\nsuperseded_by: /people/ida.md", "[a](ida.md) [b](/songs/one.md)"
    )
    shelf.concept("people/ida.md", "status: deprecated\nsuperseded_by: ../songs/one.md")
    shelf.concept("songs/one.md")
    bundle = shelf.bundle
    nele = bundle.find("people/nele.md")
    assert [each.page.path for each in bundle.links_of(nele)] == ["people/ida.md", "songs/one.md"]
    assert [each.page.path for each in bundle.fields_of(nele)] == ["people/ida.md"]
    assert bundle.instead(nele).path == "songs/one.md"  # by both forms, one after the other
    assert [each.path for each in bundle.linked_from(bundle.find("songs/one"))] == ["people/ida.md", "people/nele.md"]


@pytest.mark.parametrize(
    "way", ["../secret.md", "/../secret.md", "%2e%2e/secret.md", "people/../../secret.md", "//x/y.md"]
)
def test_nothing_outside_the_root_is_ever_read(shelf, way):
    shelf.place.with_name("secret.md").write_text("---\ntype: Secret\n---\n\nhidden words\n")
    shelf.concept(
        "one.md", f"superseded_by: '{way}'\nstatus: deprecated\ncomputation: '{way}'\nsources: '{way}'", f"[x]({way})"
    )
    bundle = shelf.bundle
    one = bundle.find("one.md")
    assert [(each.way.kind, each.page) for each in bundle.links_of(one)] == [("outside", None)]
    assert {(each.way.kind, each.page) for each in bundle.fields_of(one)} == {("outside", None)}
    assert (bundle.instead(one), bundle.source(way, one), bundle.find(way)) == (None, None, None)
    assert "hidden words" not in checked(bundle).model_dump_json()


def test_a_link_on_the_disk_that_leads_out_is_not_followed(shelf):
    (shelf.place.parent / "secret.md").write_text("---\ntype: Secret\n---\n")
    (shelf.place / "in.md").symlink_to(shelf.place.parent / "secret.md")
    shelf.concept("one.md", "", "[x](in.md)")
    assert [*shelf.bundle.pages] == ["one.md"]
    assert not shelf.bundle.links_of(shelf.bundle.find("one"))[0].there


@pytest.mark.parametrize("path", ["index.md", "log.md", "people/index.md", "people/log.md"])
def test_a_list_and_a_log_are_no_concepts_whatever_their_head_says(shelf, path):
    shelf.concept(path, "title: Trap")
    shelf.concept("one.md")
    bundle = shelf.bundle
    assert [each.path for each in bundle.concepts] == ["one.md"]
    assert bundle.find(path) is None
    assert bundle.find("Trap") is None
    assert not bundle.search("trap")


def test_keys_nobody_knows_are_kept_at_any_level(shelf):
    facts = shelf.facts(
        "x-acme-owner: {team: [a, b]}\nmood: 3\n"
        "generated: {by: a/1, at: 2026-01-01, x-acme: 1}\n"
        "verified: [{by: 'human:ida', at: 2026-01-02, note: hm}]\n"
        "sources: [{resource: notes, x-acme: {deep: 1}}]"
    )
    assert facts.more == {"x-acme-owner": {"team": ["a", "b"]}, "mood": 3}
    assert (facts.tier, facts.sources[0].resource) == ("human-reviewed", "notes")
    assert checked(shelf.bundle).conformant


@pytest.mark.parametrize(
    "said", ["soon", "2026-13-40", "2099-01-01T10:00:00", "[2099-01-01]", "{at: 2099-01-01}", "2099"]
)
def test_a_day_that_can_not_be_read_is_never_fresh(shelf, said):
    assert shelf.facts(f"stale_after: {said}").fresh() == "unclear"
    assert any("`stale_after`" in each for each in shelf.says())
    assert checked(shelf.bundle).conformant


@pytest.mark.parametrize(
    ("head", "lacks"),
    [
        ("attester: {resource: /check.py}", "names no `runtime`"),
        ("runtime: bigquery", "names no `attester`"),
        ("runtime: bigquery\nattester: {resource: ''}", "names no `attester`"),
    ],
)
def test_without_runtime_and_attester_no_value_can_count_as_attested(shelf, head, lacks):
    shelf.put("sum.md", f"---\ntype: Attested Computation\n{head}\n---\n\n# Computation\n\n```sql\nselect 1\n```\n")
    check = checked(shelf.bundle)
    assert any(lacks in each.says for each in check.findings)
    assert (check.computations, check.conformant) == (1, True)


@pytest.mark.parametrize(
    ("more", "text", "is_missing"),
    [
        ("", "# Computation\n\nWords only.\n", True),
        ("", "```sql\nselect 1\n```\n", True),
        ("", "# Computation\n\n## By hand\n\n```sql\nselect 1\n```\n", False),
        ("computation: sums/gone.sql", "# Computation\n\n```sql\nselect 1\n```\n", True),
        ("computation: sums/one.sql", "", False),
    ],
)
def test_a_computation_that_is_missing_can_not_be_attested(shelf, more, text, is_missing):
    shelf.put("sums/one.sql", "select 1")
    head = f"type: Attested Computation\nruntime: sql\nattester: {{resource: https://example.org}}\n{more}"
    shelf.put("sum.md", f"---\n{head}\n---\n\n{text}")
    assert any("nobody can check" in each for each in shelf.says()) is is_missing


def test_a_concept_without_any_word_on_trust_is_still_one(shelf):
    shelf.put("one.md", "---\ntype: Person\n---\n")
    page = shelf.bundle.find("one")
    assert (page.facts.tier, page.facts.status, page.facts.fresh(), page.facts.is_current) == (
        "unverified",
        "stable",
        "",
        True,
    )
    assert not [each for each in shelf.says() if each.startswith("one.md")]


@pytest.mark.parametrize(
    ("generated", "at", "tier"),
    [
        ("generated: {by: a/1, at: 2026-02-01}\n", "2026-01-31", "unverified"),
        ("generated: {by: a/1, at: 2026-02-01}\n", "2026-02-01", "human-reviewed"),
        ("generated: {by: a/1, at: 2026-02-01T10:00:00Z}\n", "2026-02-01T12:00:00+02:00", "human-reviewed"),
        ("generated: {by: a/1, at: 2026-02-01T10:00:00Z}\n", "2026-02-01", "unverified"),
        ("generated: {by: a/1, at: someday}\n", "2026-02-01", "unverified"),
        ("", "2020-01-01", "human-reviewed"),
    ],
)
def test_only_a_check_of_the_text_as_it_is_now_counts(shelf, generated, at, tier):
    assert shelf.facts(f"{generated}verified: {{by: 'human:ida', at: {at}}}").tier == tier


@pytest.mark.parametrize(
    ("by", "tier"),
    [
        ("human:ida", "human-reviewed"),
        ("team:altos", "machine-confirmed"),
        ("acme/2", "machine-confirmed"),
        ("robot:x", "machine-confirmed"),
        ("human:", "machine-confirmed"),
        ("Human:ida", "machine-confirmed"),
    ],
)
def test_only_a_person_named_as_one_makes_it_reviewed_by_a_person(shelf, by, tier):
    assert shelf.facts(f"verified: {{by: '{by}', at: 2026-02-01}}").tier == tier


# Values that are absent, empty or odd ---------------------------------------------------------------------------------


@pytest.mark.parametrize("empty", ["", "null", "''", "[]", "~"])
def test_an_empty_value_is_as_good_as_none(shelf, empty):
    keys = (
        "title",
        "tags",
        "sources",
        "generated",
        "verified",
        "status",
        "stale_after",
        "superseded_by",
        "description",
    )
    facts = shelf.facts("\n".join(f"{key}: {empty}" for key in keys))
    assert facts == facts_of({"type": "Person"})
    shelf.put("two.md", f"---\ntype: {empty}\n---\n")
    assert shelf.bundle.find("two") is None


def test_one_item_is_a_list_of_one_and_no_tag_is_split(shelf):
    facts = shelf.facts(
        "tags: choir, altos\nsources: {resource: notes}\nverified: {by: 'human:ida', at: 2026-02-01}\n"
        "parameters: {name: year, type: int, required: true}"
    )
    assert facts.tags == ("choir, altos",)
    assert [each.resource for each in facts.sources] == ["notes"]
    assert len(facts.checks) == 1
    assert facts.parameters == ("year: int",)


def test_an_entry_without_its_required_key_is_passed_over_and_told(shelf):
    facts = shelf.facts(
        "sources: [{title: No place}, words, {resource: notes}]\n"
        "verified: [{by: 'human:ida'}, {at: 2026-02-01}, {by: 'human:ida', at: never}]"
    )
    assert ([each.resource for each in facts.sources], facts.checks, facts.tier) == (["notes"], (), "unverified")
    assert {key for key, _ in facts.odd} == {"sources", "verified"}
    assert checked(shelf.bundle).conformant


def test_a_state_nobody_knows_is_kept_and_does_not_count_as_stable(shelf):
    facts = shelf.facts("status: retired")
    assert (facts.status, facts.is_current) == ("retired", False)
    assert any("retired" in each for each in shelf.says())


# What never makes a bundle unreadable ---------------------------------------------------------------------------------


def test_nothing_optional_refuses_a_bundle(shelf):
    shelf.put("one.md", "---\ntype: Never Heard Of\nx-foo: 1\n---\n\n[gone](gone.md) and [[Wiki]]\n")
    shelf.put("README.md", "No head here.\n")
    check = checked(shelf.bundle)  # without a list, a title or a version
    assert (check.conformant, check.concepts, check.others) == (True, 1, 1)
    assert [each.type for each in check.types] == ["Never Heard Of"]
    assert {each.kind for each in check.findings} == {"look"}
    assert not shelf.bundle.links_of(shelf.bundle.find("one"))[0].there


def test_a_version_nobody_knows_is_read_as_well_as_can_be(shelf):
    shelf.put("index.md", ROOT.replace("0.3", "7.1"))
    shelf.concept("people/nele.md")
    check = checked(shelf.bundle)
    assert (check.conformant, check.version, check.concepts) == (True, "7.1", 1)


def test_an_older_bundle_may_count_its_path_fields_from_the_root(shelf):
    shelf.concept("people/nele.md", "status: deprecated\nsuperseded_by: people/ida.md", "[x](people/ida.md)")
    shelf.concept("people/ida.md")
    nele = shelf.bundle.find("people/nele")
    assert shelf.bundle.instead(nele).path == "people/ida.md"
    assert not shelf.bundle.links_of(nele)[0].there  # a link never did
    shelf.put("index.md", ROOT)
    assert shelf.bundle.instead(shelf.bundle.find("people/nele")) is None


def test_two_that_replace_each_other_come_to_an_end(shelf):
    shelf.concept("a.md", "status: deprecated\nsuperseded_by: b.md")
    shelf.concept("b.md", "status: deprecated\nsuperseded_by: a.md")
    assert shelf.bundle.instead(shelf.bundle.find("a")).path == "b.md"


# The head -------------------------------------------------------------------------------------------------------------


def test_values_are_those_of_yaml_1_2():
    fields = taken_apart(
        "---\na: yes\nb: 012\nc: 0o14\nd: 1:30\ne: 2026-01-02\nf: on\ng: 1e3\nh: .inf\ni: !x y\n---\n"
    ).fields
    assert fields == {
        "a": "yes", "b": 12, "c": 12, "d": "1:30", "e": "2026-01-02", "f": "on", "g": 1000.0, "h": "inf", "i": "y",
    }  # fmt: skip


def test_a_head_begins_and_ends_with_exactly_three_lines():
    assert taken_apart("---\ntype: A\n---\nBody").body == "Body"
    assert taken_apart("\ufeff---\r\ntype: A\r\n---\r\nBody").fields == {"type": "A"}
    for text in ("--- \ntype: A\n---\n", "\n---\ntype: A\n---\n", "----\ntype: A\n----\n", "---\ntype: A\n"):
        assert (taken_apart(text).fields, taken_apart(text).body) == (None, text)


@pytest.mark.parametrize(
    "head", ["a: [", "- a\n- b", "just words", "a: &a [*a]", "a: !!python/object/apply:os.system [ls]"]
)
def test_a_head_that_can_not_be_read_is_named_and_the_others_still_count(shelf, head):
    shelf.put("bad.md", f"---\ntype: Person\n{head}\n---\n")
    shelf.concept("good.md")
    taken = shelf.bundle.pages["bad.md"].taken
    if taken.wrong:
        assert not checked(shelf.bundle).conformant
    assert [each.path for each in shelf.bundle.concepts if each.path == "good.md"] == ["good.md"]


def test_a_head_that_unfolds_without_end_costs_nothing():
    lines = ["a0: &a0 [x, x, x, x, x, x, x, x, x, x]"]
    lines += [f"a{n}: &a{n} [{', '.join([f'*a{n - 1}'] * 10)}]" for n in range(1, 12)]
    assert taken_apart("\n".join(["---", *lines, "---", ""])).wrong


def test_a_name_that_stands_twice_is_wrong(shelf):
    shelf.concept("one.md", "title: A\ntitle: B")
    assert shelf.says()[0] == "one.md wrong its head has `title` twice"


@pytest.mark.parametrize(
    ("said", "at"),
    [
        ("2026-05-01", datetime(2026, 5, 1, tzinfo=UTC)),
        ("2026-05-01T02:00:00+02:00", datetime(2026, 5, 1, tzinfo=UTC)),
        ("2026-05-01t00:00:00.5z", datetime(2026, 5, 1, 0, 0, 0, 500_000, tzinfo=UTC)),
        ("2026-05-01T00:00:00", None),
        ("2026-05-01T00:00Z", None),
        ("20260501", None),
    ],
)
def test_a_moment_has_its_time_zone_and_a_day_begins_in_utc(said, at):
    assert moment_of(said) == at


def test_it_is_stale_from_its_day_on(shelf):
    facts = shelf.facts("stale_after: 2026-05-01")
    assert facts.fresh(datetime(2026, 4, 30, 23, 59, tzinfo=UTC)) == "fresh"
    assert facts.fresh(datetime(2026, 5, 1, tzinfo=UTC)) == "stale"


# Links ----------------------------------------------------------------------------------------------------------------


def test_links_are_found_where_markdown_has_them():
    text = (
        "[a](a.md) ![p](p.png 'x') [b](<b c.md>) [c][1] [d](d%20e.md#part) `[no](no.md)`\n\n"
        "```\n[no](no.md)\n```\n\n<!-- [no](no.md) -->\n[[no]]\n\n[1]: c.md\n"
    )
    assert [each.target for each in links_in(text)] == ["a.md", "p.png", "b c.md", "c.md", "d%20e.md#part"]
    assert leads("d%20e.md#part", "x").path == "x/d e.md"
    assert way_to("x/d e.md", "x") == "d%20e.md"
    assert way_to("larch/", "") == "larch/"


@pytest.mark.parametrize(
    "value", ["https://example.org/a.md", "mailto:a@example.org", "file:///etc/passwd", "bigquery:x.y"]
)
def test_whatever_has_a_scheme_is_an_address_and_no_file(value):
    assert leads(value, "x").kind == "address"


def test_footnotes_and_the_computation_are_found():
    assert footnotes("One[^a] and two[^b].\n\n[^a]: Said.\n") == (["a", "b"], {"a"})
    text = "# Computation\n\n```sql\nselect 1\n```\n\n# Else\n"
    assert computation_in(text) == "select 1"
    assert computation_in(text.replace("Computation", "Other")) is None


# Where one is ---------------------------------------------------------------------------------------------------------


def test_a_folder_is_known_as_a_bundle_by_its_list_or_its_types(shelf):
    shelf.put("notes.txt", "x")
    assert roots_in(shelf.folder) == []
    shelf.put("README.md", "Words.")
    assert roots_in(shelf.folder) == []
    shelf.concept("one.md")
    assert [root for root, _ in roots_in(shelf.folder)] == [""]
    shelf.put("index.md", ROOT)
    [(root, about)] = roots_in(shelf.folder)
    assert (root, about.title, about.version) == ("", "Choir", "0.3")


def test_bundles_in_a_folder_are_told_apart(shelf):
    shelf.put("old/index.md", ROOT)
    shelf.concept("old/a.md")
    assert of_a_place(shelf.folder).root == "old"
    shelf.put("new/index.md", ROOT)
    with pytest.raises(HeinzelError, match="2 bundles"):
        of_a_place(shelf.folder)
    assert [each.path for each in of_a_place(shelf.folder, "old").concepts] == ["a.md"]


def test_a_search_goes_by_title_type_tag_and_words(shelf):
    shelf.concept("nele.md", "title: Nele\ntags: [alto]", "Sings on Tuesdays.")
    shelf.concept("ida.md", "title: Ida", "Knows Nele.")
    shelf.put("hall.md", "---\ntype: Place\n---\n\nThe hall.\n")
    bundle = shelf.bundle
    assert [hit.page.path for hit in bundle.search("nele")] == ["nele.md", "ida.md"]
    assert [hit.page.path for hit in bundle.search(kind="place")] == ["hall.md"]
    assert [hit.page.path for hit in bundle.search(tag="#Alto")] == ["nele.md"]


# The check ------------------------------------------------------------------------------------------------------------


def test_a_good_bundle_has_nothing_to_mend(shelf):
    shelf.put("index.md", ROOT)
    shelf.concept("people/nele.md", "title: Nele")
    shelf.put("log.md", "# Log\n\n## 2026-05-02\n\n* **Update**: Nele.\n\n## 2026-05-01\n\n* **Creation**: Nele.\n")
    check = checked(shelf.bundle)
    assert (check.conformant, check.findings, check.title, check.concepts) == (True, [], "Choir", 1)


@pytest.mark.parametrize(
    ("path", "text", "says"),
    [
        ("people/index.md", "---\ntitle: x\n---\n\n# A\n", "below the root has no head"),
        ("index.md", '---\nokf_version: "0.3"\n---\n\n* [Nele](one.md)\n', "stands below no heading"),
        ("log.md", "---\ntitle: x\n---\n", "a log has no head"),
        ("log.md", "## Tuesday\n", "is no day"),
        ("log.md", "## 2026-05-01\n\n## 2026-05-02\n", "newest day comes first"),
    ],
)
def test_a_list_or_log_that_is_none_is_named(shelf, path, text, says):
    shelf.concept("one.md")
    shelf.put(path, text)
    check = checked(shelf.bundle)
    assert not check.conformant
    assert [each.file for each in check.findings if says in each.says and each.kind == "wrong"] == [path]


def test_a_footnote_without_its_source_is_told(shelf):
    shelf.concept("one.md", "sources: [{id: a, resource: notes}]", "One[^a] and two[^b].\n\n[^a]: Notes.\n")
    assert [each for each in shelf.says() if "footnote" in each] == [
        "one.md look the footnote [^b] names no `id` of its `sources`"
    ]
