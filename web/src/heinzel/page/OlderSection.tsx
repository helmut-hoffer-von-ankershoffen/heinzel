// Terms and a schedule from before a Heinzel had jobs (ADR 0049): shown only for a Heinzel that still has one
// of them, and closed until somebody opens it.
import { useId } from "react";
import type { components } from "@/api/schema";
import { t } from "@/i18n";
import { MissionSection, useAgentProposal } from "./MissionSection";
import { ScheduleSection } from "./ScheduleSection";

type Snapshot = components["schemas"]["SessionSnapshot"];

export function OlderSection({ snapshot }: { snapshot: Snapshot }) {
  const heading = useId();
  const proposal = useAgentProposal(snapshot.session_id).data;
  const terms = !!snapshot.contract_version || !!snapshot.contracts?.length || !!proposal;
  if (!terms && !snapshot.schedule) return null;
  return (
    <section aria-labelledby={heading}>
      <details>
        <summary className="cursor-pointer py-1">
          <h2 id={heading} className="inline text-base font-semibold">
            {t("page.older")}
          </h2>
        </summary>
        <div className="flex flex-col gap-3 pt-3">
          <p className="text-sm text-muted-foreground">{t("page.olderHelp", { name: snapshot.name })}</p>
          <div className="flex flex-col gap-6 border-l-2 border-border pl-3">
            {terms && <MissionSection snapshot={snapshot} />}
            {snapshot.schedule && <ScheduleSection schedule={snapshot.schedule} />}
          </div>
        </div>
      </details>
    </section>
  );
}
