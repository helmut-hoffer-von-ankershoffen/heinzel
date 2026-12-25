// The lines of a status item in its pane. In front of a line stands only what says something: its icon or the plugin's own
// picture in the line's tone, or a coloured dot where a tone has no icon. A neutral line has nothing there, and all words
// begin in the same column. A line with something to press is one button over its whole width.
import { ChevronRight } from "lucide-react";
import { type ReactNode, useContext } from "react";
import type { SchemaStatusItem } from "@/api/client";
import { PaneLeave } from "@/components/PaneActions";
import type { AppIcon } from "@/components/PluginIcon";
import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";

type Tone = SchemaStatusItem["tone"];
export type StatusLine = {
  text: string;
  tone: Tone;
  icon?: AppIcon;
  secondary?: string | null;
  badge?: string | null;
  tooltip?: string | null;
  /** A live value as words, after the text. */
  live?: string | null;
  press?: () => void;
  /** The press goes somewhere in the app, so the pane closes and does not cover it. */
  leaves?: boolean;
};

const TEXT: Record<Tone, string> = {
  neutral: "text-muted-foreground",
  ok: "text-ok",
  warn: "text-warn",
  bad: "text-bad",
};
const DOT: Record<Exclude<Tone, "neutral">, string> = { ok: "bg-ok", warn: "bg-warn", bad: "bg-bad" };
const ROW = "flex w-full items-center gap-2 rounded-lg px-2.5 py-1.5";

const says = ({ icon, tone }: StatusLine) => icon !== undefined || tone !== "neutral";

/** The place in front of the words: an icon, a dot for a tone without one, or nothing. */
function Sign({ line: { icon: Icon, tone } }: { line: StatusLine }) {
  // A picture in its own colours can't take the tone, so there the dot stands on it.
  const dot = tone !== "neutral" && (!Icon || Icon.ownColours) ? DOT[tone] : null;
  return (
    <span aria-hidden data-line-sign="" className="relative flex size-4 shrink-0 items-center justify-center">
      {Icon && <Icon className={cn("size-4", TEXT[tone])} />}
      {dot && (
        <span
          data-line-dot=""
          className={cn("rounded-full", dot, Icon ? "absolute top-0 right-0 size-1.5" : "size-2")}
        />
      )}
    </span>
  );
}

export function StatusLines({ lines }: { lines: readonly StatusLine[] }) {
  const leave = useContext(PaneLeave);
  const column = lines.some(says);
  const row = (line: StatusLine): ReactNode => (
    <>
      {column && <Sign line={line} />}
      <span className="min-w-0 flex-1 text-left [overflow-wrap:anywhere]" title={line.tooltip ?? undefined}>
        {line.text}
        {line.badge && (
          <span className="ml-2 rounded-md border border-primary/40 px-2 py-0.5 text-xs text-foreground">
            {line.badge}
          </span>
        )}
        {line.secondary && <span className="block text-xs text-muted-foreground">{line.secondary}</span>}
      </span>
      {line.live && <span className="font-mono tabular-nums">{line.live}</span>}
    </>
  );
  return (
    <ul>
      {lines.map((line, index) => {
        const { press } = line;
        return (
          // biome-ignore lint/suspicious/noArrayIndexKey: a line has no id, two may say the same, and all are redrawn
          <li key={index} className={press ? undefined : ROW}>
            {press ? (
              <Button
                type="button"
                variant="ghost"
                data-nav-row=""
                className={cn(
                  ROW,
                  "h-auto min-h-8 justify-start font-normal whitespace-normal pointer-coarse:min-h-11",
                )}
                onClick={() => {
                  press();
                  if (line.leaves) leave?.();
                }}
              >
                {row(line)}
                <ChevronRight aria-hidden className="text-muted-foreground" />
              </Button>
            ) : (
              row(line)
            )}
          </li>
        );
      })}
    </ul>
  );
}
