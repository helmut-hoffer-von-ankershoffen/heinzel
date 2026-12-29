// How one workspace is, in the same facts its Heinzels hear (ADR 0265): its version beside the one here, whether an
// update waits, the Mac and how it does. What is not known is not shown.
import type { components } from "@/api/schema";
import { format, t } from "@/i18n";

export type WorkspaceFacts = components["schemas"]["WorkspaceFacts"];

const TROUBLE = {
  "disk-low": "workspaces.diskLow",
  "battery-low": "workspaces.batteryLow",
  "service-off": "workspaces.serviceOff",
  busy: "workspaces.busy",
} as const;

function version(facts: WorkspaceFacts, isHere: boolean) {
  const { runs, compared, steps } = facts;
  // One that was never asked is not older for it: nothing is known yet.
  if (!runs) return facts.tells || !facts.at ? null : t("workspaces.older");
  if (isHere || !compared) return runs;
  if (compared === "same") return t("workspaces.versionSame", { version: runs });
  if (!steps) return t(compared === "behind" ? "workspaces.behind" : "workspaces.ahead", { version: runs });
  if (steps === 1) return t(compared === "behind" ? "workspaces.behindOne" : "workspaces.aheadOne", { version: runs });
  return t(compared === "behind" ? "workspaces.behindBy" : "workspaces.aheadBy", { version: runs, count: steps });
}

function update(facts: WorkspaceFacts) {
  if (facts.update === "failed") return t("workspaces.updateFailed");
  if (facts.installed && facts.installed !== facts.runs)
    return t("workspaces.updateRestart", { version: facts.installed });
  if (facts.update === "waits" && facts.newest) return t("workspaces.updateWaits", { version: facts.newest });
  return null;
}

/** Longer than this after its facts it was heard again, but not asked yet (`FRESH` in `_workspace_facts.py`). */
const FRESH = 180_000;

/** `there`: whether it is there now, `heard`: when it last was; the facts may be older, and then say so. */
export function HowItIs({
  facts,
  isHere = false,
  there = true,
  heard = null,
}: Readonly<{ facts: WorkspaceFacts; isHere?: boolean; there?: boolean; heard?: string | null }>) {
  const isOld = Boolean(facts.at && heard && Date.parse(heard) - Date.parse(facts.at) > FRESH);
  const isNow = there && !isOld;
  const memory = facts.memory_gb ? t("workspaces.memory", { count: facts.memory_gb }) : null;
  const system = facts.system ? [facts.system, facts.system_version].filter(Boolean).join(" ") : null;
  // Whoever sleeps is not busy, and of old facts nobody knows.
  const does = facts.troubles
    ?.filter((each) => isNow || each !== "busy")
    .map((each) => t(TROUBLE[each]))
    .join(", ");
  const rows: [string, string | null | undefined][] = [
    [t("workspaces.version"), version(facts, isHere)],
    [t("workspaces.update"), update(facts)],
    [t("workspaces.computer"), [facts.mac, facts.chip, memory, system].filter(Boolean).join(", ")],
    [t("workspaces.does"), facts.troubles && (does || t("workspaces.fine"))],
  ];
  const known = rows.filter(([, said]) => said);
  if (known.length === 0) return null;
  return (
    <>
      <dl className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-1">
        {known.map(([what, said]) => (
          <div key={what} className="contents">
            <dt className="text-muted-foreground">{what}</dt>
            <dd className="break-words">{said}</dd>
          </div>
        ))}
      </dl>
      {!isNow && facts.at && (
        <p className="text-muted-foreground">{t("workspaces.asOf", { when: format.dateTime(facts.at) })}</p>
      )}
    </>
  );
}
