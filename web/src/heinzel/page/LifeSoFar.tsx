// When a Heinzel was made and where it lives, in one line at the top of its page, and what it has lived through since, folded.
import { MessageSquare, Milestone } from "lucide-react";
import { Button } from "@/components/ui/button";
import { seen } from "@/heinzel/jobs/words";
import { type LifeEntry, spanWords, useHome, useLife, useOpenChatAt } from "@/heinzel/life";
import { t } from "@/i18n";
import { dayOf } from "@/lib/dayTime";
import { cn } from "@/lib/utils";
import { Line } from "./Line";

/** "Born on 3 November, made by Nele. Lives on Mac mini in Larch." What hz doesn't know is left out. */
export function BornAndHome({ sessionId }: { sessionId: string }) {
  const life = useLife(sessionId).data;
  const home = useHome(sessionId).data;
  const today = dayOf(new Date());
  const says: string[] = [];
  const born = life?.made_at ? dayOf(life.made_at) : null;
  if (born) {
    const day = spanWords({ first: born, kind: "born" }, today);
    const by = life?.made_by && (seen(life.made_by.name) || t("page.born.other"));
    says.push(by ? t("page.born.by", { day, by }) : t("page.born", { day }));
  }
  if (home?.computer) {
    const computer = seen(home.computer);
    const place = home.town ? t("page.home.town", { computer, town: seen(home.town) }) : computer;
    const moved = home.since ? dayOf(home.since) : born;
    says.push(
      moved && born && moved !== born
        ? t("page.home.since", { place, day: spanWords({ first: moved, kind: "day" }, today) })
        : t("page.home", { place }),
    );
  }
  if (says.length === 0) return null;
  return <p className="text-sm text-foreground/80 [overflow-wrap:anywhere] sm:text-base">{says.join(" ")}</p>;
}

function Entry({ entry, today, onOpen }: { entry: LifeEntry; today: string; onOpen: (cursor: string) => void }) {
  const { cursor } = entry;
  const when = spanWords(entry, today);
  return (
    <li className="flex items-center gap-3 py-2">
      <div className="min-w-0 flex-1 [overflow-wrap:anywhere]">
        <p className="text-foreground/80">{when}</p>
        <p className={cn((entry.kind === "born" || entry.kind === "turn") && "font-medium")}>{seen(entry.text)}</p>
      </div>
      {cursor && (
        <Button
          type="button"
          variant="ghost"
          size="icon"
          className="size-11 shrink-0"
          aria-label={t("page.life.open", { when })}
          title={t("page.life.open", { when })}
          onClick={() => onOpen(cursor)}
        >
          <MessageSquare aria-hidden />
        </Button>
      )}
    </li>
  );
}

/** Its birth alone stands at the top already. */
export function LifeLine({ sessionId, name }: { sessionId: string; name: string }) {
  const entries = useLife(sessionId).data?.entries ?? [];
  const open = useOpenChatAt(sessionId);
  const today = dayOf(new Date());
  if (!entries.some(({ kind }) => kind !== "born")) return null;
  return (
    <ul className="mt-4 overflow-hidden rounded-xl border border-border bg-card text-sm sm:text-base">
      <Line sign={<Milestone aria-hidden />} says={t("page.life", { name })}>
        <ol className="flex flex-col divide-y divide-border">
          {entries.map((entry) => (
            <Entry
              key={`${entry.first}:${entry.kind}:${entry.source}:${entry.text}`}
              entry={entry}
              today={today}
              onOpen={open}
            />
          ))}
        </ol>
      </Line>
    </ul>
  );
}
