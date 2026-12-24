// The way in to "Suggest a change": whether it can be offered, its key, and the place where the picker loads on first
// use. This is all of it that comes with the page.
import { useQuery } from "@tanstack/react-query";
import { lazy, Suspense, useCallback, useEffect, useLayoutEffect, useRef } from "react";
import { useSearchParams } from "react-router";
import { api, unwrap } from "@/api/client";
import { keys } from "@/api/keys";
import { offerPointing, startPointing, usePoint } from "./store";

export { pointOffered, startPointing, usePointOffered } from "./store";

const Point = lazy(() => import("./Point"));
const Suggestions = lazy(() => import("./Suggestions"));
/** Where the list of what was suggested opens, over any screen. */
export const SUGGESTIONS = "?panel=suggestions";
export const POINT_KEY = "⇧⌘U";
export const POINT_KEYSHORTCUTS = "Meta+Shift+U Control+Shift+U";

/** Whether the entry is shown: the preview is on and a tracker takes new issues. */
export function usePointReady(): boolean {
  const ready = useQuery({
    queryKey: keys.suggest.ready,
    queryFn: () => unwrap(api.GET("/suggest/ready")),
    staleTime: 60_000,
    retry: false,
  });
  return ready.data?.ready === true;
}

/** Mounted once by the shell. */
export function PointHost() {
  const ready = usePointReady();
  const { stage, sent } = usePoint();
  const [params, setParams] = useSearchParams();
  const closeList = useCallback(
    () =>
      setParams((current) => {
        const next = new URLSearchParams(current);
        next.delete("panel");
        return next;
      }),
    [setParams],
  );
  useLayoutEffect(() => {
    offerPointing(ready);
    return () => offerPointing(false);
  }, [ready]);
  useEffect(() => {
    if (!ready) return;
    const start = (event: KeyboardEvent) => {
      if (!(event.metaKey || event.ctrlKey) || !event.shiftKey || event.altKey || event.key.toLowerCase() !== "u")
        return;
      event.preventDefault();
      startPointing();
    };
    window.addEventListener("keydown", start);
    return () => window.removeEventListener("keydown", start);
  }, [ready]);
  // Once used it stays loaded: the notice at the end belongs to it too.
  const used = useRef(false);
  used.current ||= stage !== "off" || sent !== null;
  return (
    <Suspense>
      {used.current && <Point />}
      {params.get("panel") === "suggestions" && (
        <Suggestions
          onClose={closeList}
          onStart={() => {
            closeList();
            // After the list is gone: the picker lies over what is then on screen.
            window.setTimeout(startPointing);
          }}
        />
      )}
    </Suspense>
  );
}
