/** No read of the workspace may stay pending for good: a server that stopped answering never settles a request. */
export const READ_DEADLINE_MS = 60_000;

/** The signal of one read: aborted by its query as before, and by the deadline with a `TimeoutError`. */
export function readDeadline(signal?: AbortSignal): AbortSignal {
  const late = AbortSignal.timeout(READ_DEADLINE_MS);
  return signal ? AbortSignal.any([signal, late]) : late;
}

/** A `DOMException`, which not every engine counts as an `Error`. */
export const timedOut = (error: unknown) =>
  typeof error === "object" && error !== null && "name" in error && error.name === "TimeoutError";
