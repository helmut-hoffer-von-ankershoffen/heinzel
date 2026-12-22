"""Every `hz ...` command hz shows a person, and what is wrong with it when they type it.

Three times a message named a command that does not exist (December 2026). `printed()` collects the commands from the
Python texts (messages, notices, help, settings, the doctor's fixes), the web app, the Apple apps, scripts and
documents; `problem()` parses one against the real command tree, without running it.

- `told` is a command to run: its arguments must be there. In a help text, a docstring or running prose a command is
  only named, so an argument may be missing; a wrong word or option never passes.
- A value the program or the reader fills in stands for one argument: `{}` (a Python, TypeScript or Swift value),
  `<name>`, `NAME`, `$NAME`, `...`.
- Without backticks nobody can tell a command from prose by its form: "hz keeps your data" is prose, "hz app
  uninstall" a command. It is one when its first word is a command of the tree; it ends at the first word that no
  argument can take. Then a wrong word after a group is prose or a mistake: `PROSE` names the prose.

Typer vendors click, so its objects don't match `click.Group` and `click.UsageError`: they are told apart by name.
"""

import ast
import re
import shlex
import subprocess
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass, replace
from functools import cache
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parents[1]
SOURCE = REPO / "src/heinzel"
HOLE = "{}"
COMING = "coming in the next release"
_NOUN = """
after again and answers app application are at before but can cannot can't did didn't does for from has here in
instead is it keeps may must names needs now of on only or reports repository right runs says service shows so that
then through to until uses was went when which while will with without
"""
PROSE = frozenset(_NOUN.split())
"""Words after `hz ui`, `hz app` and other groups that make it a noun ("restart hz ui to load it"), not a command."""
PLUGINS = frozenset({"clock", "tailscale"})
"""Commands of our own plugins, which are not in this tree."""
EXAMPLES = frozenset({"example", "greet", "harbor", "tool"})
"""Modules made up for a text about writing one."""
LABELS = frozenset({"daemon", "heads.web", "kernel", "modules.system.daemon", "web"})
"""What the activity page calls hz's own processes and areas: `hz web`."""
GONE = frozenset({"inbox", "receipts", "workflow"})
"""Commands that were planned or renamed: no prose, wherever they stand."""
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


def problem(command: Printed, root: Any) -> str | None:  # noqa: C901, PLR0911 - one answer per way to be wrong
    """What is wrong with a command, or None: it parses, or it isn't one."""
    words = _words(command.text)
    group, path = root, ["hz"]
    with root.make_context("hz", [], resilient_parsing=True) as top:
        parent = top
        while hasattr(group, "commands") and words and not words[0].startswith("-"):
            word = words[0] if command.quoted else words[0].rstrip(".,;:!?)”\"'")
            if _open(word) or (len(path) == 1 and word in PLUGINS | EXAMPLES | LABELS):
                return None  # the program or the reader names the command, or it is none of this tree
            if "/" in word and set(word.split("/")) <= set(group.commands):
                return None  # several at once: `enable/disable`
            if word not in group.commands:
                if not command.quoted and word not in GONE and (len(path) == 1 or not word or word in PROSE):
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
            words = _taken(group, words)
        answers = {"--help", "-h"} | {name for p in group.params if p.is_eager for name in p.opts}
        if answers & set(words):
            return None  # it answers by itself and runs nothing
        words = [re.sub(r"(?<=\w)\{\}$", "", word) if word.startswith("-") else word for word in words]
        try:
            group.make_context(path[-1], [_filled(word) for word in words], parent=parent)
        except Exception as exc:  # noqa: BLE001 - click's own errors, told apart by name
            return _meaning(exc, " ".join(path), told=command.told, guessed=any(map(_open, words)))
    return None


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


def _taken(command: Any, words: Sequence[str]) -> list[str]:
    """The words of a command in running prose: its options and arguments, up to the first word that is neither."""
    valued = {name for p in command.params if not getattr(p, "is_flag", False) for name in p.opts if name[0] == "-"}
    room = sum(99 if p.nargs == -1 else p.nargs for p in command.params if p.param_type_name == "argument")
    taken: list[str] = []
    value = False
    for word in words:
        bare = word.rstrip(".,;:!?)”\"'")
        option = bare.startswith("-") and len(bare) > 1
        if not bare or not (value or option or _open(bare) or room > 0):
            break
        room -= not (value or option)
        value = option and bare in valued
        taken.append(bare)
        if bare != word:
            break
    return taken


# ------------------------------------------------------------------------------------------------ where they stand

COMMAND = re.compile(r"(?<![\w./@$-])hz (?=[a-z{<\[$A-Z-])")
"""`hz` and a next word; not `/usr/bin/hz`, not the end of another word."""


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


type Constants = dict[str, dict[str, str]]


def _flat(node: ast.AST, known: Mapping[str, str]) -> str | None:
    """The text of an expression, with `{}` for what only the running program knows."""
    if isinstance(node, ast.Constant):
        return node.value if isinstance(node.value, str) else None
    if isinstance(node, ast.JoinedStr):
        return "".join(
            str(one.value) if isinstance(one, ast.Constant) else known.get(ast.unparse(one.value), HOLE)
            for one in node.values
            if isinstance(one, (ast.Constant, ast.FormattedValue))
        )
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        sides = [_flat(side, known) or known.get(ast.unparse(side)) for side in (node.left, node.right)]
        return None if sides == [None, None] else "".join(HOLE if side is None else side for side in sides)
    return None


@cache
def _constants() -> Constants:
    """The texts each module of hz names at its top: `FIX_COMMAND = "hz system doctor fix"`."""
    found: Constants = {}
    for path in SOURCE.rglob("*.py"):
        name = ".".join(path.relative_to(SOURCE.parent).with_suffix("").parts).removesuffix(".__init__")
        found[name] = _named(ast.parse(path.read_text(encoding="utf-8")))
    return found


def _named(tree: ast.Module) -> dict[str, str]:
    texts: dict[str, str] = {}
    for node in tree.body:
        target = node.targets[0] if isinstance(node, ast.Assign) else None
        text = _flat(node.value, texts) if isinstance(node, ast.Assign) else None
        if isinstance(target, ast.Name) and text is not None:
            texts[target.id] = text
    return texts


def _known(tree: ast.Module) -> dict[str, str]:
    """What a name in a module's texts stands for, also one it imports."""
    constants = _constants()
    known = _named(tree)
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom) and node.module and not node.level:
            for alias in node.names:
                name = alias.asname or alias.name
                if (text := constants.get(node.module, {}).get(alias.name)) is not None:
                    known[name] = text
                known |= {
                    f"{name}.{key}": text for key, text in constants.get(f"{node.module}.{alias.name}", {}).items()
                }
    return known


ASKS = frozenset({"_has_command"})
"""Functions that compare a command and print none."""
NAMED = frozenset({"description", "help", "title", "doc", "epilog"})
"""Keywords whose text explains an option or a field: a command in it is named, not told."""


def in_python(source: str, file: str = "text.py") -> Iterator[Printed]:
    """The commands in the texts of a Python file; comments are no texts."""
    tree = ast.parse(source)
    known = _known(tree)

    def walk(node: ast.AST, *, told: bool) -> Iterator[Printed]:
        if isinstance(node, ast.Compare) or (isinstance(node, ast.Call) and ast.unparse(node.func) in ASKS):
            return
        text = known.get(ast.unparse(node)) if isinstance(node, (ast.Name, ast.Attribute)) else _flat(node, known)
        if text is not None:
            yield from _in(text, file, getattr(node, "lineno", 1), told=told)
            if isinstance(node, ast.JoinedStr):
                for one in node.values:
                    if isinstance(one, ast.FormattedValue) and not isinstance(one.value, (ast.Name, ast.Attribute)):
                        yield from walk(one.value, told=told)
            return
        for child in ast.iter_child_nodes(node):
            named = isinstance(child, ast.Expr) and isinstance(child.value, ast.Constant)
            named |= isinstance(node, ast.Call) and ast.unparse(node.func) == "Module"
            named |= isinstance(child, ast.keyword) and child.arg in NAMED
            named |= node in tree.body and isinstance(node, ast.Assign)  # told where the constant is used
            yield from walk(child, told=told and not named)

    yield from walk(tree, told=True)


STRINGS = re.compile(
    r"""//[^\n]*|/\*.*?\*/|"(?:\\.|[^"\\\n])*"|'(?:\\.|[^'\\\n])*'|`(?:\\.|[^`\\])*`|(?<!=)>(?:(?!/\*|(?<!:)//)[^<>{}])*<""",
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
        inside = re.sub(r"\$\{[^{}]*\}|\\\((?:[^()]|\([^()]*\))*\)", HOLE, text[1:-1]).replace("\\n", "\n")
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
                if before[-1:] in {'"', "'"}:
                    rest = rest.split(before[-1], 1)[0]
                if not re.search(r"\b(?:echo|printf|say)\b", before):
                    yield Printed(file, at, " ".join(rest.split()))


# ------------------------------------------------------------------------------------------------ all of them

PAST = ("CHANGELOG.md", "docs/adr/", "docs/research/", "research/", "docs/CLI_REFERENCE.md")
"""What was true when it was written (changes, decisions, research), and the reference, which is made from the tree."""
NAMES = frozenset({"web/src/lib/readOnlyCommands.ts"})
"""Lists of commands by name: nobody is told to run them as they stand there."""
MADE_UP = ("tests/", "web/e2e/", "web/src/test/", "apple/tests/", "src/heinzel/heads/web/static/")


def _files() -> list[str]:
    names = subprocess.run(
        ["git", "ls-files", "-co", "--exclude-standard"],
        cwd=REPO,
        capture_output=True,
        text=True,
        check=True,
        timeout=60,
    ).stdout.splitlines()
    return [name for name in names if not name.startswith((*PAST, *MADE_UP)) and (REPO / name).is_file()]


@cache
def printed() -> tuple[Printed, ...]:
    """Every command hz shows somewhere."""
    found: set[Printed] = set()
    for name in _files():
        kind = Path(name).suffix
        if kind not in {".py", ".ts", ".tsx", ".js", ".mjs", ".html", ".swift", ".md", ".sh", ".yml"}:
            continue
        if re.search(r"\.test\.tsx?$|_test\.py$|schema\.d\.ts$", name):
            continue
        source = (REPO / name).read_text(encoding="utf-8", errors="replace")
        if "hz " not in source and "FIX_COMMAND" not in source and "COMMAND" not in source:
            continue
        if kind == ".py":
            if name.startswith("src/"):
                found |= set(in_python(source, name))
        elif kind == ".md":
            found |= set(in_markdown(source, name))
        elif kind == ".sh":
            found |= set(_in_shell(source, name, 1))
        elif kind == ".yml":
            found |= set(_in(source, name, 1, told=False)) if name.startswith(".github/ISSUE") else set()
        else:
            found |= {replace(one, told=False) if name in NAMES else one for one in in_code(source, name)}
    return tuple(sorted(found))
