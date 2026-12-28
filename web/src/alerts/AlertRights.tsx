// What a Heinzel may bring up on the person's screen at once, with a sound or without, and "Take it back" on each (ADR 0245): what opens behind
// its line on the Heinzel's page. That line is there only once the person has asked for an alert (`page/Lines.tsx`).
import { BellOff } from "lucide-react";
import { useId, useRef } from "react";
import { Button } from "@/components/ui/button";
import { Switch } from "@/components/ui/switch";
import { reasonOf } from "@/heinzel/jobs/JobAsks";
import { momentWords } from "@/heinzel/jobs/when";
import { seen } from "@/heinzel/jobs/words";
import { t } from "@/i18n";
import { useAlertRights, useAlertSound, useEndAlertRight } from "./queries";

export function AlertRights({ sessionId, name }: { sessionId: string; name: string }) {
  const rights = useAlertRights(sessionId).data?.rights ?? [];
  const end = useEndAlertRight(sessionId);
  const sound = useAlertSound(sessionId);
  const id = useId();
  /** Where the keyboard goes when the pressed one is gone. */
  const top = useRef<HTMLParagraphElement>(null);
  return (
    <div className="flex flex-col gap-1">
      <p ref={top} tabIndex={-1} className="text-sm text-muted-foreground outline-none">
        {t(rights.length ? "alerts.help" : "alerts.none", { name })}
      </p>
      {rights.length > 0 && (
        <ul className="flex flex-col divide-y divide-border">
          {rights.map((right) => (
            <li key={right.right_id} className="flex min-h-11 flex-wrap items-center gap-x-3 gap-y-1 py-2 text-sm">
              <span className="flex min-w-0 flex-1 flex-col [overflow-wrap:anywhere]">
                <span>{seen(right.what)}</span>
                {right.at_night && <span className="text-xs text-muted-foreground">{t("alerts.atNight")}</span>}
                {!right.at_night && right.awake_until && Date.parse(right.awake_until) > Date.now() && (
                  <span className="text-xs text-muted-foreground">
                    {t("alerts.awake", { until: momentWords(right.awake_until, undefined) })}
                  </span>
                )}
              </span>
              <Button
                type="button"
                data-pane-action
                className="shrink-0"
                disabled={end.isPending}
                aria-label={t("alerts.endLabel", { what: seen(right.what) })}
                onClick={() => end.mutate(right.right_id, { onSuccess: () => top.current?.focus() })}
              >
                <BellOff aria-hidden />
                {t("alerts.end")}
              </Button>
              <span className="flex min-h-11 w-full items-center gap-3">
                <Switch
                  labelledBy={`${id}-${right.right_id}`}
                  on={right.with_sound === true}
                  disabled={sound.isPending}
                  onToggle={() => sound.mutate({ right_id: right.right_id, on: !right.with_sound })}
                />
                <span id={`${id}-${right.right_id}`}>
                  {t("alerts.sound")}
                  <span className="sr-only">: {seen(right.what)}</span>
                </span>
              </span>
            </li>
          ))}
        </ul>
      )}
      {(end.isError || sound.isError) && (
        <p role="alert" className="text-sm">
          {reasonOf(end.error ?? sound.error)}
        </p>
      )}
    </div>
  );
}
