// What a Heinzel's jobs may use in one day (ADR 0203): the choice, and, when they have used it up, what that means with
// the one press that lets them go on today.
import { Play } from "lucide-react";
import { useId } from "react";
import { StableSelect } from "@/components/StableInput";
import { Button } from "@/components/ui/button";
import { reasonOf } from "@/heinzel/press";
import { t } from "@/i18n";
import { money } from "@/lib/cost";
import { useDayLimit } from "./queries";
import type { HeinzelJobs } from "./types";

const CHOICES = [0.5, 1, 2, 5];
/** hz's own word for no limit. */
const NONE = "none";

/** A limit; what was used of it says `money`. */
export const dollars = (usd: number) => `$${usd.toFixed(2)}`;

/** The jobs wait for tomorrow: why, and the press that lets them go on, for as much once more. */
export function HeldUntilTomorrow({ sessionId, jobs: { limit } }: { sessionId: string; jobs: HeinzelJobs }) {
  const change = useDayLimit(sessionId);
  if (!limit.until || limit.usd === null) return null;
  return (
    <div className="flex flex-col gap-2 rounded-lg border border-warn p-3 text-sm">
      <p>{t("jobs.held", { used: money(limit.used_usd), limit: dollars(limit.usd) })}</p>
      <Button
        type="button"
        data-pane-action
        className="self-start"
        disabled={change.isPending}
        onClick={() => change.mutate("go-on")}
      >
        <Play aria-hidden />
        {t("jobs.held.goOn")}
      </Button>
      {change.isError && <p role="alert">{t("jobs.limit.failed", { reason: reasonOf(change.error) })}</p>}
    </div>
  );
}

/** How much a day; an amount that somebody typed at a terminal stays as a choice of its own. */
export function LimitChoice({ sessionId, jobs: { limit } }: { sessionId: string; jobs: HeinzelJobs }) {
  const id = useId();
  const change = useDayLimit(sessionId);
  const own = limit.usd !== null && !CHOICES.includes(limit.usd) ? [limit.usd] : [];
  return (
    <div className="flex flex-col items-start gap-1">
      <label htmlFor={id} className="text-xs font-medium text-muted-foreground">
        {t("jobs.limit")}
      </label>
      <StableSelect
        id={id}
        value={String(limit.usd ?? NONE)}
        onValue={(usd) => change.mutate({ usd })}
        className="min-h-11 rounded-lg border border-border bg-input px-3 py-2 text-sm"
      >
        {[...own, ...CHOICES].map((usd) => (
          <option key={usd} value={String(usd)}>
            {t("jobs.limit.upTo", { usd: dollars(usd) })}
          </option>
        ))}
        <option value={NONE}>{t("jobs.limit.none")}</option>
      </StableSelect>
      <p className="text-xs text-muted-foreground">{t(limit.unpriced ? "jobs.limit.unpriced" : "jobs.limit.means")}</p>
      {limit.went_on > 0 && !limit.until && limit.usd !== null && (
        <p className="text-xs text-muted-foreground">{t("jobs.limit.wentOn", { used: money(limit.used_usd) })}</p>
      )}
      {change.isError && (
        <p role="alert" className="text-sm">
          {t("jobs.limit.failed", { reason: reasonOf(change.error) })}
        </p>
      )}
    </div>
  );
}
