# Install internals for maintainers

What the installer and the offline remover guarantee, and how to recover when they stop halfway. People who install
or remove Heinzelmännchen need only the [installation guide](guides/install.md).

## Notification history needs recovery

If `hz system doctor` reports **notification store: down**, hz cannot safely read the durable record of notices
already queued. Some integrity failures block notification writes to avoid repeating a notice whose result is uncertain.
Reinstalling the native notifier does not repair this history. Doctor leaves the existing state unchanged.

For a read-only, bounded check, doctor verifies at most 4 MiB of notification state and rejects linked, nonregular,
public or inaccessible store paths. Larger histories report verification unavailable; this does not prove corruption
and does not impose a new limit on durable writes. Preserve the full history for review rather than trimming keys.

Preserve the existing notification store and its `durable-notices` marker. Recovery requires a coherent, trusted
backup of the same profile: the notification state must include both its notices and complete durable replay-key set,
with the corresponding marker. A plain list of notices alone is insufficient; display history is bounded and cannot
reconstruct missing replay keys. Do not delete the marker, reset the store or convert a plain list to an empty-key
record to silence the warning.

Before any restoration, stop writers using that profile through their supported controls and ensure they use the
current hz version. Have the backup and restoration procedure reviewed before changing the preserved state, then run
`hz system doctor` again before resuming notification delivery. If no coherent backup is available, keep the store
unchanged and ask for recovery help.

A notice that no longer applies, such as *hz X is available* once X is installed, is a different matter:
`hz system notify resolve` counts such notices, and with `--apply` marks them resolved.

## Offline removal and recovery

Core installs an exact pinned uv dependency. Removal authenticates its native bytes and stages a private copy before
stopping any service; it never executes uv from PATH. A missing artifact, changed SDK, foreign service or
unsupported installation refuses before unsafe removal. Unmarked SDK and desktop runtime installations use their
own local installer. No purge or network bootstrap runs as part of this command.

If removal is interrupted, follow the concrete offline recovery command printed by the failure. Its private script
uses the already installed external Python and retained verified remover, so it remains usable after the command's
SDK is gone. Keep its journal and integration files until recovery reports completion.


Older owned web launchers remain inspectable after an upgrade. Run `hz ui status` to find the current port, then use
`hz ui install --port 8738` with that value in place of 8738, or restart the ready owned service, to update its launcher
before loading current code. An interrupted update prints the exact install or uninstall command to retry; retain its
journal and recovery fences until that
operation completes. Offline uninstall retains compatible fences for older shells through verified SDK removal and
integration cleanup, and its copied recovery remains usable after the SDK is gone.

## Python and uv

- The fresh standard-app installation needs a uv-managed Python. It overrides uv's Python preference and ignores
  `UV_PYTHON` for that step. Remove system-only `UV_NO_MANAGED_PYTHON` or `UV_PYTHON_PREFERENCE` settings before
  installing. If Python downloads are disabled, first install a compatible uv-managed Python. Refreshes keep the
  app's verified interpreter.
- Updates and plugin changes verify the current uv receipt and its linked entrypoints first. If entrypoints are
  copied, missing or cannot be verified, use uv directly and select the tool and executable directories yourself.
  A command of hz there (`hz`, `heinzel`, `hz-install`) that is a symlink to nothing stops these changes. The
  message prints the command that mends it. Links of other tools are not looked at.
