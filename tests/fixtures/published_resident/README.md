# Published resident manifests

`record.py` boots a published wheel and records resident names, class definitions and lazy imports. The
cross-version tests use these manifests to check what a process can still import after updating in place.

Updates start from 0.9.66 or later ([ADR 0180](../../../docs/adr/0180-updates-start-from-0-9-66-or-later.md)), so the update
checks read the manifest of that release, and of 0.9.99rc33, the last one with the earlier names of the channel Dev.

## Core 0.9.66

- PyPI wheel `heinzel-0.9.66-py3-none-any.whl` has SHA-256
  `ab43c62a8d29d66c081c9b2f2d8960c26d756e4057bcb62d3560955055b73df3`. The downloaded bytes matched the digest in
  the [PyPI release metadata](https://pypi.org/pypi/heinzel/0.9.66/json).
- Two runs of `record.py` against that local wheel with CPython 3.15, isolated uv environments and fresh private
  homes produced identical text. Each ran outside the checkout with its own home, configuration, data, cache and
  state directories.
- The manifest records 454 resident modules, 219 defining modules and 518 lazy imports. Compressed with
  `gzip -n -9`, its SHA-256 is `6af992c69bf138f62eadf869bc68b2c4b77183534a4a97393f21ecdf40cf53af`.

## Core 0.9.99rc33

- PyPI wheel `heinzel-0.9.99rc33-py3-none-any.whl` has SHA-256
  `a0de55e0a977fa60b9cf9b647a422c3183ddd579666abec4379fb88051658743`, as the
  [PyPI release metadata](https://pypi.org/pypi/heinzel/0.9.99rc33/json) says; uv installed it from there.
- Two runs of `record.py` with CPython 3.15, isolated uv environments and fresh private homes produced identical text.
- The manifest records 524 resident modules, 272 defining modules and 591 lazy imports. Compressed with
  `gzip -n -9`, its SHA-256 is `3849c3f9e91c70e096abef1b023d9040b838a90cb5a9d1a9768536d825917fce`.

`0.9.99rc33-web` is the same release as the web server, recorded with `record.py web` after a window opened: what an
update by another process replaces beneath it until it restarts. It records 652 resident modules, 358 defining
modules and 585 lazy imports; its SHA-256 is `f4a3ccead051d69ce245303aed50fca536ab9a5f48d587b6e119bd7e1521e2e0`.

## What an older hz can be asked for

The `takes` lines say what the methods of `heinzel.Module` accepted in that release (26 in each record). They were
added on 24 December 2026, read by `record.py` from the same published wheels; the other lines stayed as they were.
An hz that updates itself loads a new built-in module while its own `Module` is still in memory, so the module may
pass a newer argument only where it is known.
