// The way in to "Suggest a change": whether it can be offered, its key, and the place where the picker loads, as soon as
// the page has nothing else to do. This is all of it that comes with the page.
import { useCallback, useEffect, useLayoutEffect, useRef } from "react";
import { usePointAnswer } from "@/api/queries";
import { useSearchParams } from "@/lib/address";
import { Loaded, part, warm } from "./Loaded";
import { Starting } from "./Starting";
import { type Goes, offerPointing, startPointing, usePoint } from "./store";

export { pointOffered, startPointing, usePointOffered } from "./store";

const Point = part(() => import("./Point"));
/** Spread on what starts it: whoever comes before the page had a quiet moment loads the picker on the way there. */
export const POINT_WARM = { onPointerEnter: () => warm(Point), onFocus: () => warm(Point) };
const Suggestions = part(() => import("./Suggestions"));
/** The longest wait for a quiet moment, in milliseconds. */
const QUIET = 5000;
/** Where the list of what was suggested opens, over any screen. */
export const SUGGESTIONS = "?panel=suggestions";
export const POINT_KEY = "⇧⌘U";
export const POINT_KEYSHORTCUTS = "Meta+Shift+U Control+Shift+U";

/** Whether it can start: a tracker takes it, or a page of Settings has one to choose or to add. Switched off, neither. */
const startsWith = (answer: Goes | undefined): boolean => answer?.ready === true || !!answer?.settings;
/** Whether the entry is shown: always, unless the person switched it off. */
export const usePointReady = (): boolean => startsWith(usePointAnswer().data);

/** Mounted once by the shell. */
export function PointHost() {
  const { data, isPending: asking } = usePointAnswer();
  const ready = startsWith(data);
  const taken = data?.ready === true;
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
    offerPointing(ready, taken);
    return () => offerPointing(false);
  }, [ready, taken]);
  // Loaded before anybody presses, but never in the way of the page itself.
  useEffect(() => {
    if (!ready) return;
    const load = () => warm(Point);
    if (!("requestIdleCallback" in window)) {
      const timer = setTimeout(load, QUIET); // Safari
      return () => clearTimeout(timer);
    }
    const quiet = window.requestIdleCallback(load, { timeout: QUIET });
    return () => window.cancelIdleCallback(quiet);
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
    <>
      {used.current && (
        <Loaded of={Point} props={{}}>
          {stage !== "off" && <Starting />}
        </Loaded>
      )}
      {params.get("panel") === "suggestions" && (
        <Loaded
          of={Suggestions}
          props={{
            onClose: closeList,
            onStart: () => {
              closeList();
              // After the list is gone: the picker lies over what is then on screen.
              window.setTimeout(startPointing);
            },
          }}
        />
      )}
    </>
  );
}
