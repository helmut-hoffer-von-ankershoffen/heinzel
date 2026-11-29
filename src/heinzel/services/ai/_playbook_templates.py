"""Load playbook templates from local files (ADR 0037)."""

from collections.abc import Iterable
from pathlib import Path

from heinzel.spec._playbook_declarations import TEMPLATE_SUFFIX, ContractTemplate


def templates_in(paths: Iterable[Path | ContractTemplate]) -> tuple[ContractTemplate, ...]:
    """Templates from `ContractTemplate`s, template files and directories of `*.prose.md` files, sorted by name.

    Raises:
        ValueError: If a file is invalid or two templates share a name.
        OSError: If a file can't be read.
    """
    found: list[ContractTemplate] = []
    for item in paths:
        if isinstance(item, ContractTemplate):
            found.append(item)
        elif item.is_dir():
            found += [ContractTemplate.from_file(p) for p in sorted(item.glob(f"*{TEMPLATE_SUFFIX}")) if p.is_file()]
        else:
            found.append(ContractTemplate.from_file(item))
    names = [t.name for t in found]
    if duplicates := sorted({n for n in names if names.count(n) > 1}):
        msg = f"Two templates are named {duplicates[0]!r}"
        raise ValueError(msg)
    return tuple(sorted(found, key=lambda t: t.name))


templates_in.__module__ = "heinzel.kernel.ai._playbooks"
