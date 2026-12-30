// The one toggle of a task (ADR 0264): it runs on a schedule or on a trigger, never on both. hz keeps the other side, so
// a press leads back to it. A side it never had is said in the chat, for only its Heinzel makes a rule out of words.
import { CalendarClock, Zap } from "lucide-react";
import { SegmentedControl } from "@/components/ui/segmented";
import { seen } from "@/heinzel/jobs/words";
import { reasonOf } from "@/heinzel/press";
import { t } from "@/i18n";
import { type Side, useRunsOn } from "./queries";
import { useSay } from "./useSay";

const SIDES = [
  { value: "schedule", icon: CalendarClock },
  { value: "trigger", icon: Zap },
] as const;

export function RunsOn({
  sessionId,
  taskId,
  title,
  now,
  other,
}: {
  sessionId: string;
  /** Null for a task that is not there yet. */
  taskId: string | null;
  title: string;
  now: Side;
  /** Whether hz knows its other side. */
  other: boolean;
}) {
  const turn = useRunsOn(sessionId, taskId ?? "");
  const say = useSay(sessionId);
  const pick = (side: Side) => {
    if (side === now || turn.isPending) return;
    if (other) turn.mutate(side);
    else say(side, taskId === null ? null : title);
  };
  return (
    <div className="flex w-full max-w-sm flex-col gap-1">
      <SegmentedControl
        legend={t("rule.runs")}
        segments={SIDES.map(({ value, icon }) => ({ value, icon, label: t(`rule.${value}`) }))}
        value={now}
        onSelect={pick}
        busy={turn.isPending ? turn.variables : null}
      />
      <p className="text-xs text-muted-foreground">
        {t(other ? "rule.kept" : now === "trigger" ? "rule.saySchedule" : "rule.sayTrigger")}
      </p>
      {turn.data?.says && <p role="status">{seen(turn.data.says)}</p>}
      {turn.isError && <p role="alert">{reasonOf(turn.error)}</p>}
    </div>
  );
}
