"""Every `hz ...` command hz shows a person, and what is wrong with it when they type it.

Three times a message named a command that does not exist (December 2026). `printed()` collects the commands from the
Python texts (messages, notices, help, settings, the doctor's fixes), the web app, the Apple apps, scripts and
documents; `problem()` parses one against the real command tree, without running it.

- `told` is a command to run: its arguments must be there. In a help text, a docstring or running prose a command is
  only named, so an argument may be missing; a wrong word or option never passes.
- A value the program or the reader fills in stands for one argument: `{}` (a Python, TypeScript or Swift value),
  `<name>`, `NAME`, `$NAME`, `...`.
- Without backticks nobody can tell a command from prose by its form: "hz keeps your data" is prose, "hz app
  uninstall" a command. It is one when its first word is a command of the tree, or when the text begins with it
  (`alone`: what a button copies, a doctor's fix); it ends at the first word that no argument can take. Then a wrong
  word is prose or a mistake: `PROSE` names the prose.

Read are the texts of hz, the web app, the Apple and desktop apps, the scripts, the documents, the plugin templates, the
plugin catalog, the scenes of the documentation and the issue forms. Not covered: a command put together in any other
way than `f"..."`, `+`, `.format` and `shlex.join`; a wrong first word in the middle of a sentence without backticks,
which nobody can tell from prose; one in a comment; the older `docs/adr` and `docs/research`.

Typer vendors click, so its objects don't match `click.Group` and `click.UsageError`: they are told apart by name.
"""

import ast
import json
import re
import shlex
import subprocess
import tomllib
from collections.abc import Collection, Iterator, Mapping, Sequence
from dataclasses import dataclass, replace
from functools import cache
from itertools import accumulate
from pathlib import Path
from typing import Any

from tests._source_files import part_of, text_of, tree_of

REPO = Path(__file__).resolve().parents[1]
PRINTED_PARTS = range(12)
"""Each case parses source and checks commands against Click. Give both steps room under coverage."""
HOLE = "{}"
COMING = "coming in the next release"
_NOUN = """
added after again alerts and answered answers app application are asked at backend before but came can cannot cant could
cropped did didnt does doesnt draws exited finds for found from grants has hasnt here hides in installs instead is isnt
it itself keeps knows left looked looks makes may must names needs never no now of on only opens or owns printed read
reads refused repeats reports repository restarts right runs says service set sets shows so still that then threw
through to took tries turned until uses waits was watched watches went when which while will with without works would
writes
"""
PROSE = frozenset(_NOUN.split())
"""Words that make `hz`, `hz ui` or a whole command a part of a sentence: "restart hz ui to load it"."""
PLUGINS = frozenset({"clock", "tailscale"})
"""Commands of our own plugins, which are not in this tree."""
EXAMPLES = frozenset({"example", "greet", "harbor", "tool"})
"""Modules made up for a text about writing one."""
LABELS = frozenset({"daemon", "heads.web", "kernel", "modules.system.daemon", "web"})
"""What the activity page calls hz's own processes and areas: `hz web`. No groups: `hz web open` is wrong everywhere."""
GONE = frozenset({"inbox", "receipts", "workflow"})
"""Commands that were planned or renamed: no prose, wherever they stand."""
MISREAD = frozenset({"draws"})
"""The words for the AI show how a block begins (```), and what follows looks like code: "hz draws it below"."""
PRESSED = frozenset({"mail post-answer"})
"""What only a press on its card starts: the name stands in the card's record, and nobody can type it."""
HELP_ONLY = frozenset({"ui"})
"""Groups that take hidden options and so seem to do something, but show their help (a test runs each)."""


@dataclass(frozen=True, order=True)
class Printed:
    """One command as a text shows it: from its first word after `hz` on."""

    file: str
    line: int
    text: str
    quoted: bool = True
    """In backticks or in a block of code: it ends where that ends."""
    told: bool = True
    """A command to run, not only its name."""
    alone: bool = False
    """The text is nothing but this command, as beside a button that copies it."""

    def __str__(self) -> str:
        return f"{self.file}:{self.line}: hz {self.text}"


# ------------------------------------------------------------------------------------------------ is it a command?


def _is(exc: BaseException, name: str) -> bool:
    return any(cls.__name__ == name for cls in type(exc).__mro__)


def _open(word: str) -> bool:
    """Whether a word stands for a value: `{}`, `<name>`, `NAME`, `$NAME`, `...`."""
    return bool(re.search(r"\{\}|<|>|\$|\.\.\.|…", word)) or bool(re.fullmatch(r"[A-Z][A-Z0-9_./:-]*", word))


def _words(text: str) -> list[str]:
    """The words of one command: a chain, a pipe, a redirection and a comment end it, `[--option]` counts as given."""
    text = re.sub(r"<(?:[^<>]|<[^<>]*>)*>", lambda found: f"<{re.sub(r'\W+', '_', found[0])}>", text)
    text = re.sub(r"(?<=\w)['\u2019](?=\w)", "", text)  # "doesnt": no quotation begins there
    text = re.sub(r"(?<!\S)\[(?=[-<A-Z])|(?<=[\w>.…])\](?!\S)", "", text)
    try:
        lexer = shlex.shlex(text, posix=True, punctuation_chars="|&;")
        lexer.whitespace_split, lexer.commenters = True, ""
        words = list(lexer)
    except ValueError:  # an apostrophe in prose, or a quote that ends in another text
        words = text.split()
    end = next(
        (i for i, w in enumerate(words) if re.fullmatch(r"[|&;]+|\d?>+.*|<", w) or w.startswith("#")), len(words)
    )
    return words[:end]


def problem(command: Printed, root: Any) -> str | None:  # noqa: C901, PLR0911, PLR0912 - one answer per way to be wrong
    """What is wrong with a command, or None: it parses, or it isn't one."""
    words = _words(command.text)
    group, path = root, ["hz"]
    with root.make_context("hz", [], resilient_parsing=True) as top:
        parent = top
        while hasattr(group, "commands") and words and not words[0].startswith("-"):
            word = words[0] if command.quoted else words[0].rstrip(".,;:!?)”\"'")
            if _open(word) and len(path) > 1 and (then := [w for w in words[1:2] if w in group.commands]):
                return f"{' '.join(path)} has no command before {then[0]!r}"
            if _open(word) or (len(path) == 1 and word in PLUGINS | EXAMPLES):
                return None  # the program or the reader names the command, or it is none of this tree
            if len(path) == 1 and word in LABELS and (not words[1:] or words[1] in PROSE or word != words[0]):
                return None  # a name of the activity page; with a word after it, a command that doesn't exist
            if "/" in word and set(word.split("/")) <= set(group.commands):
                return None  # several at once: `enable/disable`
            if word not in group.commands:
                if " ".join([*path[1:], word]) in PRESSED | MISREAD:
                    return None
                sure = command.quoted or word in GONE | LABELS
                if not sure and (not word or word in PROSE or (len(path) == 1 and not command.alone)):
                    return None
                return f"{' '.join(path)} has no command {word!r}"
            group, path, ended = group.commands[word], [*path, word], word != words[0]
            if words[0].endswith(":"):
                return None  # the title of what a command printed: "hz team new: checkout"
            words = [] if ended else words[1:]
            parent = parent.__class__(group, info_name=word, parent=parent)
        if hasattr(group, "commands") and not words:
            helps = not group.invoke_without_command or " ".join(path[1:]) in HELP_ONLY
            shown = command.told and (command.quoted or command.alone) and len(path) > 1
            return f"{' '.join(path)} only shows its help" if helps and shown else None
        if not command.quoted:
            words, after = _taken(group, words)
            if command.alone and after and after[0] not in PROSE:
                return f"{' '.join(path)} takes no {after[0]!r}"
        answers = {"--help", "-h", "--install-completion", "--show-completion"} | {
            name for p in group.params if p.is_eager for name in p.opts
        }
        if answers & set(words):
            return None  # it answers by itself and runs nothing
        words = [re.sub(r"(?<=\w)\{\}$", "", word) if word.startswith("-") else word for word in words]
        try:
            group.make_context(path[-1], [_filled(word) for word in words], parent=parent)
        except Exception as exc:  # noqa: BLE001 - click's own errors, told apart by name
            return _meaning(exc, " ".join(path), told=command.told, guessed=any(map(_open, words)))
    return None


def unknown_setting(command: Printed, settings: Mapping[str, Collection[str]]) -> str | None:
    """The setting that a `hz system config` command names although hz has none like it; a plugin's may well exist."""
    named = re.match(r"system config (?:set|unset|get) ([a-z][a-z0-9_.]*[a-z0-9_])(?![\w<{]|\.[\w<{])", command.text)
    if not named:
        return None
    section, _, name = named[1].rpartition(".")
    is_ours = not section or section.split(".")[0] in {table.split(".")[0] for table in settings}
    return named[1] if is_ours and name not in settings.get(section, ()) else None


def _filled(word: str) -> str:
    return "value" if re.fullmatch(r"\.\.\.|…", word) else word


def _meaning(exc: Exception, path: str, *, told: bool, guessed: bool) -> str | None:
    if _is(exc, "Exit"):
        return None  # `--help`, `--version`: it parsed
    if _is(exc, "MissingParameter") or str(exc).endswith("requires an argument."):
        return f"{path}: {exc}" if told else None
    if _is(exc, "BadParameter") and guessed:
        return None  # the value is still to be filled in
    if _is(exc, "UsageError"):
        return f"{path}: {exc}"
    raise exc


def _taken(command: Any, words: Sequence[str]) -> tuple[list[str], list[str]]:
    """A command in running prose: its options and arguments up to the first word that is neither, and what follows.

    Nothing follows a word with a full stop, a comma or the like: the sentence goes on, not the command.
    """
    valued = {name for p in command.params if not getattr(p, "is_flag", False) for name in p.opts if name[0] == "-"}
    room = sum(99 if p.nargs == -1 else p.nargs for p in command.params if p.param_type_name == "argument")
    taken: list[str] = []
    value = False
    for number, word in enumerate(words):
        bare = word.rstrip(".,;:!?)”\"'")
        option = bare.startswith("-") and len(bare) > 1
        if not bare:
            break
        if not (value or option or _open(bare) or room > 0):
            return taken, list(words[number:])
        room -= not (value or option)
        value = option and bare in valued
        taken.append(bare)
        if bare != word:
            break
    return taken, []


# ------------------------------------------------------------------------------------------------ where they stand

COMMAND = re.compile(r"(?<![\w./@$-])hz(?: |[ \t]*\n[ \t]*)(?=[a-z{<\[$A-Z-])")
"""`hz` and a next word, also on the next line; not `/usr/bin/hz`, not the end of another word."""


def _in(text: str, file: str, line: int, *, told: bool) -> Iterator[Printed]:
    """The commands of one text; those in backticks end with them. Rich's `[bold]` is no text."""
    text = re.sub(r"\[/?(?:bold|dim|cyan|green|red|yellow)(?: [a-z]+)?\]", "", text)
    for found in COMMAND.finditer(text):
        at = line + text.count("\n", 0, found.start())
        rest = text[found.end() :]
        before = text[: found.start()]
        quoted = before.count("`") % 2 == 1 and "`" in rest
        rest = rest.split("`", 1)[0] if quoted else rest.split("\n", 1)[0].split("`", 1)[0]
        if before[-1:] in {'"', "'"}:
            rest = rest.split(before[-1], 1)[0]
        yield Printed(file, at, " ".join(rest.split()), quoted, told, alone=text.strip() == f"hz {rest.strip()}")


def _flat(node: ast.AST, known: Mapping[str, str]) -> str | None:
    """The text of an expression, with `{}` for what only the running program knows."""
    if isinstance(node, ast.Constant):
        return node.value if isinstance(node.value, str) else None
    if isinstance(node, ast.JoinedStr):
        return "".join(
            str(one.value) if isinstance(one, ast.Constant) else known.get(_dotted(one.value), HOLE)
            for one in node.values
            if isinstance(one, (ast.Constant, ast.FormattedValue))
        )
    if isinstance(node, ast.Call):
        return _composed(node, known)
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        sides = [_flat(side, known) or known.get(_dotted(side)) for side in (node.left, node.right)]
        return None if sides == [None, None] else "".join(HOLE if side is None else side for side in sides)
    return None


def _composed(node: ast.Call, known: Mapping[str, str]) -> str | None:
    """`shlex.join(["hz", ...])` and `"hz ... {}".format(...)`."""
    func = node.func
    if _dotted(func) == "shlex.join" and node.args and isinstance(node.args[0], ast.List) and node.args[0].elts:
        words = ["..." if isinstance(one, ast.Starred) else _flat(one, known) or HOLE for one in node.args[0].elts]
        return " ".join(words) if words[0] == "hz" else None
    if isinstance(func, ast.Attribute) and func.attr == "format" and (text := _flat(func.value, known)) is not None:
        return re.sub(r"\{[^{}]*\}", HOLE, text)
    return None


def _dotted(node: ast.AST) -> str:
    """The name an expression is: `name` or `module.name`; empty for any other."""
    if isinstance(node, ast.Attribute):
        base = _dotted(node.value)
        return f"{base}.{node.attr}" if base else ""
    return node.id if isinstance(node, ast.Name) else ""


@cache
def _file_of(module: str) -> str:
    """The file of a module of hz, by its path in the repository; empty when there is none."""
    path = f"src/{module.replace('.', '/')}"
    return next((file for file in (f"{path}.py", f"{path}/__init__.py") if text_of(file)), "")


@cache
def _constants(module: str) -> dict[str, str]:
    """The texts a module of hz names at its top: `FIX_COMMAND = "hz system doctor fix"`."""
    return _named(tree_of(file)) if (file := _file_of(module)) else {}


def _named(tree: ast.Module) -> dict[str, str]:
    texts: dict[str, str] = {}
    for node in tree.body:
        target = node.targets[0] if isinstance(node, ast.Assign) else None
        text = _flat(node.value, texts) if isinstance(node, ast.Assign) else None
        if isinstance(target, ast.Name) and text is not None:
            texts[target.id] = text
    return texts


def _statements(node: ast.AST) -> Iterator[ast.AST]:
    """Every statement below a node, without looking into the expressions."""
    for part in ("body", "orelse", "finalbody", "handlers", "cases"):
        for one in getattr(node, part, ()):
            yield one
            yield from _statements(one)


def _known(tree: ast.Module, source: str) -> dict[str, str]:
    """What a name in a module's texts stands for, also one it imports; only files that can name one are parsed."""
    known = _named(tree)
    for node in _statements(tree):
        if isinstance(node, ast.ImportFrom) and node.module and not node.level:
            for alias in node.names:
                name = alias.asname or alias.name
                if f"\n{alias.name} = " in text_of(_file_of(node.module)):
                    known |= {name: text} if (text := _constants(node.module).get(alias.name)) is not None else {}
                if f"{name}." in source and _file_of(f"{node.module}.{alias.name}"):
                    known |= {f"{name}.{key}": text for key, text in _constants(f"{node.module}.{alias.name}").items()}
    return known


ASKS = frozenset({"_has_command"})
"""Functions that compare a command and print none."""
NAMED = frozenset({"description", "help", "title", "doc", "epilog"})
"""Keywords whose text explains an option or a field: a command in it is named, not told."""


def in_python(source: str, file: str = "text.py") -> Iterator[Printed]:
    """The commands in the texts of a Python file; comments are no texts."""
    tree = ast.parse(source)
    known = _known(tree, source)
    names = {re.escape(name.rpartition(".")[2]) for name, text in known.items() if "hz" in text}
    telling = re.compile(rf"\b(?:{'|'.join(['hz', *sorted(names)])})\b")
    before = [0, *accumulate(bool(telling.search(line)) for line in source.split("\n"))]

    def silent(node: ast.stmt) -> bool:
        """Whether no line of a statement can tell a command: most of them, so the walk leaves them out."""
        first = min((one.lineno for one in getattr(node, "decorator_list", [])), default=node.lineno)
        return before[node.end_lineno or node.lineno] == before[min(first, node.lineno) - 1]

    def walk(node: ast.AST, *, told: bool) -> Iterator[Printed]:
        if isinstance(node, ast.stmt) and silent(node):
            return
        if isinstance(node, ast.Compare) or (isinstance(node, ast.Call) and _dotted(node.func) in ASKS):
            return
        text = known.get(_dotted(node)) if isinstance(node, (ast.Name, ast.Attribute)) else _flat(node, known)
        if text is not None:
            yield from _in(text, file, getattr(node, "lineno", 1), told=told)
            if isinstance(node, ast.JoinedStr):
                for one in node.values:
                    if isinstance(one, ast.FormattedValue) and not isinstance(one.value, (ast.Name, ast.Attribute)):
                        yield from walk(one.value, told=told)
            return
        for child in ast.iter_child_nodes(node):
            named = isinstance(child, ast.Expr) and isinstance(child.value, ast.Constant)
            named |= isinstance(node, ast.Call) and _dotted(node.func) == "Module"
            named |= isinstance(child, ast.keyword) and child.arg in NAMED
            named |= node in tree.body and isinstance(node, ast.Assign)  # told where the constant is used
            yield from walk(child, told=told and not named)

    yield from walk(tree, told=True)


STRINGS = re.compile(
    r"""//[^\n]*|/\*.*?\*/|\"{3}.*?\"{3}|"(?:\\.|[^"\\\n])*"|'(?:\\.|[^'\\\n])*'|`(?:\\.|[^`\\])*`|(?<!=)>(?:(?!/\*|(?<!:)//)(?:[^<>{}]|\{[\w.]+\}))*<""",
    re.DOTALL,
)
"""Comments (skipped), quoted texts, template texts and the text between two tags."""


def in_code(source: str, file: str = "text.tsx") -> Iterator[Printed]:
    """The commands in the texts of a TypeScript, JavaScript, HTML or Swift file."""
    for found in STRINGS.finditer(source):
        text = found[0]
        if text.startswith(("//", "/*")):
            continue
        line = source.count("\n", 0, found.start()) + 1
        text = text[3:-3] if text.startswith('"""') else text[1:-1]
        inside = re.sub(r"\$?\{[^{}]*\}|\\\((?:[^()]|\([^()]*\))*\)", HOLE, text).replace("\\n", "\n")
        yield from _in(inside.replace('\\"', '"').replace("\\`", "`"), file, line, told=True)


FENCE = re.compile(r"^([ \t]*)(```+|~~~+)([^\n]*)\n(.*?)^[ \t]*\2", re.DOTALL | re.MULTILINE)
INLINE = re.compile(r"(`+)(.+?)\1", re.DOTALL)
SHELL = frozenset({"bash", "sh", "shell", "console", "zsh"})


def in_markdown(text: str, file: str = "text.md") -> Iterator[Printed]:
    """The commands of a document: to run in its shell blocks, named in its inline code."""
    for block in FENCE.finditer(text):
        line, kind = text.count("\n", 0, block.start()) + 2, block[3].strip().split(" ")[0]
        if kind in SHELL:
            yield from _in_shell(block[4], file, line)
        elif kind in {"", "text"}:  # what a terminal shows, a table, or a command: nobody says which
            yield from (replace(one, quoted=False) for one in _in_shell(block[4], file, line))
    prose = FENCE.sub(lambda block: "\n" * block[0].count("\n"), text)
    for code in INLINE.finditer(prose):
        line = prose.count("\n", 0, code.start()) + 1
        around = prose[prose.rfind("\n", 0, code.start()) + 1 :].split("\n", 1)[0]
        if COMING not in around:
            yield from _in(f"`{code[2]}`", file, line, told=False)


def _in_shell(text: str, file: str, line: int) -> Iterator[Printed]:
    """The commands of shell lines: comments dropped, continued lines joined."""
    text = re.sub(r"[ \t]*\\\n[ \t]*", "\x00", text)
    for number, each in enumerate(text.split("\n")):
        code = re.sub(r"(?:^|(?<=\s))#.*", "", each.replace("\x00", " "))
        at = line + number + text[: text.find(each)].count("\x00")
        for part in re.split(r"&&|\|\||[;|()`]", code):
            for one in COMMAND.finditer(part):
                before, rest = part[: one.start()], re.split(r"\s{2,}", part[one.end() :])[0]  # a second column
                if opened := next((sign for sign in "\"'" if before.count(sign) % 2), None):
                    rest = rest.split(opened, 1)[0]
                if not re.search(r"\b(?:echo|printf|say)\b", before):
                    yield Printed(file, at, " ".join(rest.split()))


# ------------------------------------------------------------------------------------------------ all of them

PAST = ("CHANGELOG.md", "docs/adr/", "docs/research/", "research/", "docs/CLI_REFERENCE.md")
"""What was true when it was written (changes, decisions, research), and the reference, which is made from the tree."""
NAMES = frozenset({"web/src/lib/readOnlyCommands.ts"})
"""Lists of commands by name: nobody is told to run them as they stand there."""
MADE_UP = ("tests/", "desktop/e2e/", "web/e2e/", "web/src/test/", "apple/tests/", "src/heinzel/heads/web/static/")


@cache
def _files() -> tuple[str, ...]:
    names = subprocess.run(
        ["git", "ls-files", "-co", "--exclude-standard"],
        cwd=REPO,
        capture_output=True,
        text=True,
        check=True,
        timeout=60,
    ).stdout.splitlines()
    return tuple(name for name in names if not name.startswith((*PAST, *MADE_UP)) and (REPO / name).is_file())


def _tables(source: str, file: str) -> Iterator[Printed]:
    """The commands in the texts of a JSON or TOML file."""
    data = json.loads(source) if file.endswith(".json") else tomllib.loads(source)

    def texts(value: object) -> Iterator[str]:
        if isinstance(value, str):
            yield value
        elif isinstance(value, dict):
            yield from (text for one in value.values() for text in texts(one))
        elif isinstance(value, list):
            if value and value[0] == "hz":
                yield shlex.join(map(str, value))
            else:
                yield from (text for one in value for text in texts(one))

    for text in texts(data):
        yield from _in(text, file, source.count("\n", 0, max(source.find(text.split("\n")[0]), 0)) + 1, told=True)


READERS = {
    ".py": in_python,
    ".md": in_markdown,
    ".sh": lambda source, file: _in_shell(source, file, 1),
    "Makefile": lambda source, file: _in_shell(source.replace("@", ""), file, 1),
    ".yml": lambda source, file: _in(source, file, 1, told=False),
    ".yaml": lambda source, file: _in(source, file, 1, told=False),
    ".json": _tables,
    ".toml": _tables,
    **dict.fromkeys((".ts", ".tsx", ".js", ".mjs", ".html", ".swift"), in_code),
}
"""How the commands of each kind of file are read. A template is read as what it makes."""
WHERE = {
    ".json": ("docs/_data/catalog.json",),
    ".toml": ("docs/scenes.toml",),
    ".yml": (".github/ISSUE", "copier.yml", "template/"),
}
"""The files of a kind that hold texts for people, where others only hold data or steps of CI."""


def read(name: str) -> Iterator[Printed]:
    """The commands of one file; none of a file that holds no text for people."""
    made = name.removesuffix(".jinja")
    kind = Path(made).suffix or Path(made).name
    if kind not in READERS or not name.startswith(WHERE.get(kind, "")):
        return
    if re.search(r"\.test\.tsx?$|_test\.py$|schema\.d\.ts$", made):
        return
    source = (REPO / name).read_text(encoding="utf-8", errors="replace")
    if made != name:  # a value of the template stands for one word, its conditions for nothing
        source = re.sub(r"\[%.*?%\]|\[#.*?#\]", "", re.sub(r"\[\[.*?\]\]", "VALUE", source), flags=re.DOTALL)
    if kind == ".sh":
        source = source.replace('"$hz" ', "hz ")
    if re.search(r"\bhz\b|COMMAND", source):
        found = READERS[kind](source, name)
        named = name.startswith("scripts/") or name in NAMES
        yield from (replace(one, told=False) for one in found) if named else found


@cache
def printed(part: int | None = None) -> tuple[Printed, ...]:
    """Every command hz shows somewhere, or those of a part of its files (`PRINTED_PARTS`)."""
    files = [name for name in _files() if part is None or part_of(name, len(PRINTED_PARTS)) == part]
    return tuple(sorted({one for name in files for one in read(name)}))
