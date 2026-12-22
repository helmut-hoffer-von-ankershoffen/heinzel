"""Documentation can't drift: generated parts are checked by `make lint`, the rest here."""

import importlib.util
import inspect
import re
import tomllib
import unicodedata
from pathlib import Path
from typing import Annotated, Any, get_args, get_origin
from urllib.parse import quote

import pytest
from pydantic import BaseModel, Field
from pydantic.fields import FieldInfo
from typer.main import get_command

from heinzel import OperationLet, SettingsLet
from heinzel.heads._exposure import exposed
from heinzel.heads.cli import build
from heinzel.kernel import discover
from heinzel.modules.system.agent._service import parse_frontmatter

pytestmark = pytest.mark.unit

# The first kernel built in a process imports every built-in module: about a second on an idle Mac mini, past the 5 s
# unit limit at load 30 (bead 6dfk6). Importing them while the file is collected keeps that out of the tests.
discover(plugins=False)

REPO = Path(__file__).resolve().parents[2]
# Vite removes/recreates this ignored output during parallel preflight; it is not authored documentation.
WEB_BUILD = REPO / "src/heinzel/heads/web/static"
MARKDOWN = sorted(
    p
    for p in REPO.rglob("*.md")
    if not p.is_relative_to(REPO / "plugins")
    if not {".venv", "node_modules", ".pytest_cache", "worktrees"} & set(p.relative_to(REPO).parts)
    and not p.is_relative_to(WEB_BUILD)
    and p.is_file()
)
LINK = re.compile(r"\[[^\]]*\]\(([^)\s]+)\)")
# Links to GitHub pages of the repository, not to files in it. GitHub resolves them against the document's URL
# (`<owner>/<repo>/blob/<ref>/SECURITY.md`), so from a root document they work in every repository, plugins included.
GITHUB_ROUTES = {"../../security/advisories/new": "private vulnerability reporting, linked from SECURITY.md"}


def _relative_links(path: Path) -> list[str]:
    text = re.sub(r"```.*?```", "", path.read_text(encoding="utf-8"), flags=re.DOTALL)
    text = re.sub(r"`[^`\n]*`", "", text)  # links shown as code are examples
    return [t for t in LINK.findall(text) if not re.match(r"^[a-z]+:|^#|^mailto:", t)]


@pytest.mark.parametrize("document", MARKDOWN, ids=lambda p: str(p.relative_to(REPO)))
def test_relative_links_resolve(document):
    def exists(target: str) -> bool:
        path = document.parent / target.split("#", maxsplit=1)[0]
        return path.exists() or path.with_name(path.name + ".jinja").exists()  # template files render to their name

    links = [target for target in _relative_links(document) if "[[" not in target and target not in GITHUB_ROUTES]
    broken = [target for target in links if not exists(target)]
    assert not broken, f"{document.relative_to(REPO)} links to missing files: {broken}"


def _slug(heading: str) -> str:
    """The id a renderer gives a heading: lowercase words joined by hyphens, without code marks, links or symbols."""
    text = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", heading.replace("`", ""))
    text = re.sub(r"<[^>]+>", "", text).replace("*", "")
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[-\s]+", "-", re.sub(r"[^\w\s-]", "", text).strip())


def _anchors(path: Path) -> set[str]:
    text = re.sub(r"```.*?```", "", path.read_text(encoding="utf-8"), flags=re.DOTALL)
    found = {_slug(heading) for heading in re.findall(r"^#{1,6}\s+(.*?)\s*#*$", text, flags=re.MULTILINE)}
    return found | set(re.findall(r'\bid="([^"]+)"', text))


@pytest.mark.parametrize("document", MARKDOWN, ids=lambda p: str(p.relative_to(REPO)))
def test_link_anchors_resolve(document):
    """A link such as `PAGE.md#heading` needs that heading in the page, or the reader lands at its top."""
    text = re.sub(r"```.*?```", "", document.read_text(encoding="utf-8"), flags=re.DOTALL)
    text = re.sub(r"`[^`\n]*`", "", text)
    broken = []
    for target in LINK.findall(text):
        path, _, anchor = target.partition("#")
        if not anchor or "[[" in target or re.match(r"^[a-z]+:", path):
            continue
        page = document.parent / path if path else document
        if page.suffix == ".md" and page.is_file() and anchor not in _anchors(page):
            broken.append(target)
    assert not broken, f"{document.relative_to(REPO)} links to missing headings: {broken}"


@pytest.mark.parametrize("root", [REPO, REPO / "template"], ids=["heinzel", "template"])
def test_security_policy_links_to_private_vulnerability_reporting(root):
    """Reporters land on the advisory form of the repository they read the policy in; OpenSSF Scorecard also wants
    an absolute link, which GitHub's guide for reporters is."""
    policy = next(root / name for name in ("SECURITY.md", "SECURITY.md.jinja") if (root / name).exists())
    policy = policy.read_text(encoding="utf-8")
    assert "](../../security/advisories/new)" in policy
    assert re.search(r"\]\(https://docs\.github\.com/[^)]*report-privately\)", policy)


BADGES = re.compile(r"<!-- badges:start -->\n(.*?)<!-- badges:end -->", re.DOTALL)
BADGE = re.compile(r"^\[!\[[^\]]+\]\([^)\s]+\)\]\([^)\s]+\)$")
# Every top-level page GitHub renders, except LICENSE (raw text), AGENTS.md and CLAUDE.md (agent instructions) and
# CHANGELOG.md (the release process writes it). scripts/generate_docs.py writes the block; this pins the result.
BADGE_PAGES = ["README.md", "CONTRIBUTING.md", "SECURITY.md", "CODE_OF_CONDUCT.md", "INTENT.md"]
TEMPLATE_BADGE_PAGES = ["README.md.jinja", "SECURITY.md.jinja"]


def badge_block(path: Path) -> str:
    """The badges between a page's markers."""
    match = BADGES.search(path.read_text(encoding="utf-8"))
    assert match, f"{path.name} has no badge block"
    return match[1]


def test_finds_the_badge_block(tmp_path):
    page = tmp_path / "x.md"
    page.write_text("# X\n\n<!-- badges:start -->\n[![a](b)](c)\n<!-- badges:end -->\n", encoding="utf-8")
    assert badge_block(page) == "[![a](b)](c)\n"
    assert BADGE.match("[![a](b)](c)")
    assert not BADGE.match("![a](b)")


def test_every_page_shows_the_same_linked_badges_at_most_ten():
    """One badge set, so what README promises CONTRIBUTING and SECURITY promise too; each badge leads somewhere."""
    blocks = {page: badge_block(REPO / page) for page in BADGE_PAGES}
    assert len(set(blocks.values())) == 1, "run `make fix`"
    badges = blocks["README.md"].splitlines()
    assert 1 <= len(badges) <= 10
    assert [badge for badge in badges if not BADGE.match(badge)] == []
    outside = {p.name for p in REPO.glob("*.md") if "[![" in BADGES.sub("", p.read_text(encoding="utf-8"))}
    assert outside == set(), "badges belong in the generated block"
    assert "badge" not in (REPO / "LICENSE").read_text(encoding="utf-8")


def test_only_core_advertises_the_pypi_release_channel():
    block = badge_block(REPO / "README.md")
    assert "[![PyPI](https://img.shields.io/pypi/v/heinzel)](https://pypi.org/project/heinzel/)" in block
    assert "[![Release]" not in block
    assert (
        "https://img.shields.io/sonar/quality_gate/helmut-hoffer-von-ankershoffen_heinzel?server=https://sonarcloud.io"
        in block
    )
    # Shields shows the security rating as a number, so the letter (E in red today) comes from Sonar itself.
    assert (
        "https://sonarcloud.io/api/project_badges/measure?project=helmut-hoffer-von-ankershoffen_heinzel&metric=security_rating"
        in block
    )


def test_python_badge_lists_the_versions_pyproject_declares():
    classifiers = tomllib.loads((REPO / "pyproject.toml").read_text(encoding="utf-8"))["project"]["classifiers"]
    versions = [c.rsplit(" :: ", 1)[1] for c in classifiers if c.startswith("Programming Language :: Python :: 3.")]
    expected = "python-" + quote(" | ".join(versions)) + "-blue"
    assert expected in badge_block(REPO / "README.md")


@pytest.mark.parametrize("page", TEMPLATE_BADGE_PAGES)
def test_plugins_show_the_same_badges_for_their_own_repository(page):
    # The OpenSSF Best Practices badge is this repository's registration; a plugin registers on its own.
    ours = "".join(
        line
        for line in badge_block(REPO / "README.md").splitlines(keepends=True)
        if not any(own in line for own in ("/cii/level/", "img.shields.io/pypi/", "sonarcloud.io", "/sonar/"))
    ).replace("helmut-hoffer-von-ankershoffen/heinzel", "OWNER/REPO")
    theirs = badge_block(REPO / "template" / page).replace("[[ github_owner ]]/[[ project_name ]]", "OWNER/REPO")
    release = "[![Release](https://img.shields.io/github/v/release/OWNER/REPO?sort=semver)](https://github.com/OWNER/REPO/releases)\n"
    assert release in theirs
    assert "pypi.org/project/" not in theirs
    assert "sonarcloud.io" not in theirs
    assert theirs.replace(release, "") == ours


def test_every_document_in_docs_is_listed_in_the_index():
    index = (REPO / "docs" / "README.md").read_text(encoding="utf-8") + (REPO / "docs" / "adr" / "README.md").read_text(
        encoding="utf-8"
    )
    unlisted = [
        p.relative_to(REPO / "docs").as_posix()
        for p in (REPO / "docs").rglob("*.md")
        if p.name != "README.md" and p.name not in index and p.relative_to(REPO / "docs").as_posix() not in index
    ]
    assert not unlisted


ADRS = sorted(
    [*REPO.glob("docs/adr/[0-9][0-9][0-9][0-9]-*.md"), *REPO.glob("template/docs/adr/[0-9][0-9][0-9][0-9]-*.md")]
)
ADRS = [adr for adr in ADRS if not adr.name.startswith("0000-")]
ADR_STATUSES = {"proposed", "accepted", "rejected", "deprecated", "superseded"}
ADR_IMPLEMENTATIONS = {"built", "partial", "planned"}
ADR_SECTIONS = [  # docs/adr/0000-template.md; optional ones may sit between these, nothing else may
    "## Context and Problem Statement",
    "## Considered Options",
    "## Decision Outcome",
    "### Consequences",
    "### Confirmation",
]
ADR_OPTIONAL_SECTIONS = {"## Decision Drivers", "## More Information"}
ADR_LINKS = {"supersedes": "superseded-by", "amends": "amended-by"}


def _adr_numbers(value: str) -> set[str]:
    return {n.strip() for n in value.split(",") if n.strip()}


@pytest.mark.parametrize("adr", ADRS, ids=lambda p: str(p.relative_to(REPO)))
def test_adrs_follow_the_template(adr):
    text = adr.read_text(encoding="utf-8")
    meta = parse_frontmatter(text)
    number = adr.name[:4]
    assert meta.get("status") in ADR_STATUSES, "front matter needs a status from the template"
    assert re.fullmatch(r"\d{4}-\d{2}-\d{2}", meta.get("date", "")), "front matter needs date: YYYY-MM-DD"
    assert meta.get("implementation") in ADR_IMPLEMENTATIONS, "front matter needs implementation: built|partial|planned"
    assert not ("implemented-by" in meta and meta["implementation"] == "planned"), "a built-by-PR ADR is not planned"
    assert (meta["status"] == "superseded") == ("superseded-by" in meta), "superseded goes with superseded-by"
    assert re.search(rf"^# {number}: \S", text, flags=re.MULTILINE), f"the title must be '# {number}: ...'"
    headings = re.findall(r"^#{2,3} .+$", text, flags=re.MULTILINE)
    assert [h for h in headings if h in ADR_SECTIONS] == ADR_SECTIONS, "required sections, in template order"
    assert set(headings) <= {*ADR_SECTIONS, *ADR_OPTIONAL_SECTIONS}, "only the template's sections"


@pytest.mark.parametrize("adr", [a for a in ADRS if a.parent == REPO / "docs" / "adr"], ids=lambda p: p.name[:4])
def test_adr_confirmation_names_only_tests_that_exist(adr):
    """A deleted feature takes its tests along; the record must not keep confirming with them (0161 after 7259)."""
    confirmation = adr.read_text(encoding="utf-8").partition("### Confirmation")[2].partition("\n## ")[0]
    cited = re.findall(r"`((?:tests/(?:unit|integration|e2e)|web/(?:src|e2e))/[^`\s]+\.(?:py|tsx?|mjs))`", confirmation)
    assert not [path for path in cited if not (REPO / path).is_file()], "Confirmation cites a missing test file"


@pytest.mark.parametrize("directory", sorted({adr.parent for adr in ADRS}), ids=lambda p: str(p.relative_to(REPO)))
def test_adr_index_and_links_match_the_records(directory):
    index = (directory / "README.md").read_text(encoding="utf-8")
    records = {adr.name[:4]: (adr, parse_frontmatter(adr.read_text(encoding="utf-8"))) for adr in ADRS}
    records = {number: record for number, record in records.items() if record[0].parent == directory}
    for number, (adr, meta) in records.items():
        title = re.search(r"^# \d{4}: (.+)$", adr.read_text(encoding="utf-8"), flags=re.MULTILINE)
        assert title
        if directory == REPO / "docs" / "adr":
            continue  # the index is generated from the front matter; test_the_adr_index_is_generated_from_front_matter
        row = f"| [{number}]({adr.name}) | {title.group(1)} | {meta['status']} | {meta['date']} |"
        assert row in index, f"{directory.relative_to(REPO)}/README.md needs the row: {row}"
        assert _adr_numbers(meta.get("related", "")) <= records.keys(), f"{number} relates to a missing ADR"
        for forward, backward in ADR_LINKS.items():
            for other in _adr_numbers(meta.get(forward, "")):
                assert number in _adr_numbers(records[other][1].get(backward, "")), (
                    f"{other} lacks {backward}: {number}"
                )
            for other in _adr_numbers(meta.get(backward, "")):
                assert number in _adr_numbers(records[other][1].get(forward, "")), f"{other} lacks {forward}: {number}"


def _hooks():
    spec = importlib.util.spec_from_file_location("adr_index_docs", REPO / "scripts" / "adr_index.py")
    assert spec
    assert spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_the_adr_index_is_generated_from_front_matter():
    """`make docs` writes the table between the markers; a hand edit or a stale table fails."""
    hooks = _hooks()
    directory = REPO / "docs" / "adr"
    index = (directory / "README.md").read_text(encoding="utf-8")
    block = hooks.adr_index_block(directory, "https://github.com/helmut-hoffer-von-ankershoffen/heinzel")
    assert f"{hooks.INDEX_START}\n{block}\n{hooks.INDEX_END}" in index, "run `make docs`"
    assert "retrofit" not in index.lower()
    assert "Amendments:" not in index, "amendments live in each record's front matter"
    assert sum(line.startswith("| [") for line in index.splitlines()) == len(hooks.adr_records(directory))


def test_adr_amendment_reasons_and_pull_requests_are_well_formed():
    """`amends-NNNN` explains an amendment the record declares; `implemented-by` lists pull request numbers, no more."""
    for adr in ADRS:
        meta = parse_frontmatter(adr.read_text(encoding="utf-8"))
        for key, reason in meta.items():
            if re.fullmatch(r"(amends|supersedes)-\d{4}", key):
                forward, other = key.split("-")
                assert other in _adr_numbers(meta.get(forward, "")), f"{adr.name}: {key} without {forward}: {other}"
                assert reason, f"{adr.name}: {key} needs the reason"
        if "implemented-by" in meta:
            assert re.fullmatch(r"\d+(, \d+)*", meta["implemented-by"]), f"{adr.name}: implemented-by is PR numbers"
            assert meta["status"] != "rejected"


# What agents and people are told to type: the instructions of coding agents, here and in every plugin, the skills
# people's own agents load (agent-skills/), and the guides.
COMMAND_DOCUMENTS = [
    p
    for p in MARKDOWN
    if p.name in {"AGENTS.md", "SKILL.md"} or ".claude" in p.parts or p.is_relative_to(REPO / "docs/guides")
]
FENCE = re.compile(r"^[ \t]*```.*?^[ \t]*```", re.DOTALL | re.MULTILINE)
HZ = re.compile(r"(?:^|[\s;|&(])hz((?:[ \t]+[^\s;|&()]+)+)")


def hz_calls(text: str) -> list[str]:
    """The arguments of every `hz ...` call a document shows as code: in backticks or a fenced block, not in output."""
    blocks = [block for block in FENCE.findall(text) if not block.lstrip().startswith("```text")]
    fenced = "\n".join(re.sub(r"(?m)#.*$", "", block) for block in blocks)
    spans = [re.sub(r"\s+", " ", span) for span in re.findall(r"`([^`]+)`", FENCE.sub("", text))]
    return [call.strip() for source in [fenced, *spans] for call in HZ.findall(source)]


def hz_words(call: str) -> list[str]:
    """The words of a call: a placeholder such as `<a name>` or a quoted text is one word, a redirection ends it."""
    call = re.sub(r"\s\d?>.*", "", re.sub(r"\"[^\"]*\"|'[^']*'", "TEXT", call))
    while (shorter := re.sub(r"<[^<>]*>", "TEXT", call)) != call:
        call = shorter
    return call.split()


def extra_words(command: Any, words: list[str]) -> list[str]:
    """The words a command has no argument for; the value after an option belongs to the option."""
    room, positional = 0, []
    takes_value = set()
    for parameter in command.params:
        if parameter.param_type_name == "argument":
            room = len(words) if parameter.nargs < 0 else room + parameter.nargs
        elif not parameter.is_flag:
            takes_value |= set(parameter.opts)
    rest = iter(words)
    for word in rest:
        if word in takes_value:
            next(rest, None)
        elif not word.startswith("-"):
            positional.append(word)
    return positional[room:]


def hz_problem(call: str, root: Any) -> str | None:
    """Why `hz <call>` does not exist, or None; a placeholder such as `<module>` ends the check of the command."""
    command, words = root, hz_words(call)
    while words and hasattr(command, "commands") and re.fullmatch(r"[a-z][a-z0-9-]*", words[0]):
        if words[0] not in command.commands:
            return f"hz {call}: no command {words[0]}"
        command = command.commands[words.pop(0)]
    if words and hasattr(command, "commands") and not words[0].startswith("-"):
        return None
    options = {o for parameter in command.params for o in (*parameter.opts, *parameter.secondary_opts)}
    named = [re.split(r"[=|]", word)[0] for word in words if re.match(r"--[a-z]", word)]
    unknown = [option for option in named if option not in options | {"--help"}]
    if unknown:
        return f"hz {call}: no option {unknown[0]}"
    extra = [] if hasattr(command, "commands") or "..." in words else extra_words(command, words)
    return f"hz {call}: takes no argument {extra[0]}" if extra else None


def test_documents_name_only_hz_commands_that_exist(make_kernel):
    """People and agents type what a document says; a wrong command, option or argument leaves them stuck."""
    root = get_command(build(make_kernel(builtins=True)))
    problems = [
        f"{document.relative_to(REPO)}: {problem}"
        for document in COMMAND_DOCUMENTS
        for call in hz_calls(document.read_text(encoding="utf-8"))
        if (problem := hz_problem(call, root))
    ]
    assert problems == []


def test_finds_hz_commands_that_do_not_exist(make_kernel):
    text = (
        "`hz system nope`, `uv run hz system\ninfo --json`, `hz <module> --help`, `HZ_EXPERT=1 hz --help`\n"
        "```sh\nhz system update --gone # hz not a call\nhz system info | jq .x\nhz system keep NAME --undo\n"
        "hz system keep --plugin NAME --undo\nhz system config set <the key> 'a b'\nhz system tools > 'a file'\n```\n"
        "```text\nhz keeps your profile on this machine.\n```\n"
    )
    root = get_command(build(make_kernel(builtins=True)))
    assert [problem for call in hz_calls(text) if (problem := hz_problem(call, root))] == [
        "hz system update --gone: no option --gone",
        "hz system keep NAME --undo: takes no argument NAME",
        "hz system nope: no command nope",
    ]


def test_every_parameter_setting_and_module_is_described(make_kernel):
    kernel = make_kernel(
        builtins=True,
    )  # first-party plugins too
    missing = [r.qualname for r in kernel.modules if not r.module.summary]
    for item in exposed(kernel, "cli"):
        for parameter in item.parameters:
            metadata = get_args(parameter.annotation)[1:] if get_origin(parameter.annotation) is Annotated else ()
            if not any(isinstance(m, FieldInfo) and m.description for m in metadata):
                missing.append(f"{' '.join(item.path)} {parameter.name}")
    for record, let in kernel.lets(SettingsLet):
        missing += [f"[{record.qualname}] {k}" for k, f in let.model.model_fields.items() if not f.description]
    for _, operation in kernel.lets(OperationLet):
        if not inspect.getdoc(operation.func):
            missing.append(operation.name)
        missing += [
            f"{operation.name} -> {field}" for field in undescribed_fields(operation.signature().return_annotation)
        ]
    assert not missing, f"Undescribed (help text in every head, MCP and OpenAPI output schemas): {missing}"


def undescribed_fields(annotation: object, seen: set[type] | None = None) -> list[str]:
    """`Model.field` for every field without a description in the models an annotation returns, nested ones too."""
    seen = set() if seen is None else seen
    if isinstance(annotation, type) and issubclass(annotation, BaseModel):
        if annotation in seen:
            return []
        seen.add(annotation)
        missing = [f"{annotation.__name__}.{name}" for name, f in annotation.model_fields.items() if not f.description]
        for f in annotation.model_fields.values():
            missing += undescribed_fields(f.annotation, seen)
        return missing
    return [field for arg in get_args(annotation) for field in undescribed_fields(arg, seen)]


def test_finds_undescribed_result_fields():
    class Inner(BaseModel):
        bare: int
        described: int = Field(description="Has one.")

    class Outer(BaseModel):
        inner: list[Inner] = Field(description="Nested.")
        again: dict[str, Inner | None] = Field(description="Seen before.")

    assert undescribed_fields(list[Outer]) == ["Inner.bare"]


SUMMARY_LIMIT = 100
PLURAL_MODULE_NAMES: set[str] = {"access", "docs"}  # names ending in s that are singular or rightly plural


def summary_problems(summary: str) -> list[str]:
    """Why a summary isn't one sentence ending in `.`, at most SUMMARY_LIMIT characters."""
    problems = []
    if len(summary) > SUMMARY_LIMIT:
        problems.append(f"{len(summary)} > {SUMMARY_LIMIT} characters")
    if not summary.endswith(".") or re.search(r"[.!?]\s", summary):
        problems.append("not one sentence ending in '.'")
    return problems


def test_finds_bad_summaries():
    assert summary_problems("List plugins.") == []
    assert summary_problems("List plugins") == ["not one sentence ending in '.'"]
    assert summary_problems("List plugins. Then more.") == ["not one sentence ending in '.'"]
    assert summary_problems("x" * 100 + ".") == ["101 > 100 characters"]


def test_operation_summaries_are_one_short_sentence_and_module_names_singular(make_kernel):
    """Summaries are the help line, the MCP tool description and the OpenAPI summary; they must read well in all."""
    kernel = make_kernel(
        builtins=True,
    )  # first-party plugins too
    problems = [
        f"{record.qualname} {operation.name}: {problem}"
        for record, operation in kernel.lets(OperationLet)
        for problem in summary_problems(operation.summary)
    ]
    problems += [
        f"module {r.qualname}: plural name"
        for r in kernel.modules
        if r.module.name.endswith("s") and r.module.name not in PLURAL_MODULE_NAMES
    ]
    assert not problems


def test_the_core_hosts_no_generated_plugin_pages():
    """Plugins document themselves in their own repositories; the catalog is the only plugin index (ADR 0094)."""
    assert not (Path(__file__).resolve().parents[2] / "docs" / "plugins").exists()
