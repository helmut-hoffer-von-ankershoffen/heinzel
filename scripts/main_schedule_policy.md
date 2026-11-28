# Scheduled main workload contract

`uv run --no-sync python scripts/main_schedule_policy.py` generates
`main_schedule_policy.json` from this checkout's CI workflow. `make lint` and
`make check-fast` reject drift. This separate schema does not change
`release_policy.json`, candidate evidence, release prerequisites or acceptance.

Schema 1 describes one successful, first-attempt `schedule` run on canonical
`main`. It is not a queue authorization, receipt or exception to a failed run.
A reader must obtain it from the immutable Core commit being verified, check
its workflow digest against that commit, and authenticate the provider run,
attempt-specific complete job pages and source identity separately. A commit
without this file has no scheduled-recovery contract. A generated contract on a
later commit must not be attributed to a historical run.

- `required_jobs` maps exact display names to unique required successful steps.
  Every applicable shell step and named action is included. Unnamed setup and
  checkout actions remain bound by the workflow and exact source commit.
- `skipped_jobs` lists required inactive job rows. Absence does not mean skipped.
- `job_ids` maps those display names back to workflow job IDs for source audits.
- `families.source_plugins` describes either the one skipped matrix placeholder,
  or selected source-plugin rows. Every active row must pass its required steps;
  an idle placeholder must not coexist with active rows. The real plan and its
  required execution are in `required_jobs`. Selection field names document the
  source; the jobs API does not expose their values. A reader must verify the
  exact source, successful plan/aggregate and complete family row shape.
- `families.quarantine` retains the existing nonblocking quarantine policy:
  exactly one plan and either the skipped placeholder or both OS rows. Its
  allowed terminal conclusions remain unchanged. Quarantine steps introduce no
  additional gate; its registry is independently required to succeed.

The generator evaluates only the pure expression subset used by the successful
canonical schedule. Unsupported syntax, functions, references, ambiguous matrix
includes and duplicate job/step names fail generation. It neither downloads
code nor calls GitHub. Its fixed success context includes a produced coverage
total, both OS lanes, and the public consumer matrix. Tests execute the actual
scheduled selectors and CI OK guards to check that context against the source.

The committed fixtures in `tests/fixtures/main_schedule/` retain the public
attempt-1 metadata from schedule `45649037679` and failed split dispatch
`45635140984`, read through GitHub's run and attempt-jobs APIs. They omit URLs,
timestamps, runner names and unrelated fields. They are historical replay data,
not proof that those old commits carried this new contract. Tests account for
all 67 schedule rows and reject truncated, duplicate, foreign, unassigned or
skipped required workloads while preserving the original failed split record.

Any future queue consumer needs independent review and deployment. It must
retain earlier failure pins, require exact descendant/source evidence and
reject ambiguous or newer failing evidence. It cannot substitute this schedule
contract for the stricter candidate, split release or acceptance proofs.
