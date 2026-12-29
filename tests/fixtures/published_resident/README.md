# Published resident manifests

`record.py` boots a published wheel and records resident names, class definitions and lazy imports. The
cross-version tests use these manifests to check what a process can still import after updating in place.

Updates start from 0.9.66 or later ([ADR 0180](../../../docs/adr/0180-updates-start-from-0-9-66-or-later.md)), so the update
checks read the manifest of that release, of 0.9.98, which everybody on Stable has, of 0.9.99rc33, the last one with the
earlier names of the channel Dev, of 0.9.99rc62, whose app shows the cards of a chat, of 0.9.99rc74 and of 0.9.99rc93,
the newest one published when 0.9.99rc94 was made.

## Core 0.9.66

- PyPI wheel `heinzel-0.9.66-py3-none-any.whl` has SHA-256
  `ab43c62a8d29d66c081c9b2f2d8960c26d756e4057bcb62d3560955055b73df3`. The downloaded bytes matched the digest in
  the [PyPI release metadata](https://pypi.org/pypi/heinzel/0.9.66/json).
- Two runs of `record.py` against that local wheel with CPython 3.15, isolated uv environments and fresh private
  homes produced identical text. Each ran outside the checkout with its own home, configuration, data, cache and
  state directories.
- The manifest records 454 resident modules, 219 defining modules and 518 lazy imports. Compressed with
  `gzip -n -9`, its SHA-256 is `aed03cac3902a49280ddbd1b42ec85d82d9af74ee2af2e562dd21d11f4a05cbd`.

## Core 0.9.98

- PyPI wheel `heinzel-0.9.98-py3-none-any.whl` has SHA-256
  `591fc22485fe474d243b9fca44f09122e3588eb88bd56fa70a414347819a8189`, as the
  [PyPI release metadata](https://pypi.org/pypi/heinzel/0.9.98/json) says; uv installed it from there.
- Two runs each of `record.py`, `record.py web` and `record.py daemon` with CPython 3.15, isolated uv environments and
  fresh private homes produced identical text.
- `0.9.98` records 489 resident modules, 247 defining modules and 535 lazy imports. Compressed with `gzip -n -9`, its
  SHA-256 is `d0889e3bcd3336a245b0b50d816e45d908ba5579bd512ae6f98e9d75dbb338dd`.
- `0.9.98-web`, the web server after a window opened, records 601 resident modules, 325 defining modules and 521 lazy
  imports; its SHA-256 is `4606dbfd0e60bbf93eac1888e3887429020780d7213e86a47cdfebb2a256aeaa`.
- `0.9.98-daemon`, the background service after its first job ended, records 525 resident modules, 273 defining modules
  and 521 lazy imports; its SHA-256 is `7e049eeeca8adf1982f000459653fa863481d3742ba161dd8fb1a7833f09a7af`. What it
  starts after an update comes from the new files; it goes on with the old ones itself, and so does a child that already
  runs (the worker of the reminders for up to five minutes).
- `record.py` loads the command line first, as `hz` does. Since this release the kernel alone no longer loads it, and
  what a command never lacks would be reported.

## Core 0.9.99rc33

- PyPI wheel `heinzel-0.9.99rc33-py3-none-any.whl` has SHA-256
  `a0de55e0a977fa60b9cf9b647a422c3183ddd579666abec4379fb88051658743`, as the
  [PyPI release metadata](https://pypi.org/pypi/heinzel/0.9.99rc33/json) says; uv installed it from there.
- Two runs of `record.py` with CPython 3.15, isolated uv environments and fresh private homes produced identical text.
- The manifest records 524 resident modules, 272 defining modules and 591 lazy imports. Compressed with
  `gzip -n -9`, its SHA-256 is `632f42358e5e8d89cb15e0791f48ef8b66133162f028373a3b334ea7c59716a7`.

`0.9.99rc33-web` is the same release as the web server, recorded with `record.py web` after a window opened: what an
update by another process replaces beneath it until it restarts. It records 652 resident modules, 358 defining
modules and 585 lazy imports; its SHA-256 is `b24c05d29287391d79e82763be90eff763c12e9082640af571ed3d63dfe1d2d3`.

## Core 0.9.99rc62

- PyPI wheel `heinzel-0.9.99rc62-py3-none-any.whl` has SHA-256
  `f12d5b9e3eeb89bc469d0cc9efbe64c3d0d2463fbff8f4b4dd908ba163cc74ed`, as the
  [PyPI release metadata](https://pypi.org/pypi/heinzel/0.9.99rc62/json) says; uv installed it from there.
- Two runs of `record.py` and two of `record.py web` with CPython 3.15, isolated uv environments and fresh private homes
  each produced identical text.
- `0.9.99rc62` records 547 resident modules, 296 defining modules and 664 lazy imports. Compressed with `gzip -n -9`,
  its SHA-256 is `3042302f8b889043a1734e35d9fa70a67ddda6a519e6c00f676e4165bd71de8c`.
- `0.9.99rc62-web` records 717 resident modules, 408 defining modules and 668 lazy imports; its SHA-256 is
  `7d4e0b9ef66f69539f1b06d7f7930d52077f142f2e03b0f40dfaa71c5fe40041`.

## Core 0.9.99rc74

- The first release with jobs for a Heinzel. Read from the source of its tag, commit
  `2bba6333b0a4d2456e334c01db30e8fa5486fbd0`, by the `record.py` of that commit, not from the published wheel. A checkout
  takes its version from what is installed, so the first line was corrected to `version 0.9.99rc74` by hand; for the
  web server the built app of a later checkout was put in place, which has no Python in it.
- Two runs each of `record.py`, `record.py web` and `record.py daemon` with CPython 3.15 and fresh private homes produced
  identical text.
- `0.9.99rc74` records 591 resident modules, 324 defining modules and 697 lazy imports. Compressed with `gzip -n -9`,
  its SHA-256 is `4502b7ae7623845d666f3dc6069f73dac4aa4c033fff0ba5ec05e8e933cc2456`.
- `0.9.99rc74-web` records 737 resident modules, 423 defining modules and 706 lazy imports; its SHA-256 is
  `47482d371ac5cd26136ce56c05410c36ae55dfb8fc8f1268905b79df79b32d6f`.
- `0.9.99rc74-daemon` records 623 resident modules, 347 defining modules and 688 lazy imports; its SHA-256 is
  `57ba80bba620e8881c1dcb8f44ab337c8d57b537c6505d70ee1b6321e9742800`.

## Core 0.9.99rc93

- PyPI wheel `heinzel-0.9.99rc93-py3-none-any.whl` has SHA-256
  `442b6ad94536d4119f3128ce734c779183127b3a13ca718a29d27d1aeb8d717d`, as the
  [PyPI release metadata](https://pypi.org/pypi/heinzel/0.9.99rc93/json) says; uv installed it from there.
- Two runs each of `record.py`, `record.py web` and `record.py daemon` with CPython 3.15, isolated uv environments and
  fresh private homes produced identical text.
- `0.9.99rc93` records 810 resident modules, 497 defining modules and 1361 lazy imports. Compressed with `gzip -n -9`,
  its SHA-256 is `4bc2e0d9feb58ceca90b2cf2f29ffac3912cf3b66aa51cae1a3da1d503a1a014`.
- `0.9.99rc93-web` records 1008 resident modules, 636 defining modules and 1423 lazy imports; its SHA-256 is
  `cd7338bccf8a1f5369995980cc3aa1804a576676bc290d8b067c1f9455ef724e`.
- `0.9.99rc93-daemon` records 858 resident modules, 532 defining modules and 1398 lazy imports; its SHA-256 is
  `598f3dddc57d57282633320ec4a5e320ada1a0c5f1b58cb3a5a6ddb6add8cfdf`.
- With it 29 names were found that new files took from modules this release holds without them. They are in files of
  their own now.

## What an older hz can be asked for

The `takes` lines say what the methods of `heinzel.Module` accepted in that release (26 in each record). They were
added on 24 December 2026, read by `record.py` from the same published wheels; the other lines stayed as they were.
An hz that updates itself loads a new built-in module while its own `Module` is still in memory, so the module may
pass a newer argument only where it is known.

The `fields` lines name the fields of the pydantic models a resident module defines; `record.py` writes them, and the
records of 0.9.66 and 0.9.99rc33 are without. A file which such an hz loads later reads a newer field of an older
object with a default: `tests/unit/modules/older_message_test.py`.

The `call` lines say how a resident module calls what it takes from a module that is not in memory yet: how many
arguments it gives, and which by name. They were added on 25 December 2026, read by `record.py` from the same published
wheels; the other lines stayed as they were. `tests/unit/older_process_test.py` holds today's signatures against them,
so a new parameter without a default is found. It does not see calls of methods, calls with `*` or `**`, nor the other
way round: a new file that gives an older function an argument it does not take. Look for those by hand.

## What an older hz holds before it installs

The `planned` lines name everything in the five files that `hz system update` loads for its plan, after the boot and
before it installs: an older hz goes on with its own copy of them, and a new file may ask them only for these names.
Where a file is in memory after the boot already, its `resident` line says the same.

They were added on 25 December 2026, read by `record.py` from the same published wheels with CPython 3.15.1. For each
release they name exactly what the file binds in the source of its tag. All other lines stayed as they were, although
two records would differ in more if they were made again:

- 0.9.66 and 0.9.99rc33 would get `fields` lines, as said above.
- 0.9.99rc62 would name 19 more modules: `heinzel.kernel.session._presence_marks` and those of the command line, which
  `record.py` loads first.
