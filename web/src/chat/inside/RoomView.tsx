// What a Heinzel has in mind now (ADR 0242): how full its AI's room is, one bar in the colours of its parts, and a line
// for each part with its tokens and its share, the largest first. A line opens, says what it is in plain words and names
// its things, each with the one thing one can do about it. Below: when the older part is summed up, and the press that
// does it now. The AI's own count is said as it is, all that hz works out from it is "about". The same view is the
// window over the message field, a block of the side panel and one of the Heinzel's page.
import { ChevronRight } from "lucide-react";
import { type ReactNode, useId, useState } from "react";
import { Button } from "@/components/ui/button";
import { NavRow } from "@/components/ui/nav-row";
import { t } from "@/i18n";
import { timeOfDay } from "@/lib/dayTime";
import { cn } from "@/lib/utils";
import { cents, type Pays } from "./money";
import {
  itemName,
  kilo,
  moreRoom,
  needsYou,
  nextCost,
  oneNumber,
  pages,
  percentOf,
  type Room,
  type RoomCan,
  type RoomItem,
  type RoomKind,
  type RoomPart,
  roomWords,
  share,
  talkPercent,
  waitingSize,
} from "./room";
import { Summary } from "./Summary";

const TONE = {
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
/** A part that something fills; what is free has rows of its own below. */
type Filled = RoomPart & { kind: keyof typeof TONE };
const isFilled = (part: RoomPart): part is Filled => part.tokens > 0 && part.kind in TONE;
const RESERVE = "border border-icon bg-muted";
const FREE = "border border-border";
const WORDS = {
  "see-notes": "room.can.read",
  "change-role": "room.can.change",
  "open-job": "room.can.open",
  "plugin-settings": "room.can.settings",
  "connection-settings": "room.can.settings",
  remove: "room.can.takeOut",
} as const satisfies Record<RoomCan, string>;

export type RoomActions = {
  /** Does what `can` of a thing says; reading the notes happens here. */
  act: (item: RoomItem) => void;
  /** Switches a connector off for this chat alone, where hz can. */
  switchOff: (item: RoomItem) => (() => void) | null;
  /** The connector that was just switched off, and the way back. */
  off: { name: string; undo: () => void } | null;
  /** Brings a message into sight, where it can. */
  goTo: (id: string) => (() => void) | null;
  /** The words of a message in sight, else "". */
  text: (id: string) => string;
  sumUp: () => void;
  /** Chooses how long the talk may get, in kB; null leaves it to hz. */
  sumUpAt: (kb: number | null) => void;
  /** It sums up at this moment, which takes some seconds and can be stopped. */
  sums: boolean;
  stopSummingUp: () => void;
  busy: boolean;
  /** Why the last press did not work, in hz's own sentence. */
  problem: string | null;
};

const ROW = "grid grid-cols-[0.625rem_minmax(0,1fr)_3.25rem_2.5rem_1rem] items-center gap-x-2 text-left text-sm";
const PRESS = cn(ROW, "-mx-2 w-[calc(100%+1rem)]");
const NUMBER = "text-right text-xs tabular-nums";

/** What every line says: its colour, its name, about how many tokens it takes and how much of the whole that is. */
function Line({ tone, name, tokens, share }: { tone: string; name: ReactNode; tokens: string; share: string }) {
  return (
    <>
      <span aria-hidden className={cn("size-2.5 rounded-sm", tone)} />
      <span className="min-w-0 [overflow-wrap:anywhere]">{name}</span>
      <span className={NUMBER}>{tokens}</span>
      <span className={cn(NUMBER, "text-muted-foreground")}>{share}</span>
    </>
  );
}

/** The size of one thing, in tokens and in the pages a person knows. */
const Size = ({ tokens }: { tokens: number }) => (
  <span>
    {t("room.tokens", { count: kilo(tokens) })} · {pages(tokens)}
  </span>
);

type Shared = { name: string; actions: RoomActions; onNotes: (() => void) | undefined };

function Thing({ item, name, actions, onNotes }: { item: RoomItem } & Shared) {
  const called = itemName(item, name, actions.text);
  const goes = item.id ? actions.goTo(item.id) : null;
  const { can } = item;
  const off = actions.switchOff(item);
  const press = off ?? (can === "see-notes" ? onNotes : can ? () => actions.act(item) : goes);
  const word = t(off ? "room.can.off" : can ? WORDS[can] : "room.can.goThere");
  return (
    <li className="flex min-h-11 items-center gap-2 text-sm">
      <span className="min-w-0 flex-1 py-1">
        <span className="line-clamp-2 [overflow-wrap:anywhere]">{called}</span>
        <span className="flex flex-wrap gap-x-1.5 text-xs text-muted-foreground">
          <Size tokens={item.tokens} />
          {item.tools != null && (
            <span>
              {t(item.on_demand ? "room.toolsWhenNeeded" : item.tools === 1 ? "room.tool" : "room.tools", {
                count: item.tools,
              })}
            </span>
          )}
        </span>
      </span>
      {press && (
        <Button
          type="button"
          data-pane-action
          variant="ghost"
          size="sm"
          disabled={actions.busy}
          aria-label={t(off ? "room.can.offHere" : "room.can.on", { action: word, name: called })}
          onClick={press}
        >
          {word}
        </Button>
      )}
    </li>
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
  if (count === 0) return called;
  return t("room.part.counted", { part: called, count });
}

function Part({ part, limit, ...shared }: { part: Filled; limit: number | null } & Shared) {
  const [open, setOpen] = useState(false);
  const line = (
    <Line
      tone={TONE[part.kind]}
      name={partName(part, shared.name)}
      tokens={kilo(part.tokens)}
      share={share(part.tokens, limit)}
    />
  );
  return (
    <li>
      <NavRow aria-expanded={open} onClick={() => setOpen((was) => !was)} className={PRESS}>
        {line}
        <ChevronRight aria-hidden className={cn("size-4 text-icon", open && "rotate-90")} />
      </NavRow>
      {open && (
        <ul className="flex flex-col pb-2 pl-4.5">
          <li className="pb-1 text-xs text-muted-foreground">{t(`room.means.${part.kind}`, { name: shared.name })}</li>
          {part.items.map((item, at) => (
            <Thing key={item.id ?? `${item.what}-${at}`} item={item} {...shared} />
          ))}
          {part.more > 0 && (
            <li className="text-xs text-muted-foreground">
              {t(part.more === 1 ? "room.moreOne" : "room.more", { count: part.more })}
            </li>
          )}
        </ul>
      )}
    </li>
  );
}

type Props = { sessionId: string; name: string; room: Room; actions: RoomActions; pays: Pays };

/** The parts as one bar, in the order of the lines below it. The rest of it is free. */
function Bar({ parts, limit }: { parts: readonly Filled[]; limit: number }) {
  return (
    <div aria-hidden data-room-bar="" className="flex h-3 gap-px overflow-hidden rounded-full bg-muted">
      {parts.map(({ kind, tokens }) => (
        <span key={kind} className={cn("min-w-0.5", TONE[kind])} style={{ width: `${percentOf(tokens, limit)}%` }} />
      ))}
    </div>
  );
}

/** What the AI only knows by name: its size, and a dash, for it takes no room until it is needed. */
function Waiting({ room, actions }: { room: Room; actions: RoomActions }) {
  const [open, setOpen] = useState(false);
  const list = useId();
  if (room.waiting.length === 0) return null;
  return (
    <li>
      <NavRow aria-expanded={open} aria-controls={list} onClick={() => setOpen((was) => !was)} className={PRESS}>
        <Line
          tone={FREE}
          name={t(room.on_demand === 1 ? "room.waiting.one" : "room.waiting", { count: room.on_demand })}
          tokens={waitingSize(room)}
          share="–"
        />
        <ChevronRight aria-hidden className={cn("size-4 text-icon", open && "rotate-90")} />
      </NavRow>
      <ul id={list} className="flex flex-col pl-4.5 empty:hidden">
        {open && (
          <>
            <li className="pb-1 text-xs text-muted-foreground">{t("room.waiting.means")}</li>
            {room.waiting.map((item) => {
              const off = actions.switchOff(item);
              const called = item.name ?? "";
              return (
                <li key={item.id ?? called} className="flex min-h-11 items-center gap-2 text-sm">
                  <span className="min-w-0 flex-1 py-1">
                    <span className="block [overflow-wrap:anywhere]">{called}</span>
                    <span className="block text-xs text-muted-foreground">
                      {t(item.tools === 1 ? "room.tool" : "room.tools", { count: item.tools ?? 0 })} ·{" "}
                      {item.waits != null
                        ? t("room.waiting.size", { count: kilo(item.waits) })
                        : t("room.waiting.unknown")}
                    </span>
                  </span>
                  {off && (
                    <Button
                      type="button"
                      data-pane-action
                      variant="ghost"
                      size="sm"
                      disabled={actions.busy}
                      aria-label={t("room.can.offHere", { action: t("room.can.off"), name: called })}
                      onClick={off}
                    >
                      {t("room.can.off")}
                    </Button>
                  )}
                </li>
              );
            })}
            {room.waiting_more > 0 && (
              <li className="pb-2 text-xs text-muted-foreground">{t("room.more", { count: room.waiting_more })}</li>
            )}
          </>
        )}
      </ul>
    </li>
  );
}

/** When the older part becomes a summary: how far that is, the choice, and the press that does it now. */
function SumUp({ name, room, actions }: { name: string; room: Room; actions: RoomActions }) {
  const field = useId();
  const left = Math.max(0, room.talk_room - room.talk);
  return (
    <section aria-label={t("room.sum")} className="flex flex-col gap-2">
      <hr className="mb-1 border-border" />
      <p className="text-sm font-medium">
        {t(left > 0 ? "room.until" : "room.until.next", { count: kilo(left), name })}
      </p>
      <div aria-hidden className="h-1.5 overflow-hidden rounded-full bg-muted">
        <span className="block h-full rounded-full bg-series-1" style={{ width: `${talkPercent(room)}%` }} />
      </div>
      <p className="text-xs text-muted-foreground">
        {t("room.until.means", { talk: kilo(room.talk), room: kilo(room.talk_room) })} {roomWords(name, room)}.
      </p>
      {room.lengths.length > 0 && (
        <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-sm">
          <label htmlFor={field} className="min-w-0 flex-1">
            {t("room.at")}
          </label>
          <select
            id={field}
            value={room.sums_up_at ?? ""}
            disabled={actions.busy}
            onChange={(event) => actions.sumUpAt(event.target.value ? Number(event.target.value) : null)}
            className="h-9 rounded-lg border border-border bg-input px-2 text-sm pointer-coarse:h-11"
          >
            <option value="">{t("room.at.itself")}</option>
            {room.lengths.map(({ kb, tokens }) => (
              <option key={kb} value={kb}>
                {t("room.at.size", { count: kilo(tokens) })}
              </option>
            ))}
          </select>
          <p className="w-full text-xs text-muted-foreground">{t("room.at.means")}</p>
        </div>
      )}
      {actions.sums ? (
        <div className="flex flex-wrap items-center gap-2">
          <p role="status" className="text-sm">
            {t("room.summing", { name })}
          </p>
          <Button type="button" data-pane-action size="sm" onClick={actions.stopSummingUp}>
            {t("room.summing.stop")}
          </Button>
        </div>
      ) : (
        <div className="flex flex-col items-start gap-1.5">
          <Button
            type="button"
            data-pane-action
            size="sm"
            disabled={actions.busy || !room.can_sum_up}
            onClick={actions.sumUp}
          >
            {t("room.sumUp")}
          </Button>
          <p className="text-xs text-muted-foreground">
            {t(room.can_sum_up ? "room.sumUp.stays" : room.answering ? "room.sumUp.later" : "room.sumUp.short", {
              name,
            })}
          </p>
        </div>
      )}
    </section>
  );
}

export function RoomView({ sessionId, name, room: read, actions, pays }: Readonly<Props>) {
  const room = oneNumber(read);
  const yours = needsYou(room);
  const [reading, setReading] = useState(false);
  const summary = useId();
  const { limit, used } = room;
  const filled = room.parts.filter(isFilled).sort((a, b) => b.tokens - a.tokens);
  const older = room.summed_up > 0;
  const next = pays === "use" ? nextCost(room) : null;
  const onNotes = older ? () => setReading((was) => !was) : undefined;
  const kept = room.parts.find(({ kind }) => kind === "reserve")?.tokens ?? 0;
  const how = moreRoom(room);
  const about = room.measured ? "" : t("room.about");
  return (
    <div className="flex flex-col gap-3">
      <div className="flex flex-col gap-1.5">
        <p className="flex flex-wrap items-baseline justify-between gap-x-3">
          <span className={cn("text-lg font-semibold tabular-nums", yours && "text-warn")}>
            {limit ? t("room.used", { about, percent: share(used, limit) }) : t("room.used.unknown")}
          </span>
          <span className="text-sm tabular-nums">
            {room.exact ? "" : t("room.about")}
            {kilo(used)}
            {limit ? ` / ${kilo(limit)}` : ""}
          </span>
        </p>
        <Bar parts={filled} limit={limit ?? used} />
        <p className="text-xs text-muted-foreground">
          {room.counted !== null && room.counted_at
            ? t(room.exact ? "room.counted" : "room.reckoned", { time: timeOfDay(room.counted_at) })
            : t("room.guessed")}
        </p>
      </div>
      {yours && <p className="text-sm">{t("room.left.do")}</p>}
      <ul className="flex flex-col">
        {filled.map((part) => (
          <Part key={part.kind} part={part} limit={limit} name={name} actions={actions} onNotes={onNotes} />
        ))}
        {limit !== null && (
          <>
            <li className={cn(ROW, "min-h-9")}>
              <Line tone={RESERVE} name={t("room.reserve")} tokens={kilo(kept)} share={share(kept, limit)} />
            </li>
            <li className={cn(ROW, "min-h-9")}>
              <Line
                tone={FREE}
                name={t("room.free")}
                tokens={kilo(Math.max(0, limit - used - kept))}
                share={share(Math.max(0, limit - used - kept), limit)}
              />
            </li>
          </>
        )}
        <Waiting room={room} actions={actions} />
      </ul>
      {actions.off && (
        <p role="status" className="flex flex-wrap items-center gap-2 text-sm">
          <span className="min-w-0 flex-1">{t("room.offHere", { name: actions.off.name })}</span>
          <Button type="button" data-pane-action size="sm" disabled={actions.busy} onClick={actions.off.undo}>
            {t("room.offHere.undo")}
          </Button>
        </p>
      )}
      {how && <p className="text-sm text-muted-foreground">{t(how)}</p>}
      {next !== null && (
        <p className="text-sm">{t(next < 0.005 ? "room.next.little" : "room.next.about", { money: cents(next) })}</p>
      )}
      <SumUp name={name} room={room} actions={actions} />
      {(older || (room.summed_up_at && !actions.sums)) && (
        <div className="flex flex-wrap items-center gap-2">
          {older && (
            <>
              <p className="w-full text-sm">
                {t(room.summed_up === 1 ? "room.older.one" : "room.older", { name, count: room.summed_up })}
              </p>
              <Button
                type="button"
                data-pane-action
                variant="ghost"
                size="sm"
                aria-expanded={reading}
                aria-controls={summary}
                onClick={onNotes}
              >
                {t(reading ? "room.summary.close" : "room.summary.read")}
              </Button>
            </>
          )}
          {room.summed_up_at && !actions.sums && (
            <p role="status" className="text-xs text-muted-foreground">
              {t("room.summedUp", { time: timeOfDay(room.summed_up_at) })}
            </p>
          )}
        </div>
      )}
      {actions.problem && (
        <p role="alert" className="text-sm">
          {actions.problem}
        </p>
      )}
      <div id={summary} className="empty:hidden">
        {reading && older && <Summary sessionId={sessionId} name={name} at={room.summed_up_at} />}
      </div>
    </div>
  );
}
