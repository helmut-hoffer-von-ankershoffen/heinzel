// Copy, and say for a moment that it worked, or that it did not.
import { useEffect, useRef, useState } from "react";

export type Copied = "no" | "yes" | "failed";

export function useCopy(): [Copied, (text: string) => void] {
  const [copied, setCopied] = useState<Copied>("no");
  const timer = useRef(0);
  useEffect(() => () => window.clearTimeout(timer.current), []);
  const copy = (text: string) => {
    void (async () => {
      let done: Copied = "yes";
      try {
        await navigator.clipboard.writeText(text);
      } catch {
        done = "failed";
      }
      setCopied(done);
      window.clearTimeout(timer.current);
      timer.current = window.setTimeout(() => setCopied("no"), done === "yes" ? 1500 : 4000);
    })();
  };
  return [copied, copy];
}
