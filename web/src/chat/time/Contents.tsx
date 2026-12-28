// The sections of one month as a list, the newest first: one press goes there, a pencil gives one another name.
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Pencil } from "lucide-react";
import { useLayoutEffect, useRef, useState } from "react";
import { api } from "@/api/client";
import { keys } from "@/api/keys";
import type { SchemaChatSection } from "@/api/schema";
import { result } from "@/chat/sessionQuery";
import { Button } from "@/components/ui/button";
import { t } from "@/i18n";
import { dayHeading, dayOf, timeOfDay } from "@/lib/dayTime";
import { cn } from "@/lib/utils";
import { nameOf } from "./words";

/** As long as a heading may be (`_chat_headings.py`). */
const LONGEST = 60;

function Rename({
  section,
  sessionId,
  zone,
  onDone,
}: {
  section: SchemaChatSection;
  sessionId: string;
  zone: string;
  onDone: () => void;
}) {
  const client = useQueryClient();
  const [title, setTitle] = useState(section.title);
  const field = useRef<HTMLInputElement>(null);
  useLayoutEffect(() => field.current?.select(), []);
  const save = useMutation({
    mutationFn: () =>
      result(
        api.POST("/heinzel/chat-heading", {
          body: { session_id: sessionId, place: section.place, title: title.trim(), zone },
        }),
      ),
    onSuccess: async () => {
      await client.invalidateQueries({ queryKey: keys.heinzel.chatTimesOf(sessionId) });
      onDone();
    },
  });
  return (
    <form
      className="space-y-1 p-1"
      onSubmit={(event) => {
        event.preventDefault();
        if (title.trim() === section.title) onDone();
        else save.mutate();
      }}
    >
      <input
        ref={field}
        aria-label={t("chatTime.rename.field")}
        placeholder={section.first}
        maxLength={LONGEST}
        value={title}
        disabled={save.isPending}
        onChange={(event) => setTitle(event.target.value)}
        onKeyDown={(event) => {
          if (event.key !== "Escape") return;
          event.stopPropagation();
          event.preventDefault();
          onDone();
        }}
        className="block min-h-11 w-full min-w-0 rounded-lg border bg-background px-3 text-base sm:text-sm"
      />
      {save.isError && (
        <p role="alert" className="px-1 text-xs">
          {t("chatTime.rename.failed")}
        </p>
      )}
      <span className="flex gap-2">
        <Button type="submit" size="sm" className="min-h-11" disabled={save.isPending}>
          {t("chatTime.rename.save")}
        </Button>
        <Button type="button" size="sm" variant="ghost" className="min-h-11" onClick={onDone}>
          {t("chatTime.rename.cancel")}
        </Button>
      </span>
    </form>
  );
}

export function Contents({
  sections,
  sessionId,
  now,
  zone,
  here,
  onGo,
}: {
  /** Each with its number in the whole talk. */
  sections: readonly { section: SchemaChatSection; index: number }[];
  sessionId: string;
  now: Date;
  zone: string;
  /** The number of the one that is being read. */
  here: number;
  onGo: (index: number) => void;
}) {
  const [renames, setRenames] = useState<number | null>(null);
  const pencil = useRef<HTMLButtonElement | null>(null);
  const current = useRef<HTMLLIElement>(null);
  // Opened, it shows where one is, without moving the sheet around it.
  useLayoutEffect(() => {
    const box = current.current?.closest<HTMLElement>("[data-contents]");
    if (box && current.current) box.scrollTop = current.current.offsetTop - box.offsetTop - box.clientHeight / 3;
  }, []);
  const done = () => {
    setRenames(null);
    requestAnimationFrame(() => pencil.current?.focus());
  };
  let day = "";
  return (
    <ol>
      {sections.map(({ section, index }) => {
        const own = dayOf(section.at, zone);
        const begins = own !== day;
        day = own;
        return (
          <li key={section.place} ref={index === here ? current : undefined}>
            {begins && (
              <p className="px-2 pt-2 pb-1 text-xs font-medium text-muted-foreground">
                {dayHeading(section.at, now, zone)}
              </p>
            )}
            {renames === index ? (
              <Rename section={section} sessionId={sessionId} zone={zone} onDone={done} />
            ) : (
              <div
                className={cn(
                  "group/entry flex items-center rounded-lg hover:bg-accent",
                  index === here && "bg-accent",
                )}
              >
                <Button
                  type="button"
                  variant="ghost"
                  aria-current={index === here ? "location" : undefined}
                  onClick={() => onGo(index)}
                  className="h-auto min-h-11 min-w-0 flex-1 justify-start gap-3 px-2 text-left font-normal hover:bg-transparent focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
                >
                  <time dateTime={section.at} className="shrink-0 text-xs text-muted-foreground tabular-nums">
                    {timeOfDay(section.at, zone)}
                  </time>
                  <span className={cn("min-w-0 truncate", section.kind === "runs" && "text-muted-foreground")}>
                    {nameOf(section)}
                  </span>
                </Button>
                {section.kind === "talk" && (
                  <Button
                    type="button"
                    variant="ghost"
                    size="icon"
                    className="size-11 shrink-0 text-icon pointer-fine:opacity-0 pointer-fine:group-hover/entry:opacity-100 pointer-fine:focus-visible:opacity-100"
                    aria-label={t("chatTime.rename", { name: nameOf(section) })}
                    title={t("chatTime.rename", { name: nameOf(section) })}
                    onClick={(event) => {
                      pencil.current = event.currentTarget;
                      setRenames(index);
                    }}
                  >
                    <Pencil aria-hidden className="size-4" />
                  </Button>
                )}
              </div>
            )}
          </li>
        );
      })}
    </ol>
  );
}
