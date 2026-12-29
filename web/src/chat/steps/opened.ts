// Which groups and steps a person has opened in a talk, and where the keyboard is among them. When an answer is there,
// its steps move from the place where it was written into the message: what was open stays open, and the focus stays.
import { type RefCallback, useCallback, useState, useSyncExternalStore } from "react";
import { useInTalk } from "./talk";

const opened = new Set<string>();
const draws = new Set<() => void>();
const subscribe = (draw: () => void) => {
  draws.add(draw);
  return () => void draws.delete(draw);
};
function keep(key: string, open: boolean) {
  if (open) opened.add(key);
  else opened.delete(key);
  for (const draw of draws) draw();
}

/** Whether `key` is open. In a talk that outlives the place it is drawn at; elsewhere it goes with it. */
export function useOpened(key: string): [boolean, (open: boolean) => void] {
  const inTalk = useInTalk();
  const [here, setHere] = useState(false);
  const kept = useSyncExternalStore(subscribe, () => opened.has(key));
  return inTalk ? [kept, (open) => keep(key, open)] : [here, setHere];
}

/** Where each of them is drawn now, and which one had the focus when its place went. */
const drawn = new Map<string, HTMLElement>();
let left = "";

function takeOver(key: string) {
  const to = drawn.get(key);
  if (left !== key || !to) return;
  left = "";
  if (!document.activeElement || document.activeElement === document.body) to.focus({ preventScroll: true });
}

/** For the button of `key`: it has the focus again when it had it at the place where it stood before. */
export const useKeepsFocus = (key: string): RefCallback<HTMLElement> =>
  useCallback(
    (element) => {
      if (!element) return;
      drawn.set(key, element);
      takeOver(key);
      return () => {
        if (drawn.get(key) === element) drawn.delete(key);
        if (document.activeElement !== element) return;
        left = key;
        queueMicrotask(() => takeOver(key));
      };
    },
    [key],
  );
