// What a Heinzel's turn proposed with its tools, as cards in its chat: each runs only on Do it (ADR 0045, 0162).

import { queryOptions, useQuery, useQueryClient } from "@tanstack/react-query";
import { ChevronRight, CircleAlert, CircleCheck, CircleSlash, Undo2 } from "lucide-react";
import { useRef, useState } from "react";
import { ApiError, api, problem, type SchemaChatAction, type SchemaChatSession } from "@/api/client";
import { keys } from "@/api/keys";
import { takeInAll } from "@/api/overlay";
import { staysThere, useThere } from "@/api/there";
import { ActionCard, Values } from "@/chat/ActionCard";
import { actOf, wishOf } from "@/chat/acts";
import { cardKey, useSteadyCards } from "@/chat/firstClick";
import { LetterCard } from "@/chat/LetterCard";
import { UnsureCard } from "@/chat/UnsureCard";
import type { HeinzelLook } from "@/components/heinzel";
import { Button } from "@/components/ui/button";
import { heinzelChanged } from "@/heinzel/changed";
import { t } from "@/i18n";
import { cn } from "@/lib/utils";

async function result<T>(call: Promise<{ data?: T; error?: unknown; response: Response }>): Promise<T> {
  const { data, error, response } = await call;
  if (response.ok && data !== undefined) return data;
  throw problem(response.status, error);
}

/** The Heinzel's actions chats, checked to be this Heinzel's own: a chat bound elsewhere is never shown. */
function own(chats: SchemaChatSession[], sessionId: string): SchemaChatSession[] {
  if (chats.some((chat) => chat.personal_session_id !== sessionId || chat.context?.kind !== "heinzel"))
    throw new Error("This conversation does not belong to the selected Heinzel.");
  return chats;
}

export function heinzelActionsKey(sessionId: string) {
  return keys.system.runner.chat.ofHeinzel(sessionId);
}

/** Pressed somewhere else, and under way. */
const runs = ({ status }: SchemaChatAction) => status === "running";
const RUNNING_MS = 3000;
const REFUSED = 400;

/** How the Heinzel's cards are read; `refresh` is whatever may have brought a new one. */
export const readActions = (sessionId: string, refresh: unknown) =>
  queryOptions({
    queryKey: [...heinzelActionsKey(sessionId), refresh],
    queryFn: async () =>
      own(
        await result(
          api.GET("/system/runner/chat/heinzel-actions", { params: { query: { durable_session: sessionId } } }),
        ),
        sessionId,
      ),
    // This Heinzel's cards stand until the new answer is there; another one's never do.
    refetchInterval: ({ state }) => (state.data?.some((chat) => chat.actions?.some(runs)) ? RUNNING_MS : false),
    placeholderData: (before, query) => (query?.queryKey[4] === sessionId ? before : undefined),
    retry: false,
  });

/** A text written anew stands where the one before it stood, not at the end of the list. */
function inPlace(actions: readonly SchemaChatAction[]): SchemaChatAction[] {
  const place = new Map<string, number>();
  for (const [index, { id, instead }] of actions.entries()) place.set(id, place.get(instead) ?? index);
  return actions.toSorted((one, other) => (place.get(one.id) ?? 0) - (place.get(other.id) ?? 0));
}

/** Whether nobody knows if it was done, and its person was not told so for good. */
const unsure = ({ status, settled }: SchemaChatAction) => status === "uncertain" && !settled;

/** Whether its person has something to do about it. */
export const waits = (action: SchemaChatAction) => action.status === "pending" || unsure(action);

type Press = "approve" | "again" | "look" | "decline";

/** What came of a press, in words. */
function saidOf(action: SchemaChatAction, press: Press, failed: boolean): string {
  const does = wishOf(action).does || t("durable.heinzelActionThis");
  if (failed) return t("durable.heinzelActionNotDone", { reason: action.result || action.status });
  if (action.status === "uncertain") return t("unsure.left");
  if (press === "look" && action.status === "done") return t("unsure.found");
  if (action.letter)
    return action.status === "done" ? t("letter.done", { whom: action.letter.whom.join(", ") }) : t("letter.rejected");
  return t(action.status === "done" ? "durable.heinzelActionDone" : "durable.heinzelActionDeclined", { does });
}

/** What came of a press, in one line where the card stood; what it was about is one press away. hz has no way of its own
 * to take back what a connected server did, so where it can be taken back, one press asks the Heinzel to. */
function Outcome({
  action,
  press,
  name = t("chat.yourHeinzel"),
  onSay,
}: {
  action: SchemaChatAction;
  press: Press;
  name?: string;
  onSay?: (words: string) => void;
}) {
  const left = action.status === "uncertain" && action.settled; // its person let it be
  const failed = action.status !== "done" && action.status !== "declined" && !left;
  const Sign = failed ? CircleAlert : action.status === "done" ? CircleCheck : CircleSlash;
  const said = saidOf(action, press, failed);
  const values = action.values ?? [];
  const about =
    action.letter || left
      ? undefined
      : values.find((each) => !each.own && each.value.length < 80 && !each.value.includes("\n"))?.value;
  const line = (
    <span role={failed ? "alert" : "status"} className="min-w-0 flex-1 [overflow-wrap:anywhere]">
      {said}
      {about && <span className="text-muted-foreground"> {about}</span>}
    </span>
  );
  const sign = (
    <Sign
      aria-hidden
      className={cn(
        "size-4 shrink-0",
        failed ? "text-bad" : action.status === "done" ? "text-ok" : "text-muted-foreground",
      )}
    />
  );
  const back = action.status === "done" && about ? actOf(action)?.undo : undefined;
  const undo = back && onSay && (
    <Button
      type="button"
      variant="outline"
      data-pane-action
      className="mb-1 ml-6 w-fit"
      onClick={() => onSay(t(back, { what: about ?? "" }))}
    >
      <Undo2 aria-hidden />
      {t("chat.act.undo", { name })}
    </Button>
  );
  if (values.length === 0)
    return (
      <div className="flex min-h-11 items-center gap-2">
        {sign}
        {line}
      </div>
    );
  const told = (
    <details className="group/outcome">
      <summary className="flex min-h-11 cursor-pointer list-none items-center gap-2 rounded hover:text-foreground [&::-webkit-details-marker]:hidden">
        {sign}
        {line}
        <ChevronRight
          aria-hidden
          className="size-3.5 shrink-0 text-muted-foreground group-open/outcome:rotate-90 motion-safe:transition-transform"
        />
      </summary>
      <div className="pb-2 pl-6">
        <Values values={values} />
      </div>
    </details>
  );
  return (
    <div data-outcome="">
      {told}
      {undo}
    </div>
  );
}

type ActionsProps = {
  sessionId: string;
  name?: string;
  look?: HeinzelLook;
  /** Whatever may have brought a new card: they are read again when it changes. */
  refresh: unknown;
  /** What came of the last press stands until this changes; in a chat that is when the conversation goes on. */
  until?: unknown;
  /** Puts the beginning of a message into the field. */
  onTell?: (words: string) => void;
  /** Sends a message; none while no message can be sent. */
  onSay?: (words: string) => void;
};

export function HeinzelActions({ sessionId, name, look, refresh, until = refresh, onTell, onSay }: ActionsProps) {
  const client = useQueryClient();
  const place = useThere(sessionId)?.workspace;
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  // The text the person asked to be written anew: the one that takes its place gets the focus.
  const amended = useRef("");
  const [last, setLast] = useState<{ action: SchemaChatAction; chat: string; press: Press; until: unknown } | null>(
    null,
  );
  const decided = last && last.until === until ? last : null;
  const chats = useQuery(readActions(sessionId, refresh));
  const lapsed = (chats.data ?? []).flatMap((chat) => (chat.actions ?? []).filter((action) => action.lapsed));
  // One that ended keeps its place among those that still wait; one nobody knows the end of asks on a card of its own.
  const ended = decided && !unsure(decided.action) ? decided : null;
  const isEnded = (chat: string, action: string) => ended?.chat === chat && ended.action.id === action;
  const shown = (chats.data ?? []).flatMap((chat) =>
    inPlace(chat.actions ?? [])
      .filter((action) => waits(action) || runs(action) || isEnded(chat.id, action.id))
      .map((action) => ({ chat, action })),
  );
  const steady = useSteadyCards(
    shown
      .filter(({ chat, action }) => !isEnded(chat.id, action.id))
      .map(({ chat, action }) => cardKey(chat.id, action)),
  );
  // While it is read again these words stay: gone for a moment, they would move the cards under a finger.
  if (chats.isError || (chats.errorUpdateCount > 0 && !chats.data))
    return <p role="alert">{t("durable.heinzelActionsUnavailable")}</p>;
  if (shown.length === 0 && lapsed.length === 0 && !ended) return null;
  return (
    <section aria-label={t("durable.heinzelActionsTitle")} className="space-y-2 text-sm">
      {error && (
        <p role="alert" className="[overflow-wrap:anywhere]">
          {error}
        </p>
      )}
      {ended && !shown.some(({ chat, action }) => isEnded(chat.id, action.id)) && (
        <Outcome action={ended.action} press={ended.press} name={name} onSay={onSay} />
      )}
      {lapsed.map((action) => (
        <p key={`${action.proposed}-${action.id}`} className="text-muted-foreground [overflow-wrap:anywhere]">
          {t("durable.heinzelActionLapsed", { does: action.does || t("durable.heinzelActionThis") })}
        </p>
      ))}
      <ol className="space-y-2" {...steady}>
        {shown.map(({ chat, action }) => {
          if (ended && isEnded(chat.id, action.id))
            return (
              <li key={`${chat.id}-${action.id}`}>
                <Outcome action={ended.action} press={ended.press} name={name} onSay={onSay} />
              </li>
            );
          const decide = (press: Press) => {
            if (busy) return;
            void (async () => {
              setBusy(true);
              setError("");
              setLast(null);
              try {
                const card = { session: chat.id, action: action.id };
                const seen = { ...card, seen: action.shown || undefined }; // a card that changed meanwhile is not pressed
                const updated = await result(
                  press === "decline"
                    ? api.POST("/system/runner/chat/decline", { params: { query: card } })
                    : press === "look"
                      ? api.POST("/system/runner/chat/recover", { params: { query: card } })
                      : api.POST("/system/runner/chat/confirm", {
                          params: { query: press === "again" ? { ...seen, again: true } : seen },
                        }),
                );
                const recorded = updated.actions?.find((item) => item.id === action.id);
                if (
                  updated.id !== chat.id ||
                  recorded?.module !== action.module ||
                  recorded.operation !== action.operation ||
                  JSON.stringify(recorded.arguments) !== JSON.stringify(action.arguments)
                )
                  throw new Error("The response did not match the reviewed action.");
                // A read from before the press must not put the card there again.
                await takeInAll<NonNullable<typeof chats.data>>(client, heinzelActionsKey(sessionId), (all) =>
                  all.map((one) => (one.id === updated.id ? updated : one)),
                );
                setLast({ action: recorded, chat: chat.id, press, until });
              } catch (cause) {
                // What hz refuses it says itself; without its word nobody knows what became of the press.
                const refused = cause instanceof ApiError && cause.status === REFUSED;
                setError(refused ? cause.message : t(press === "look" ? "unsure.lookFailed" : "unsure.noWord"));
              } finally {
                setBusy(false);
                void client.invalidateQueries({ queryKey: heinzelActionsKey(sessionId) });
                // What the press did in the calendar or the files stands below the answer, with its Undo.
                void client.invalidateQueries({ queryKey: keys.heinzel.session(sessionId) });
                void client.invalidateQueries({ queryKey: keys.heinzel.hands(sessionId) });
                void client.invalidateQueries({ queryKey: keys.org.everyWeek });
                void heinzelChanged(client); // a card can change any Heinzel, also when its answer was lost
              }
            })();
          };
          const onDecide = (yes: boolean) => decide(!yes ? "decline" : action.before ? "again" : "approve");
          const card = { action, busy, onDecide, reads: [chats] };
          const key = `${chat.id}-${action.id}`;
          if (runs(action))
            return (
              <li key={key} role="status" className="[overflow-wrap:anywhere]">
                {action.letter
                  ? t("letter.sending", { whom: action.letter.whom.join(", ") })
                  : t("unsure.doing", { does: action.does || t("durable.heinzelActionThis") })}
              </li>
            );
          if (unsure(action))
            return (
              <UnsureCard
                key={`${key}-unsure`}
                action={action}
                look={look}
                busy={busy}
                place={staysThere(action.module) ? place : undefined}
                reads={[chats]}
                pressed={decided?.action.id === action.id}
                onLook={() => decide("look")}
                onAgain={() => decide("again")}
                onLeave={() => decide("decline")}
              />
            );
          return action.letter ? (
            <LetterCard
              key={key}
              {...card}
              letter={action.letter}
              chat={chat.id}
              amended={amended}
              sessionId={sessionId}
              name={name ?? t("chat.yourHeinzel")}
              look={look}
            />
          ) : (
            <ActionCard
              key={key}
              {...card}
              name={name}
              look={look}
              onTell={onTell}
              place={staysThere(action.module) ? place : undefined}
            />
          );
        })}
      </ol>
    </section>
  );
}
