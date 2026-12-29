// What a job runs on, by name (ADR 0256): the model, its version and the effort, as hz says them. When it is something
// else than before or than was chosen, the reason stands below.
import { t } from "@/i18n";
import type { JobView } from "./types";
import { seen } from "./words";

export type JobRunsOn = NonNullable<JobView["runs_on"]>;

export function RunsOnLine({ on, whole = false }: { on: JobRunsOn /** Also why it was chosen. */; whole?: boolean }) {
  return (
    <>
      <p className="[overflow-wrap:anywhere]">{t("page.self.runsOn", { model: on.words })}</p>
      {on.instead && <p className="text-warn [overflow-wrap:anywhere]">{on.instead}</p>}
      {whole && on.instead && on.chosen && <p>{t("page.self.runsOn.chosen", { model: on.chosen })}</p>}
      {whole && on.why && (
        <p className="text-foreground/80 [overflow-wrap:anywhere]">
          {t("page.self.runsOn.why", { why: seen(on.why) })}
        </p>
      )}
      {whole && on.problem && <p className="text-warn [overflow-wrap:anywhere]">{on.problem}</p>}
    </>
  );
}
