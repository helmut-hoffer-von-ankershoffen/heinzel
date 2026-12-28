// What a Heinzel has in mind now (ADR 0242): how full its AI's room is, one bar in the colours of its parts, and a line
// for each part with its tokens and its share, the largest first. A line opens, says what it is in plain words and names
// its things: each is read word for word with a press, and has the one thing one can do about it. Below: when the older part is summed up, and the press that
// does it now. The AI's own count is said as it is, all that hz works out from it is "about". The same view is the
// window over the message field, a block of the side panel and one of the Heinzel's page.

import { useQuery } from "@tanstack/react-query";
import { ChevronRight } from "lucide-react";
import { type ReactNode, useContext, useEffect, useId, useRef, useState } from "react";
import { api, unwrap } from "@/api/client";
import { keys } from "@/api/keys";
import { type ReadingPath, useReadingPath } from "@/chat/reading/path";
import { backTo, Reading } from "@/chat/reading/Reading";
import { ReadingSlot } from "@/chat/reading/slot";
import type { ContextText } from "@/chat/reading/text";
import { Button } from "@/components/ui/button";
import { NavRow } from "@/components/ui/nav-row";
import { t } from "@/i18n";
import { timeOfDay } from "@/lib/dayTime";
import { useWidth } from "@/lib/useWidth";
import { cn } from "@/lib/utils";
import { cents, type Pays } from "./money";
import { Bar, isFilled, LINE, Line, Part, PRESS, Thing, type Things } from "./PartLines";
import {
  itemName,
  kilo,
  moreRoom,
  needsYou,
  nextCost,
  oneNumber,
  type Room,
  type RoomCan,
  type RoomItem,
  roomWords,
  share,
  talkPercent,
  waitingSize,
} from "./room";
import { Summary } from "./Summary";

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
  /** Does what `can` of a thing says. */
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

type Props = {
  sessionId: string;
  name: string;
  room: Room;
  actions: RoomActions;
  pays: Pays;
  /** Id of the newest message: with it, what one read before is read anew. */
  newest?: string;
};

/** What can be done about a thing at once: beside its line, and where it is read. */
function Can({ item, name, actions }: { item: RoomItem; name: string; actions: RoomActions }) {
  const off = actions.switchOff(item);
  const { can } = item;
  // Its summary is read like everything else, in the view that the line opens.
  if (!off && (!can || can === "see-notes")) return null;
  const word = t(off ? "room.can.off" : WORDS[can as RoomCan]);
  return (
    <Button
      type="button"
      data-pane-action
      variant="ghost"
      size="sm"
      disabled={actions.busy}
      aria-label={t(off ? "room.can.offHere" : "room.can.on", {
        action: word,
        name: itemName(item, name, actions.text),
      })}
      onClick={off ?? (() => actions.act(item))}
    >
      {word}
    </Button>
  );
}

/** What the AI only knows by name: its size where hz knows it, for it takes no room until it is needed. */
function Waiting({ room, more, ...things }: { room: Room; more: ReactNode } & Things) {
  const [open, setOpen] = useState(false);
  const list = useId();
  if (room.waiting.length === 0) return null;
  const size = waitingSize(room);
  return (
    <li>
      <NavRow aria-expanded={open} aria-controls={list} onClick={() => setOpen((was) => !was)} className={PRESS}>
        <Line
          tone={FREE}
          name={
            room.on_demand === 0
              ? t("room.waiting.some")
              : t(room.on_demand === 1 ? "room.waiting.one" : "room.waiting", { count: room.on_demand })
          }
          tokens={size}
          share={size && "–"}
        />
        <ChevronRight aria-hidden className={cn("size-4 text-icon", open && "rotate-90")} />
      </NavRow>
      <ul id={list} className="flex flex-col pl-4.5 empty:hidden">
        {open && (
          <>
            <li className="pb-1 text-xs text-muted-foreground">{t("room.waiting.means")}</li>
            {room.waiting.map((item) => (
              <Thing
                key={item.ref ?? item.id ?? item.name}
                item={item}
                among={room.waiting}
                note={[
                  item.tools ? t(item.tools === 1 ? "room.tool" : "room.tools", { count: item.tools }) : "",
                  item.waits != null ? t("room.waiting.size", { count: kilo(item.waits) }) : "",
                ]
                  .filter(Boolean)
                  .join(" · ")}
                {...things}
              />
            ))}
            {more}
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

/** Every thing of every part, read once somebody wants more than the largest. */
function useAll(sessionId: string, newest: string, wanted: boolean) {
  return useQuery({
    queryKey: keys.heinzel.room.every(sessionId, newest),
    queryFn: () =>
      unwrap(api.GET("/heinzel/chat-context", { params: { query: { session_id: sessionId, every: true } } })),
    enabled: wanted,
    retry: false,
  });
}

/** So wide the text stands beside its list; else it takes the list's place. */
const BESIDE = 640;

export function RoomView(props: Readonly<Props>) {
  const { sessionId, name, actions, newest = "" } = props;
  const path = useReadingPath();
  const { at, left } = path;
  const whole = useRef<HTMLDivElement>(null);
  const list = useRef<HTMLDivElement>(null);
  const wide = useWidth(whole) >= BESIDE;
  const inFrame = useContext(ReadingSlot) !== null;
  useEffect(() => {
    if (left && at === null) backTo(list.current, left);
  }, [left, at]);
  const instead = at !== null && !inFrame && !wide;
  const [notes, setNotes] = useState(false);
  const onSummary = () => {
    path.back();
    setNotes(true);
  };
  return (
    <div ref={whole} className={cn(at !== null && !inFrame && wide && "grid grid-cols-2 items-start gap-6")}>
      <div ref={list} className={cn("min-w-0", instead && "hidden")}>
        <Fullness {...props} path={path} notes={notes} onNotes={setNotes} />
      </div>
      <Reading
        source={{ sessionId, name, turnId: null, newest }}
        path={path}
        can={(text) => <About text={text} {...{ name, actions, onSummary }} />}
        className={cn(!inFrame && "rounded-lg border border-border", !inFrame && wide && "sticky top-4 max-h-[80vh]")}
      />
    </div>
  );
}

/** Below a text that is read: the way to its message, or to where the person changes it. */
function About({
  text,
  name,
  actions,
  onSummary,
}: {
  text: ContextText;
  name: string;
  actions: RoomActions;
  onSummary: () => void;
}) {
  const { what, id, ref, can } = text;
  if (can === "see-notes")
    return (
      <Button type="button" data-pane-action size="sm" onClick={onSummary}>
        {t("room.summary.change")}
      </Button>
    );
  if (what === "tool") return null;
  const goes = id ? actions.goTo(id) : null;
  if (goes)
    return (
      <Button type="button" data-pane-action size="sm" onClick={goes}>
        {t("room.can.goThere")}
      </Button>
    );
  const named = ref.startsWith("place:") ? ref.slice("place:".length) : id;
  const item = { what, id: named ?? null, name: text.name ?? null, tokens: 0, can: can ?? null, on_demand: false };
  return <Can item={item as RoomItem} name={name} actions={actions} />;
}

function Fullness({
  sessionId,
  name,
  room: read,
  actions,
  pays,
  newest = "",
  path,
  notes: reading,
  onNotes: setReading,
}: Props & { path: ReadingPath; notes: boolean; onNotes: (open: boolean) => void }) {
  const [every, setEvery] = useState(false);
  const all = useAll(sessionId, newest, every);
  const listed = all.data;
  const room = oneNumber(
    listed
      ? {
          ...read,
          parts: read.parts.map((part) => {
            const whole = listed.parts.find(({ kind }) => kind === part.kind);
            return whole ? { ...part, items: whole.items, more: 0 } : part;
          }),
          waiting: listed.waiting,
          waiting_more: 0,
        }
      : read,
  );
  const yours = needsYou(room);
  const summary = useId();
  const { limit, used } = room;
  const filled = room.parts.filter(isFilled).sort((a, b) => b.tokens - a.tokens);
  const older = room.summed_up > 0;
  const next = pays === "use" ? nextCost(room) : null;
  const onNotes = () => setReading(!reading);
  const things: Things = {
    name,
    text: actions.text,
    onRead: (item, among) =>
      path.open(
        item.ref ?? "",
        among.flatMap(({ ref }) => ref ?? []),
      ),
    act: (item) => <Can item={item} name={name} actions={actions} />,
  };
  const more = (count: number) =>
    count > 0 && (
      <li>
        <Button type="button" data-pane-action size="sm" disabled={all.isFetching} onClick={() => setEvery(true)}>
          {t(count === 1 ? "room.moreOne" : "room.more", { count })}
        </Button>
        {all.isError && (
          <span role="alert" className="pl-2 text-xs">
            {t("inside.failed")}
          </span>
        )}
      </li>
    );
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
          <Part key={part.kind} part={part} limit={limit} more={more(part.more)} {...things} />
        ))}
        {limit !== null && (
          <>
            <li className={cn(LINE, "min-h-9")}>
              <Line tone={RESERVE} name={t("room.reserve")} tokens={kilo(kept)} share={share(kept, limit)} />
            </li>
            <li className={cn(LINE, "min-h-9")}>
              <Line
                tone={FREE}
                name={t("room.free")}
                tokens={kilo(Math.max(0, limit - used - kept))}
                share={share(Math.max(0, limit - used - kept), limit)}
              />
            </li>
          </>
        )}
        <Waiting room={room} more={more(room.waiting_more)} {...things} />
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
