// The expression itself, one part a line and a step in for each bracket, so that a long one stays readable on a phone.
import type { ReactNode } from "react";
import { seen } from "@/heinzel/jobs/words";
import type { Line } from "./words";

export function Expression<L extends Line>({
  lines,
  label,
  beside,
}: {
  lines: readonly L[];
  label: string;
  beside?: (line: L) => ReactNode;
}) {
  return (
    <ol aria-label={label} className="flex min-w-0 flex-col gap-2">
      {lines.map((line, index) => (
        <li
          // biome-ignore lint/suspicious/noArrayIndexKey: the lines of one expression, in their order
          key={index}
          style={{ marginInlineStart: `${line.depth * 0.875}rem` }}
          className="flex min-w-0 flex-col gap-0.5"
        >
          <code className="font-mono text-sm [overflow-wrap:anywhere]">{seen(line.text)}</code>
          {beside?.(line)}
        </li>
      ))}
    </ol>
  );
}
