import { useEffect, useReducer } from "react";

/** The longest a browser's timer can wait; what lies further off is looked at again then. */
const LONGEST = 2 ** 31 - 1;

/** Draws again when the first of these moments that is still to come has passed, and when the window comes back. */
export function useAgainAt(moments: readonly string[]): void {
  const [, again] = useReducer((count: number) => count + 1, 0);
  const now = Date.now();
  const ahead = moments.map((one) => Date.parse(one)).filter((at) => at > now);
  const next = ahead.length > 0 ? Math.min(...ahead) : null;
  useEffect(() => {
    if (next === null) return;
    const timer = setTimeout(again, Math.min(Math.max(0, next - Date.now()) + 50, LONGEST));
    // Timers rest while a computer sleeps, and a hidden window's come late.
    const back = () => {
      if (document.visibilityState === "visible" && Date.now() >= next) again();
    };
    document.addEventListener("visibilitychange", back);
    window.addEventListener("focus", back);
    return () => {
      clearTimeout(timer);
      document.removeEventListener("visibilitychange", back);
      window.removeEventListener("focus", back);
    };
  }, [next]);
}
