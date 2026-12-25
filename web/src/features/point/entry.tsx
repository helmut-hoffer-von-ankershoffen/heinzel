// The way in to "Suggest a change": whether it can be offered, its key, and the place where the picker loads on first
// use. This is all of it that comes with the page.
import { lazy, Suspense, useCallback, useEffect, useLayoutEffect, useRef } from "react";
import { useSearchParams } from "react-router";
import { usePointAnswer } from "@/api/queries";
import { offerPointing, startPointing, usePoint } from "./store";

export { pointOffered, startPointing, usePointOffered } from "./store";

const load = () => import("./Point");
const Point = lazy(load);
/** Spread on what starts it: the picker is loaded while the pointer or the focus arrives, so a press shows it at once. */
export const POINT_WARM = { onPointerEnter: () => void load(), onFocus: () => void load() };
const Suggestions = lazy(() => import("./Suggestions"));
/** Where the list of what was suggested opens, over any screen. */
export const SUGGESTIONS = "?panel=suggestions";
export const POINT_KEY = "⇧⌘U";
export const POINT_KEYSHORTCUTS = "Meta+Shift+U Control+Shift+U";

/** Whether the entry is shown: the preview is on and a tracker takes new issues. */
export const usePointReady = (): boolean => usePointAnswer().data?.ready === true;

/** Mounted once by the shell. */
export function PointHost() {
  const { data, isPending: asking } = usePointAnswer();
  const ready = data?.ready === true;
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
  // The shortcut pressed before hz knows whether it can be offered counts once it can, unless the person went on.
  const early = useRef(false);
  useEffect(() => {
    const wanted = early.current;
    early.current = false;
    if (!ready && !asking) return;
    if (ready && wanted) startPointing();
    const pressed = (event: KeyboardEvent) => {
      if (["Control", "Meta", "Shift"].includes(event.key)) return;
      early.current = false;
      if (!(event.metaKey || event.ctrlKey) || !event.shiftKey || event.altKey || event.key.toLowerCase() !== "u")
        return;
      event.preventDefault();
      if (ready) startPointing();
      else early.current = true;
    };
    const wentOn = () => {
      early.current = false;
    };
    window.addEventListener("keydown", pressed);
    window.addEventListener("pointerdown", wentOn, { capture: true, passive: true });
    return () => {
      window.removeEventListener("keydown", pressed);
      window.removeEventListener("pointerdown", wentOn, { capture: true });
    };
  }, [ready, asking]);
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
