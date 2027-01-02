// What Heinzels wrote to each other, in the chat of one of them: a line of its own with the other one's face and name,
// never a bubble, so that nobody takes it for the person's words or for this Heinzel's answer. Several in a row are one
// line that opens. A name leads into that Heinzel's chat; one that lives on another Mac says where.
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { ChevronRight, Lightbulb, SquareTerminal } from "lucide-react";
import { Fragment } from "react";
import { api, unwrap } from "@/api/client";
import { keys } from "@/api/keys";
import type { components } from "@/api/schema";
import { MessageTime } from "@/chat/MessageTime";
import { HeinzelAvatar } from "@/components/HeinzelAvatar";
import { Button } from "@/components/ui/button";
import { MoreLine } from "@/components/ui/nav-row";
import { appearanceLook } from "@/heinzel/look";
import { t } from "@/i18n";
import { useOpenChat } from "@/lib/chatIntent";
import { fullMoment } from "@/lib/dayTime";
import { cn } from "@/lib/utils";
import { isBy } from "./place";
import type { Address, CrewMessage, Reached } from "./types";
import { NAMED, namesOf, sentence } from "./words";

export type Known = Map<string, components["schemas"]["SessionSummary"]>;
type Shared = {
  /** Whose chat this is. */
  sessionId: string;
  /** Every Heinzel of this hz, for its face and its chat. */
  known: Known;
  zone?: string;
};

/** As the person knows it: its name of today where it lives here, and else what it was called when this was written. */
const nameOf = (one: Address, known: Known) => (one.workspace ? undefined : known.get(one.heinzel)?.name) || one.name;
const fullName = (one: Address, known: Known) =>
  one.workspace
    ? t("crew.nameOn", { name: nameOf(one, known), place: one.workspace_name || t("crew.elsewhere") })
    : nameOf(one, known);

function Face({ one, known, className }: Readonly<{ one: Address; known: Known; className?: string }>) {
  const here = one.workspace ? undefined : known.get(one.heinzel);
  return (
    <HeinzelAvatar
      view="bust"
      {...appearanceLook(here?.appearance)}
      className={cn("size-5 shrink-0 overflow-hidden", className)}
    />
  );
}

/** Its face and name; one press opens its chat, if it lives here and has not been retired. */
export function Who({ one, known }: Readonly<{ one: Address; known: Known }>) {
  const open = useOpenChat();
  const here = one.workspace ? undefined : known.get(one.heinzel);
  const pill = (
    <span
      className={cn(
        "inline-flex h-7 min-w-0 max-w-full items-center gap-1 rounded-full text-sm font-medium text-foreground",
        here && here.state !== "retired" && "border border-border bg-card pr-2 pl-1 group-hover:bg-accent",
      )}
    >
      <Face one={one} known={known} />
      <span className="truncate">{nameOf(one, known)}</span>
      {one.workspace && (
        <span className="shrink-0 font-normal text-muted-foreground">
          {t("crew.on", { place: one.workspace_name || t("crew.elsewhere") })}
        </span>
      )}
      {here && here.state !== "retired" && <ChevronRight aria-hidden className="-mr-1 size-3.5 shrink-0 text-icon" />}
    </span>
  );
  if (!here || here.state === "retired") return pill;
  return (
    <Button
      type="button"
      variant="ghost"
      onClick={() => open(one.heinzel)}
      aria-label={t("crew.open", { name: nameOf(one, known) })}
      title={t("crew.open", { name: nameOf(one, known) })}
      // The pill is small, what takes the finger is not.
      className="group h-auto min-w-0 max-w-full rounded-full p-0 hover:bg-transparent pointer-coarse:-my-2 pointer-coarse:min-h-11"
    >
      {pill}
    </Button>
  );
}

/** How far a message has come, where the person should know: not a word while all is well. */
function stateOf({ state, why, over, to }: Reached): { words: string; bad?: boolean } | null {
  switch (state) {
    case "not-delivered":
      if (why === "Further delivery stopped") return { words: t("crew.delivery.stopped") };
      return { words: why ? t("crew.state.failedWhy", { why: sentence(why) }) : t("crew.state.failed"), bad: true };
    case "not-delivered-yet":
      if (over)
        return { words: t(why === "Further delivery stopped" ? "crew.delivery.stopped" : "crew.delivery.expired") };
      return { words: sentence(why) || t("crew.state.waits", { place: to.workspace_name }) };
    case "sent":
      return { words: t("crew.state.sent", { place: to.workspace_name || t("crew.elsewhere") }) };
    case "arrived":
      return { words: sentence(why) || t("crew.state.arrived") };
    default:
      return over && why ? { words: sentence(why) } : null;
  }
}

const topicsOf = ({ topics }: CrewMessage) => (topics ?? []).map((topic) => `#${topic}`);

/** Stop retries per destination. A lost acknowledgement can mean the first delivery already arrived. */
function StopDelivery({ message, to }: Readonly<{ message: string; to: Address }>) {
  const client = useQueryClient();
  const cancel = useMutation({
    mutationFn: () => unwrap(api.POST("/heinzel/message-cancel", { body: { message, connection: to.workspace } })),
    retry: false,
    onSettled: async () => {
      await Promise.all([
        client.invalidateQueries({ queryKey: keys.heinzel.allCrewMessages }),
        client.invalidateQueries({ queryKey: keys.heinzel.workspaces }),
      ]);
    },
  });
  if (cancel.isSuccess)
    return (
      <p role="status" className="text-xs">
        {t("crew.delivery.stopped")}
      </p>
    );
  return (
    <div>
      <Button
        type="button"
        variant="outline"
        size="sm"
        className="pointer-coarse:min-h-11"
        disabled={cancel.isPending}
        onClick={() => cancel.mutate()}
      >
        {t("crew.delivery.stop", { place: to.workspace_name || t("crew.elsewhere") })}
      </Button>
      {cancel.isError && (
        <p role="alert" className="text-xs text-warn">
          {t("crew.delivery.changed")}
        </p>
      )}
    </div>
  );
}

/** One message, or one line of hz's own news. */
function Line({ message, sessionId, known, zone }: Readonly<Shared & { message: CrewMessage }>) {
  if (message.kind !== "message") {
    const Icon = message.kind === "ended" ? SquareTerminal : Lightbulb;
    return (
      <p className="flex gap-2 text-sm text-muted-foreground">
        <Icon aria-hidden className="mt-0.5 size-4 shrink-0 text-icon" />
        <span className="line-clamp-4 min-w-0 whitespace-pre-line [overflow-wrap:anywhere]">{message.text}</span>
      </p>
    );
  }
  const own = isBy(message, sessionId);
  const topics = topicsOf(message);
  const waiting = new Map(
    (own && topics.length === 0 && !message.written_in ? (message.reached ?? []) : [])
      .filter(({ state, to, over }) => !over && to.workspace && (state === "sent" || state === "not-delivered-yet"))
      .map(({ to }) => [to.workspace, to] as const),
  );
  // Written into a topic it is for whoever follows that: the topic is named, not everybody who did.
  const others = own ? (topics.length > 0 ? [] : message.to) : message.by ? [message.by] : [];
  const also = own || topics.length > 0 ? [] : message.to.filter((one) => one.heinzel !== sessionId || one.workspace);
  const told = (message.reached ?? []).flatMap((one) => {
    if (!own) return [];
    const state = stateOf(one);
    return state ? [{ key: `${one.to.workspace}/${one.to.heinzel}`, name: nameOf(one.to, known), ...state }] : [];
  });
  return (
    <div className="flex min-w-0 flex-col gap-1">
      <div className="flex min-w-0 flex-wrap items-center gap-x-1.5 gap-y-1 text-sm text-muted-foreground">
        {own && <span>{t(message.answers ? "crew.answered" : "crew.told")}</span>}
        {!own && !message.by && <span className="font-medium text-foreground">{t("crew.you")}</span>}
        {others.slice(0, NAMED + 1).map((one, index) => (
          <Fragment key={`${one.workspace}/${one.heinzel}`}>
            {index === NAMED && others.length > NAMED + 1 ? (
              <span>{t("crew.more", { count: others.length - NAMED })}</span>
            ) : (
              <Who one={one} known={known} />
            )}
          </Fragment>
        ))}
        {!own && message.answers && <span>{t("crew.answers")}</span>}
        {topics.length > 0 && (
          <span className="[overflow-wrap:anywhere]">
            {own ? topics.join(", ") : t("crew.inTopic", { topics: topics.join(", ") })}
          </span>
        )}
        {also.length > 0 && <span>{t("crew.also", { names: namesOf(also.map((one) => fullName(one, known))) })}</span>}
      </div>
      <p className="whitespace-pre-wrap text-sm [overflow-wrap:anywhere]">{message.text || t("crew.lost")}</p>
      {message.deadline && (
        <time dateTime={message.deadline} className="text-xs text-muted-foreground">
          {t("crew.delivery.deadline", { when: fullMoment(message.deadline, zone) })}
        </time>
      )}
      {told.map(({ key, name, words, bad }) => (
        <p key={key} className={cn("text-xs", bad ? "text-warn" : "text-muted-foreground")}>
          {told.length > 1 || message.to.length > 1 ? t("crew.state.of", { name, state: words }) : words}
        </p>
      ))}
      {Array.from(waiting, ([id, to]) => (
        <StopDelivery key={id} message={message.message_id} to={to} />
      ))}
    </div>
  );
}

/** The others in some messages, each once, in the order they came. */
function othersIn(messages: CrewMessage[], sessionId: string): Address[] {
  const found = new Map<string, Address>();
  for (const { kind, by, to, topics } of messages)
    for (const one of kind === "message" ? [...(by ? [by] : []), ...(topics?.length ? [] : to)] : [])
      if (one.workspace || one.heinzel !== sessionId) found.set(`${one.workspace}/${one.heinzel}`, one);
  return [...found.values()];
}

/** What a closed line says: whom with and how many; a single one says itself. */
function summary(messages: CrewMessage[], others: Address[], { sessionId, known }: Shared): string {
  const [only] = messages;
  if (messages.length === 1 && only) {
    if (only.kind !== "message") return only.text;
    const own = isBy(only, sessionId);
    const topics = topicsOf(only);
    const people = [...(own || only.by ? [] : [t("crew.you")]), ...others.map((one) => fullName(one, known))];
    const names =
      own || topics.length === 0
        ? namesOf([...people, ...topics])
        : `${namesOf(people)} ${t("crew.inTopic", { topics: topics.join(", ") })}`;
    const key = own ? (only.answers ? "crew.line.answered" : "crew.line.told") : "crew.line.from";
    return t(key, { names, text: only.text || t("crew.lost") });
  }
  const topics = [...new Set(messages.flatMap(topicsOf))];
  const you = messages.some((one) => one.kind === "message" && !one.by) ? [t("crew.you")] : [];
  const names = [...you, ...others.map((one) => fullName(one, known)), ...topics];
  if (names.length === 0) return t("crew.line.news", { count: messages.length });
  return t("crew.line.many", {
    names: namesOf(names),
    count: messages.length,
  });
}

/** So many stand open by themselves; more are one line. */
const OPEN = 2;

/**
 * The messages of one place in the chat. `folded`: one line whatever comes, for the time it is still going on: then
 * nothing below moves with each message.
 */
export function CrewTalk({
  messages,
  folded = false,
  open,
  onOpen,
  ...shared
}: Readonly<Shared & { messages: CrewMessage[]; folded?: boolean; open: boolean; onOpen: (open: boolean) => void }>) {
  const others = othersIn(messages, shared.sessionId);
  const line = folded || messages.length > OPEN;
  const lines = (
    // Above each stands the room for its time; the first one needs none of it, for the row above ends there.
    <ul className={cn("flex flex-col gap-1", !line && "[&>li:first-child]:-mt-3")}>
      {messages.map((message) => (
        <li key={message.message_id}>
          <MessageTime at={message.at} own={false} tabbable={false} zone={shared.zone}>
            <Line message={message} {...shared} />
          </MessageTime>
        </li>
      ))}
    </ul>
  );
  return (
    <section
      data-message-speaker="crew"
      data-crew-talk={messages.length}
      aria-label={t("crew.talk")}
      className="ml-8 min-w-0 border-l-2 border-border pl-3"
    >
      {line && (
        <MoreLine
          open={open}
          onClick={() => onOpen(!open)}
          className="flex w-full min-w-0 gap-1.5 text-left text-sm pointer-fine:min-h-9"
        >
          {others.length > 0 && (
            <span aria-hidden className="flex shrink-0 -space-x-1.5">
              {others.slice(0, NAMED).map((one) => (
                <Face key={`${one.workspace}/${one.heinzel}`} one={one} known={shared.known} />
              ))}
            </span>
          )}
          <span className="min-w-0 truncate">{summary(messages, others, shared)}</span>
        </MoreLine>
      )}
      {(!line || open) && lines}
    </section>
  );
}
