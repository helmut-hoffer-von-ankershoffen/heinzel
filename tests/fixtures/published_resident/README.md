# Published resident manifests

`record.py` boots a published wheel and records resident names, class definitions and lazy imports. The
cross-version tests use these manifests to check what a process can still import after updating in place.

A release updates only from the release right before it (owner decision 2026-11-28: .59 needs update compatibility
only with .58), so the update checks read only the manifest of that release. `0.9.14.txt.gz` and `0.9.15.txt.gz`
stay for the legacy recovery fixture, whose end-to-end tests run it in those interpreters; they are not update
sources.

## Core 0.9.58

- PyPI wheel `heinzel-0.9.58-py3-none-any.whl` has SHA-256
  `1af3b70d3ccff9f6c6702e0a35e140a95d6a2e30a90fa17514ffa64487b1d29a`. The downloaded bytes matched the digest in
  the [PyPI release metadata](https://pypi.org/pypi/heinzel/0.9.58/json).
- Two runs of `record.py` against that local wheel with CPython 3.15.1, isolated uv environments and fresh private
  homes produced identical text. Each ran outside the checkout with its own Heinzel configuration, data, cache,
  state and log directories.
- The manifest records 427 resident modules, 305 defining modules and 174 lazy imports. Compressed with
  `gzip -n -9`, its SHA-256 is `bbf78cfcee4a7f7eef5c9ca5eebf65d6d8a2f45c45aae984060ceb871709b40f`.
