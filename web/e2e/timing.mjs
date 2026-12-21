// The browser drivers' wall-clock limits, scaled like the Python tests' `scaled()` (src/heinzel/testing/_timing.py):
// the same variable (CI sets it to 3 on slow hosted macOS runners), unset, invalid or below 1 meaning 1.

/** The factor for every wait: `HZ_TEST_TIMEOUT_SCALE`, or 1 when unset, invalid or below 1. */
export function timeoutScale(env = process.env) {
  const scale = Number(env.HZ_TEST_TIMEOUT_SCALE ?? "1");
  return Number.isFinite(scale) && scale >= 1 ? scale : 1;
}

/** `ms` multiplied by the scale; use it for every fixed wait that covers a daemon or agent turn. */
export function scaled(ms, env = process.env) {
  return ms * timeoutScale(env);
}
