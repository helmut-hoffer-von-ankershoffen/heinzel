// What an AI has before it, by its parts: a line for each with its tokens and its share, the largest first. A line opens
// and names its things; each of them is a button that shows it word for word. The same lines stand in what a Heinzel has
// in mind now and in what it had in mind for one answer.
import { ChevronRight } from "lucide-react";
import { type ReactNode, useState } from "react";
import { NavRow } from "@/components/ui/nav-row";
import { t } from "@/i18n";
import { cn } from "@/lib/utils";
import { itemName, kilo, pages, type RoomItem, type RoomKind, type RoomPart, share } from "./room";

export const TONE = {
  talk: "bg-series-1",
  files: "bg-series-2",
  tools: "bg-series-3",
  connectors: "bg-series-3/55",
  rules: "bg-series-4",
  itself: "bg-series-4/55",
  memory: "bg-series-5",
  around: "bg-series-5/60",
  work: "bg-icon",
} as const satisfies Record<Exclude<RoomKind, "free" | "reserve">, string>;
/** A part that something fills. */
export type Filled = RoomPart & { kind: keyof typeof TONE };
export const isFilled = (part: RoomPart): part is Filled => part.tokens > 0 && part.kind in TONE;

export const LINE =
  "grid grid-cols-[0.625rem_minmax(0,1fr)_3.25rem_2.5rem_1rem] items-center gap-x-2 text-left text-sm";
export const PRESS = cn(LINE, "-mx-2 w-[calc(100%+1rem)]");
const NUMBER = "text-right text-xs tabular-nums";

/** What every line says: its colour, its name, about how many tokens it takes and how much of the whole that is. */
export function Line({ tone, name, tokens, share }: { tone: string; name: ReactNode; tokens: string; share: string }) {
  return (
    <>
      <span aria-hidden className={cn("size-2.5 rounded-sm", tone)} />
      <span className="min-w-0 [overflow-wrap:anywhere]">{name}</span>
      <span className={NUMBER}>{tokens}</span>
      <span className={cn(NUMBER, "text-muted-foreground")}>{share}</span>
    </>
  );
}

/** Its name, and how many things it holds where that says something. */
function partName(part: Filled, name: string): string {
  const called = t(`room.part.${part.kind}`, { name });
  const count =
    part.kind === "tools"
      ? part.items.reduce((sum, item) => sum + (item.tools ?? 0), 0)
      : part.kind === "connectors" || part.kind === "files"
        ? part.items.length + part.more
        : 0;
  return count === 0 ? called : t("room.part.counted", { part: called, count });
}

export type Things = {
  /** The Heinzel's name. */
  name: string;
  /** The words of a message in sight, else "". */
  text: (id: string) => string;
  onRead: (item: RoomItem, among: readonly RoomItem[]) => void;
  /** Stands beside a thing: what one can do about it at once. */
  act?: (item: RoomItem) => ReactNode;
};

/** One thing: the whole line shows it word for word. */
export function Thing({
  item,
  among,
  note,
  name,
  text,
  onRead,
  act,
}: { item: RoomItem; among: readonly RoomItem[]; note?: ReactNode } & Things) {
  const says = (
    <span className="min-w-0 flex-1">
      <span className="line-clamp-2 [overflow-wrap:anywhere]">{itemName(item, name, text)}</span>
      <span className="flex flex-wrap gap-x-1.5 text-xs text-muted-foreground empty:hidden">
        {note ?? (
          <>
            <span>
              {t("room.tokens", { count: kilo(item.tokens) })} · {pages(item.tokens)}
            </span>
            {!!item.tools && <span>{t(item.tools === 1 ? "room.tool" : "room.tools", { count: item.tools })}</span>}
          </>
        )}
      </span>
    </span>
  );
  return (
    <li className="flex min-h-11 items-center gap-1 text-sm">
      {item.ref ? (
        <NavRow
          data-ref={item.ref}
          onClick={() => onRead(item, among)}
          className="-ml-2 min-w-0 flex-1 gap-1 py-1 pr-1"
        >
          {says}
          <ChevronRight aria-hidden className="size-4 shrink-0 text-icon" />
        </NavRow>
      ) : (
        says
      )}
      {act?.(item)}
    </li>
  );
}

export function Part({
  part,
  limit,
  more,
  ...things
}: { part: Filled; limit: number | null /** Below the last one it lists. */; more?: ReactNode } & Things) {
  const [open, setOpen] = useState(false);
  return (
    <li>
      <NavRow aria-expanded={open} onClick={() => setOpen((was) => !was)} className={PRESS}>
        <Line
          tone={TONE[part.kind]}
          name={partName(part, things.name)}
          tokens={kilo(part.tokens)}
          share={share(part.tokens, limit)}
        />
        <ChevronRight aria-hidden className={cn("size-4 text-icon", open && "rotate-90")} />
      </NavRow>
      {open && (
        <ul className="flex flex-col pb-2 pl-4.5">
          <li className="pb-1 text-xs text-muted-foreground">{t(`room.means.${part.kind}`, { name: things.name })}</li>
          {part.items.map((item, at) => (
            <Thing key={item.ref ?? item.id ?? `${item.what}-${at}`} item={item} among={part.items} {...things} />
          ))}
          {more}
        </ul>
      )}
    </li>
  );
}

/** The parts as one bar, in the order of the lines below it. The rest of it is free. */
export function Bar({ parts, limit }: { parts: readonly Filled[]; limit: number }) {
  return (
    <div aria-hidden data-room-bar="" className="flex h-3 gap-px overflow-hidden rounded-full bg-muted">
      {parts.map(({ kind, tokens }) => (
        <span
          key={kind}
          className={cn("min-w-0.5", TONE[kind])}
          style={{ width: `${limit ? (tokens / limit) * 100 : 0}%` }}
        />
      ))}
    </div>
  );
}
