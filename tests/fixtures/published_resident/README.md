# Published resident manifests

`record.py` boots a published wheel and records resident names, class definitions and lazy imports. The
cross-version tests use these manifests to check what a process can still import after updating in place.

Updates start from 0.9.66 or later ([ADR 0180](../../../docs/adr/0180-updates-start-from-0-9-66-or-later.md)), so the update
checks read the manifest of that release, of 0.9.98, which everybody on Stable has, of 0.9.99rc33, the last one with the
earlier names of the channel Dev, and of 0.9.99rc62, a recent one whose app shows the cards of a chat.

## Core 0.9.66

- PyPI wheel `heinzel-0.9.66-py3-none-any.whl` has SHA-256
  `ab43c62a8d29d66c081c9b2f2d8960c26d756e4057bcb62d3560955055b73df3`. The downloaded bytes matched the digest in
  the [PyPI release metadata](https://pypi.org/pypi/heinzel/0.9.66/json).
- Two runs of `record.py` against that local wheel with CPython 3.15, isolated uv environments and fresh private
  homes produced identical text. Each ran outside the checkout with its own home, configuration, data, cache and
  state directories.
- The manifest records 454 resident modules, 219 defining modules and 518 lazy imports. Compressed with
  `gzip -n -9`, its SHA-256 is `6af992c69bf138f62eadf869bc68b2c4b77183534a4a97393f21ecdf40cf53af`.

## Core 0.9.98

- PyPI wheel `heinzel-0.9.98-py3-none-any.whl` has SHA-256
  `591fc22485fe474d243b9fca44f09122e3588eb88bd56fa70a414347819a8189`, as the
  [PyPI release metadata](https://pypi.org/pypi/heinzel/0.9.98/json) says; uv installed it from there.
- Two runs each of `record.py`, `record.py web` and `record.py daemon` with CPython 3.15, isolated uv environments and
  fresh private homes produced identical text.
- `0.9.98` records 489 resident modules, 247 defining modules and 535 lazy imports. Compressed with `gzip -n -9`, its
  SHA-256 is `8da0128a9d98bdfe43d7a3ea9890fed953bbcd2497bf1125c6e84e13264fc537`.
- `0.9.98-web`, the web server after a window opened, records 601 resident modules, 325 defining modules and 521 lazy
  imports; its SHA-256 is `f689a07f0dc7cdd6d8307c50beb7d57315ffe539807384b6d5b9b69786490def`.
- `0.9.98-daemon`, the background service after its first job ended, records 525 resident modules, 273 defining modules
  and 521 lazy imports; its SHA-256 is `ecebcf062168def8b065269ac183f3ba3721854eb85c916756fa249796e75975`. Its children
  start from the new files, so only the service itself goes on with the old ones.
- `record.py` loads the command line first, as `hz` does. Since this release the kernel alone no longer loads it, and
  what a command never lacks would be reported.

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

## Core 0.9.99rc62

- PyPI wheel `heinzel-0.9.99rc62-py3-none-any.whl` has SHA-256
  `f12d5b9e3eeb89bc469d0cc9efbe64c3d0d2463fbff8f4b4dd908ba163cc74ed`, as the
  [PyPI release metadata](https://pypi.org/pypi/heinzel/0.9.99rc62/json) says; uv installed it from there.
- Two runs of `record.py` and two of `record.py web` with CPython 3.15, isolated uv environments and fresh private homes
  each produced identical text.
- `0.9.99rc62` records 547 resident modules, 296 defining modules and 664 lazy imports. Compressed with `gzip -n -9`,
  its SHA-256 is `87a76740a1fdecf8032ee5a49019f931706761270da99389f23c294ad4d3d303`.
- `0.9.99rc62-web` records 717 resident modules, 408 defining modules and 668 lazy imports; its SHA-256 is
  `af88e691a9d4db8e91c8ec45e25768230b40ddf4a40e880b3818ebc35e1d33d8`.

## What an older hz can be asked for

The `takes` lines say what the methods of `heinzel.Module` accepted in that release (26 in each record). They were
added on 24 December 2026, read by `record.py` from the same published wheels; the other lines stayed as they were.
An hz that updates itself loads a new built-in module while its own `Module` is still in memory, so the module may
pass a newer argument only where it is known.

The `fields` lines name the fields of the pydantic models a resident module defines; `record.py` writes them, and the
records of 0.9.66 and 0.9.99rc33 are without. A file which such an hz loads later reads a newer field of an older
object with a default: `tests/unit/modules/older_message_test.py`.
