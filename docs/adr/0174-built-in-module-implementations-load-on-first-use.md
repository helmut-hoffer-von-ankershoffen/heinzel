---
status: accepted
date: 2026-11-28
implementation: built
decision-makers: coordinator
related: 0002, 0004, 0169
---

# 0174: Built-in module implementations load on first use

## Context and Problem Statement

Every `hz` call boots the kernel, and the kernel discovers every built-in module by importing its package
([ADR 0004](0004-discovery-through-packages-and-entry-points.md)). A package's `__init__.py` is its declaration
(`Module(...)`, settings, services, operations, jobs, lets), but it imports the implementation files at module level
too, so `hz --version` loaded 286 of the 344 built-in files. On hosted Linux runners each call took 2 to 3 s, and the
README procedure (about 15 calls) overran its 100 s budget. The command tree, help, OpenAPI and MCP schemas need the
declarations; how do we stop loading the implementations without changing any of them?

## Decision Drivers

- Help, `--command-tree`, REST and web OpenAPI, MCP tool schemas and command output stay byte-identical.
- Historical import paths (`from heinzel.modules.org import install_reminders`), class identity, pickling and every
  monkeypatch seam keep working; the layering (spec, services, kernel) is untouched.
- A declaration that grows an implementation dependency is caught by a test, not by a slow runner.
- Plugins need no change.

## Considered Options

- **PEP 810 lazy imports, declared per file with `__lazy_modules__`** (chosen)
- **A generated declaration manifest** read instead of importing packages: the kernel, the injector and every head
  read live `Let` objects (functions, pydantic types, service classes); a manifest would need a second, serialized
  model of all of them and a parity proof for each head.
- **A split declaration module per package** (`_declaration.py` plus `_impl.py`): moves hundreds of names, and each
  moved class needs the cross-version identity facades of a move; the same laziness comes from the import statement.
- **Function-local imports**: changes the historical module attributes and their patch seams.
- **Global lazy imports** (`-X lazy_imports=all`): breaks import cycles in the kernel facades and makes import-time
  side effects of every package lazy.

## Decision Outcome

Chosen option: **PEP 810 lazy imports declared with `__lazy_modules__`**, because the declaration stays where it is,
the names stay where they were, and Python resolves them on first use.

1. Every file under `heinzel.modules` lists in a literal, sorted `__lazy_modules__` the built-in modules
   (`heinzel.modules.*`) it imports at module level but uses only inside functions. Python 3.15 binds those names
   lazily; a module that the declaration reads at import (a settings model, a service class, a decorator argument,
   a type in a signature or a class body) stays eager.
2. The implementation file loads when an operation, job, provider or service factory first touches the name: a call,
   an attribute read on the package, `from package import name`, or `monkeypatch.setattr` (which reads the old value
   first). After that the name is the same object as before, so identity, pickling and patches behave as they did.
3. Discovery, the kernel and the heads do not change. Help, OpenAPI and MCP schemas read the same declarations.
4. Only built-in modules use it; a plugin may add its own `__lazy_modules__` (opt-in), nothing else changes for it.
5. The resident manifest (`tests/fixtures/published_resident/record.py`) records each binding still pending after
   boot as a `lazy` line: like an import inside a function, it loads a file of the new tree after an in-place update,
   and the cross-version test checks it from the next release on.
6. The process that replaces hz's files loads every built-in module right before (`services.install._replaced_files`),
   about a second of work: from then on it takes nothing from the disk, whatever the new version has or lacks.
7. A server, a daemon or an MCP process whose files another process replaced answers what it can no longer load with
   one sentence instead of an import error: the web server "is being updated" (HTTP 503), the others "was updated while
   this ran". A checkout never counts as replaced, so a bug there looks like one.
8. Before a server or the daemon ends in favour of the installed hz, that one starts once in a process of its own
   (`services.install._start_check`): it loads what a server loads and finds every file it was installed with. While it
   doesn't, the process stays and looks again, a server after ten minutes with the command that repairs the
   installation in the log and in Settings. As in an update's trial start (ADR 0116), slow is not broken: one that
   needed longer than its minute is asked again with twice the time, up to 15 minutes, and nobody has to repair it.
   One that took the 15 minutes twice in a row hangs: from then on it counts as one that doesn't start, and the
   server also asks for a newer release, which its command then installs.
9. No restart that nobody asked for happens in front of a meeting countdown: the web server's own, the one at the end
   of an automatic update and the one an open window asks for wait for the hold of the Mac app's update.
   After two hours of holding it takes the next minute in which no countdown counts and no meeting card is up.
   A person who asks for a restart gets it. The 12 hours between two restarts on Stable (ADR 0137) are for what
   automatic updates install; an hz that a person installed is loaded without that wait.
10. (Amended 24 December 2026.) A model of Core is built when it is first used, not when its file is imported:
    it derives from `heinzel.spec._model.BaseModel`. A plugin's model is still built at once, so that a broken one
    is named when the plugin loads.
11. (Amended 24 December 2026.) A person's command of Core that declares that it only reads starts without the
    plugins, with the kernel of a job's run ([ADR 0169](0169-the-background-service-is-a-resident-scheduler.md)):
    whatever a plugin may change loads them all first. Commands that change something, servers, help and a plugin's
    own commands have every plugin from the start: an update replaces files, and a plugin loaded after it would be a
    new one in an old hz. A shell's Tab inside one of Core's groups needs none either: a plugin's module whose name is
    taken is skipped with all its submodules, so nothing of a plugin stands there. Only when an operation of the group
    lacks a service, which a plugin may provide, and for the first word after `hz`, Tab loads them all.

### Consequences

- Good: `hz --version` loads about a third fewer built-in files; the CLI start is faster on every call and head.
- Good: the declaration files say in one place which implementation modules they defer.
- Good: a command that asks for no plugin takes about half the time with seven of them installed.
- Neutral: with a broken plugin a reading command of Core no longer writes the bare event name
  `kernel.discovery.skipped` to stderr, also where it loads the plugins later. `hz system info`, the doctor and the
  plugin list name the plugin and its error as before.
- Bad: an import error in a deferred file surfaces at the first call, not at boot; a test resolves every lazy
  binding of every built-in module so that it surfaces in CI.
- Bad: a module whose import has side effects must not be listed; the test keeps listed modules to those whose
  names only function bodies use.
- Bad: service classes, settings models and signature types still load at boot. Making them cheap needs a split of
  the service classes, which this record leaves open.

### Confirmation

`tests/unit/kernel/lazy_modules_test.py` fails when a module-level built-in import used only by functions is missing
from `__lazy_modules__`, when a listed module is not imported, when a lazy binding does not resolve, and when the
CLI start loads a sentinel implementation. Ruff's TID255 fails when a listed module is resolved at import anyway.
`tests/unit/model_build_test.py` builds every model of Core and limits how many a start builds.
`tests/unit/heads/command_start_test.py` compares commands with really installed plugins with a full start.

## More Information

- [PEP 810](https://peps.python.org/pep-0810/): explicit lazy imports, Python 3.15.
- Measured timings and the parity method are in the pull request that built this record.
