// The name in the account line, and beside it the role: the whole word where the line has room for it, else the short
// form people of the trade use ("EM"), which nobody else can read. So the short form says the word in its tooltip and
// to a screen reader.
import { ChevronDown } from "lucide-react";
import { useLayoutEffect, useRef, useState } from "react";
import { measurer } from "@/components/FittedName";
import { ROLES } from "@/onboarding/progress";

/** What a role is called, and its short form; a role a layer added shows as it is and has none. */
export function roleName(role: string): { word: string; short?: string } {
  const [short, word] = ROLES.find(([id]) => id === role)?.[1].split(" - ") ?? [];
  return word ? { word, short } : { word: role.replaceAll("-", " ") };
}

export function AccountName({ name, job }: Readonly<{ name: string; job?: string }>) {
  const line = useRef<HTMLSpanElement>(null);
  const called = useRef<HTMLSpanElement>(null);
  const beside = useRef<HTMLSpanElement>(null);
  const arrow = useRef<SVGSVGElement>(null);
  const [whole, setWhole] = useState(false);
  const { word, short } = job ? roleName(job) : {};
  // biome-ignore lint/correctness/useExhaustiveDependencies: another name takes another width
  useLayoutEffect(() => {
    const [row, first, second, last] = [line.current, called.current, beside.current, arrow.current];
    if (!row || !first || !second || !last || !word) return;
    const refit = () => {
      const width = row.clientWidth ? measurer(second) : null;
      if (!width) return; // no layout yet, or a test page without one
      const taken = last.getBoundingClientRect().right - row.getBoundingClientRect().left;
      const others = taken - first.offsetWidth - second.offsetWidth; // the gaps and the arrow
      setWhole(first.scrollWidth + width(`· ${word}`) + others <= row.clientWidth);
    };
    refit();
    if (typeof ResizeObserver === "undefined") return;
    const observer = new ResizeObserver(refit);
    observer.observe(row);
    return () => observer.disconnect();
  }, [name, word]);
  const shown = whole || !short ? word : short;
  return (
    <span ref={line} className="flex min-w-0 flex-1 items-center gap-1">
      <span ref={called} className="truncate text-ui">
        {name}
      </span>
      {word && (
        <span ref={beside} title={word} className="shrink-0 text-ui-sm text-muted-foreground">
          <span aria-hidden>· {shown}</span>
          <span className="sr-only">{word}</span>
        </span>
      )}
      <ChevronDown ref={arrow} aria-hidden className="size-3.5 shrink-0 text-icon" />
    </span>
  );
}
