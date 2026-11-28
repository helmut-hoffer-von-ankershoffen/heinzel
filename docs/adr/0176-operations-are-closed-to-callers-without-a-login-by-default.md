---
status: proposed
date: 2026-11-28
implementation: built
decision-makers: owner (direction), orchestrator
amends: 0019
amends-0019: REST without a credential runs only declared reads
related: 0028, 0039, 0068, 0084
---

# 0176: Operations are closed to callers without a login unless they declare `exposure`

## Context and Problem Statement

ADR 0019 makes every operation a REST endpoint. A REST server started without a credential (`hz system serve api`)
answers whatever reaches its port: loopback by default, but also another interface or a proxy such as Tailscale
Serve. Its first guard refused writes there and ran every read, and whether an operation reads comes from
`read_only`, which is `True` unless an operation says otherwise. A write that forgot `read_only=False`, or any read
that shows settings, credentials, paths, logs or people (`system config show`, `system credential list`,
`system daemon logs`, `system doctor`, `team show`), therefore ran for any caller. The architecture critique
recorded as bead bfd7 found that 198 of 253 operations pass free-string `heads=`, so the head list can't be the gate
either.

## Decision Drivers

- A forgotten declaration must fail closed, not open.
- The gate is a type the kernel checks when the operation is declared, not a convention.
- Callers with a credential (the private API, the paired web head) and the other heads keep what they have.

## Considered Options

- **A typed `exposure` per operation, `Exposure.CLOSED` by default** (chosen)
- **Keep reading `read_only`**: the default is `True`, so every operation that doesn't declare itself a write opens;
  that is the gap.
- **An allowlist of operation names in the REST head**: plugins could never open a read, and the declaration would
  live apart from the operation it decides about.
- **Refuse every operation without a credential**: closes the gap but takes away release and change log reads that
  reveal nothing.

## Decision Outcome

Chosen option: **a typed `exposure` per operation, closed by default**, because a missing declaration then fails
closed and the kernel checks it where the operation is declared.

- `@module.operation(exposure=...)` takes an `Exposure` (`heinzel.Exposure`): `CLOSED` (the default) or `READ_ONLY`.
- Declaring an operation fails with `ValueError` if `READ_ONLY` is set on a write (`read_only=False`) or a `private`
  operation, and with `TypeError` for any value that isn't an `Exposure`.
- A REST server without a credential runs an operation only when `without_login` gives `READ_ONLY`: declared,
  `read_only is True` and not private. Every other operation keeps its path, stays out of the schema and answers
  `403` without running; an operation from an older release, which has no `exposure`, counts as closed.
- Only reads that reveal no settings, credentials, paths, logs or personal data may open. Built-in: `system release`,
  `system changelog`, `system changelog released`.
- Heads with a credential (private API, web) and CLI and MCP are unchanged; `exposure` decides only the unauthenticated
  REST head.

### Consequences

- Good: a new operation, built-in or plugin, is never reachable without a login by accident.
- Good: the health probe and settings reads move to the private API, which knows who asks.
- Bad: `GET /system/doctor` no longer works as a health probe on a server without a credential; run the server with
  `--private` and send its bearer.
- Bad: a plugin whose reads were public must now declare `exposure=Exposure.READ_ONLY`, which needs `heinzel` with
  this parameter.

### Confirmation

The audited list of built-in operations that open without a login is compared with what the REST head actually runs
and refuses in `tests/integration/rest_security_test.py`; the list may only shrink. Unit tests pin the closed default,
the declaration checks and that anything short of a declared non-private read stays closed.

## More Information

Bead bfd7 (security check from architecture critique A). Builds on the refusal of unauthenticated writes and wide
binds in the REST head (ADR 0019 More Information) and on ADR 0068 for private operations.
