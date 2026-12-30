// The parameters of the app's address, and how to change one of them. The router draws each new address when there is
// time, and on a busy device, or while a part of the app is still being loaded, much later: until then its own
// `useSearchParams` hands the older parameters to a change, which then takes back what was changed since. Somebody opened
// the tab "Done", the new Heinzel was confirmed a moment later, and "Customize" stood there again. A change made with
// these starts from the newest address, drawn or not.
import { useCallback, useContext } from "react";
import {
  UNSAFE_DataRouterContext as RouterContext,
  type SetURLSearchParams,
  useSearchParams as useDrawnParams,
} from "react-router";

/** Reads the parameters as they are now, also those of an address that is not drawn yet. Ask at the press, not before. */
export function useNewestParams(): () => URLSearchParams {
  const router = useContext(RouterContext)?.router;
  const [drawn] = useDrawnParams();
  // Outside the app's router, as in the test of one part, what is drawn is all there is.
  return useCallback(() => new URLSearchParams(router ? router.state.location.search : drawn), [router, drawn]);
}

/** The parameters that are drawn, and a way to change them that keeps every other change. */
export function useSearchParams(): [URLSearchParams, SetURLSearchParams] {
  const [drawn, setDrawn] = useDrawnParams();
  const newest = useNewestParams();
  const change = useCallback<SetURLSearchParams>(
    (next, options) => setDrawn(typeof next === "function" ? next(newest()) : next, options),
    [setDrawn, newest],
  );
  return [drawn, change];
}
