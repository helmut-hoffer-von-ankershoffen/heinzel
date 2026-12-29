// What stands for the older part of a talk: hz's lines, and the ones the person added because they were missing.
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { type FormEvent, useId, useState } from "react";
import { api, unwrap } from "@/api/client";
import { keys } from "@/api/keys";
import { Button } from "@/components/ui/button";
import { t } from "@/i18n";
import { dayHeading } from "@/lib/dayTime";
import { NotYet } from "./Block";
import { ADDED, ADDED_LETTERS, summaryLines } from "./room";
import { useUnsaved } from "./unsaved";

/** "Yesterday", or "Monday 21 December – Yesterday": the days a summary covers. */
function daysOf(since: string, until: string): string {
  const first = dayHeading(`${since}T12:00:00`); // noon is the same day in every zone near the reader's
  return since === until ? first : t("room.summary.days", { since: first, until: dayHeading(`${until}T12:00:00`) });
}

type Props = { sessionId: string; name: string; at: string | null };

export function Summary({ sessionId, name, at }: Readonly<Props>) {
  const client = useQueryClient();
  const field = useId();
  const [line, setLine] = useState("");
  useUnsaved(line.trim() !== "");
  const read = useQuery({
    queryKey: keys.heinzel.room.summary(sessionId, at),
    queryFn: () => unwrap(api.GET("/heinzel/chat-summary", { params: { query: { session_id: sessionId } } })),
    retry: false,
  });
  const change = useMutation({
    mutationFn: (what: { text: string } | { line_id: string }) =>
      "text" in what
        ? unwrap(api.POST("/heinzel/add-to-summary", { body: { session_id: sessionId, ...what } }))
        : unwrap(api.POST("/heinzel/take-out-of-summary", { body: { session_id: sessionId, ...what } })),
    onSuccess: (kept, what) => {
      client.setQueryData(keys.heinzel.room.summary(sessionId, at), kept);
      if ("text" in what) setLine("");
    },
  });
  const kept = read.data;
  if (!kept) return <NotYet read={read} failed={t("room.summary.unread")} />;
  const words = line.trim();
  const add = (event: FormEvent) => {
    event.preventDefault();
    if (words) change.mutate({ text: words });
  };
  return (
    <div className="flex flex-col gap-3 rounded-lg bg-muted p-3 text-sm">
      {kept.since && kept.until && <p className="text-xs text-muted-foreground">{daysOf(kept.since, kept.until)}</p>}
      <ul className="flex max-h-60 list-disc flex-col gap-1 overflow-y-auto pl-4 [overflow-wrap:anywhere]">
        {summaryLines(kept.text).map((text) => (
          <li key={text}>{text}</li>
        ))}
      </ul>
      {kept.incomplete && <p className="text-xs text-muted-foreground">{t("room.summary.incomplete")}</p>}
      {kept.added.length > 0 && (
        <section aria-label={t("room.summary.added")} className="flex flex-col">
          <h5 className="text-xs text-muted-foreground">{t("room.summary.added")}</h5>
          <ul>
            {kept.added.map(({ id, text }) => (
              <li key={id} className="flex min-h-11 items-center gap-2">
                <span className="min-w-0 flex-1 [overflow-wrap:anywhere]">{text}</span>
                <Button
                  type="button"
                  data-pane-action
                  variant="ghost"
                  size="sm"
                  disabled={change.isPending}
                  aria-label={t("room.can.on", { action: t("room.can.takeOut"), name: text })}
                  onClick={() => change.mutate({ line_id: id })}
                >
                  {t("room.can.takeOut")}
                </Button>
              </li>
            ))}
          </ul>
        </section>
      )}
      {kept.added.length < ADDED && (
        <form onSubmit={add} className="flex flex-col gap-1.5">
          <label htmlFor={field}>{t("room.summary.missing", { name })}</label>
          <div className="flex items-center gap-2">
            <input
              id={field}
              value={line}
              maxLength={ADDED_LETTERS}
              onChange={(event) => setLine(event.target.value)}
              className="h-9 min-w-0 flex-1 rounded-lg border border-border bg-input px-3 text-ui pointer-coarse:h-11"
            />
            <Button type="submit" data-pane-action size="sm" disabled={!words || change.isPending}>
              {t("room.summary.add")}
            </Button>
          </div>
        </form>
      )}
      {change.isError && <p role="alert">{change.error.message}</p>}
    </div>
  );
}
