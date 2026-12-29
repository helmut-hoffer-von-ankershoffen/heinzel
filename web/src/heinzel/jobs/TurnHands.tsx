// Below an answer in the chat: what it did in its person's calendar and files in that turn, each with its Undo
// (ADR 0248).
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Undo2 } from "lucide-react";
import { useId, useRef } from "react";
import { api, unwrap } from "@/api/client";
import { keys } from "@/api/keys";
import type { components } from "@/api/schema";
import { httpsOnly } from "@/calendar/meetings";
import { RowLink } from "@/components/Prose";
import { Button } from "@/components/ui/button";
import { reasonOf } from "@/heinzel/press";
import { t } from "@/i18n";
import { HEARTBEAT } from "@/lib/refreshFeedback";
import type { Full } from "./types";
import { seen } from "./words";

type Hands = Full<components["schemas"]["Hands"]>;
type Hand = Hands["hands"][number];

const useHands = (sessionId: string) =>
  useQuery({
    queryKey: keys.heinzel.hands(sessionId),
    queryFn: async () =>
      (await unwrap(api.GET("/heinzel/hands", { params: { query: { session_id: sessionId } } }))) as Hands,
    retry: false,
    // The list the chat has may be from before this very answer.
    refetchOnMount: "always",
    meta: HEARTBEAT,
  });

function UndoHand({ sessionId, hand, several }: { sessionId: string; hand: Hand; several: boolean }) {
  const client = useQueryClient();
  const done = useRef<HTMLParagraphElement>(null);
  const says = useId();
  const link = httpsOnly(hand.url);
  const undo = useMutation({
    mutationFn: async () => {
      const body = { session_id: sessionId, hand_id: hand.hand_id };
      return (await unwrap(api.POST("/heinzel/hand-undo", { body }))) as Hands;
    },
    onSuccess: async (now) => {
      await client.cancelQueries({ queryKey: keys.heinzel.hands(sessionId) });
      client.setQueryData(keys.heinzel.hands(sessionId), now);
      void client.invalidateQueries({ queryKey: keys.org.everyWeek });
      // The button goes away: the keyboard stays where it was.
      requestAnimationFrame(() => done.current?.focus());
    },
    onError: () => client.invalidateQueries({ queryKey: keys.heinzel.hands(sessionId) }),
  });
  return (
    <li className="flex min-w-0 flex-col gap-1">
      {(several || !hand.said) && (
        <p className="text-xs text-muted-foreground [overflow-wrap:anywhere]">
          {seen(hand.line)}{" "}
          {link && hand.state === "done" && (
            <RowLink href={link} label={t("changes.openLabel", { line: seen(hand.line) })}>
              {t("changes.open")}
            </RowLink>
          )}
        </p>
      )}
      {hand.state === "undone" ? (
        <p ref={done} role="status" tabIndex={-1} className="text-xs text-muted-foreground outline-none">
          {t("changes.undone")}
        </p>
      ) : (
        <Button
          type="button"
          data-pane-action
          className="self-start"
          disabled={undo.isPending}
          aria-label={t("changes.undoLabel", { line: seen(hand.line) })}
          aria-describedby={hand.undo ? says : undefined}
          onClick={() => undo.mutate()}
        >
          <Undo2 aria-hidden />
          {t(undo.isPending ? "changes.undoing" : "changes.undo")}
        </Button>
      )}
      {hand.state === "done" && hand.undo && (
        <p id={says} className="text-xs text-muted-foreground">
          {hand.undo}
        </p>
      )}
      {undo.isError && (
        <p role="alert" className="text-sm">
          {t("changes.failed", { reason: reasonOf(undo.error) })}
        </p>
      )}
    </li>
  );
}

export function TurnHands({ sessionId, turnId }: { sessionId: string; turnId: string }) {
  const hands = useHands(sessionId).data?.hands.filter(
    (one) => one.turn === turnId && (one.state === "done" || one.state === "undone"),
  );
  if (!hands?.length) return null;
  return (
    <ul className="flex flex-col gap-1">
      {hands.toReversed().map((hand) => (
        <UndoHand key={hand.hand_id} sessionId={sessionId} hand={hand} several={hands.length > 1} />
      ))}
    </ul>
  );
}
