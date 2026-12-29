// What stands below what it does by itself, one plain sentence each: what it may look at, its skills, what it may alert to, its
// AI, who pays for that, its history, and retiring it. A press opens what can be changed about it.
import { Archive, BellRing, Brain, Coins, Eye, History, ScrollText } from "lucide-react";
import { useEffect, useReducer, useRef } from "react";
import { AlertRights } from "@/alerts/AlertRights";
import { useAlertRights } from "@/alerts/queries";
import { useAiAccess, useDataRights, useHeinzelLevel } from "@/api/queries";
import type { components } from "@/api/schema";
import { useGivenFolders } from "@/heinzel/folders/folders";
import { GivenFolders } from "@/heinzel/folders/GivenFolders";
import { aiOf, IntelligenceSection } from "@/heinzel/IntelligenceSection";
import { AccessSection } from "@/heinzel/jobs/AccessSection";
import { accessWords } from "@/heinzel/jobs/access";
import { ChangesSection } from "@/heinzel/jobs/ChangesSection";
import { type HeinzelChange, useHeinzelChanges } from "@/heinzel/jobs/changes";
import { useChosenAi } from "@/heinzel/jobs/thisHz";
import type { HeinzelJobs } from "@/heinzel/jobs/types";
import { momentWords, together } from "@/heinzel/jobs/when";
import { seen } from "@/heinzel/jobs/words";
import { HeinzelSkills } from "@/heinzel/skills/HeinzelSkills";
import { useSkillsOf } from "@/heinzel/skills/queries";
import { t } from "@/i18n";
import { zoneTime } from "@/lib/zoneTime";
import { LifecycleSection } from "../../features/runtime/LifecycleSection";
import { CostSection, useMonthWords } from "./CostSection";
import { Line } from "./Line";

type Snapshot = components["schemas"]["SessionSnapshot"];

const LIST =
  "flex flex-col divide-y divide-border overflow-hidden rounded-xl border border-border bg-card text-sm sm:text-base";

/** Draws again when the first of these moments has passed. */
function useAgainAt(moments: readonly string[]) {
  const [, again] = useReducer((count: number) => count + 1, 0);
  const next = moments.length > 0 ? Math.min(...moments.map((one) => Date.parse(one))) : null;
  useEffect(() => {
    if (next === null) return;
    const timer = setTimeout(again, Math.max(0, next - Date.now()) + 50);
    return () => clearTimeout(timer);
  }, [next]);
}

/** What it may look at, and what it may change too, said as one sentence. */
export function useSeesWords(sessionId: string, name: string, jobs: HeinzelJobs | undefined): string {
  const { allowed: always = [], hours = [] } = useDataRights(sessionId).data ?? {};
  // A yes for an hour counts while it runs; at its end the sentence is read again.
  const running = hours.filter(({ until }) => Date.parse(until) > Date.now());
  useAgainAt(running.map(({ until }) => until));
  // What was given in the chat; one that is closed now says why where it stands.
  const given = useGivenFolders(sessionId).filter(({ why }) => !why);
  const folders = together(given.filter(({ change }) => change).map((one) => t("page.sees.name", { name: one.name })));
  const looks = given.filter(({ change }) => !change).map((one) => t("page.sees.given", { name: one.name }));
  const sentence = (seen: string[]): string | null => {
    const kinds = together([...seen, ...looks]);
    if (folders) return t(kinds ? "page.sees.andChange" : "page.sees.change", { name, kinds, folders });
    return kinds ? t("page.sees.some", { name, kinds }) : null;
  };
  const may = jobs?.access.may ?? [];
  const reads = may.flatMap((one) => (one.kind === "read" ? [one.data] : []));
  const known = [...new Set([...reads, ...always.map(({ kind }) => kind)])];
  const kinds = [
    ...known.map((kind) => t(`jobs.may.kind.${kind}`)),
    ...running
      .filter(({ kind }) => !known.includes(kind))
      .map(({ kind, until }) =>
        t("page.sees.hour", { kind: t(`jobs.may.kind.${kind}`), time: zoneTime(new Date(until), jobs?.zone) }),
      ),
  ];
  const [folder] = may.filter(({ kind }) => kind !== "read");
  if (folder) return [accessWords(folder, jobs?.home), sentence(kinds)].filter(Boolean).join(" · ");
  return sentence(kinds) ?? t("page.sees.nothing", { name });
}

/** Which AI it thinks with, and who pays for that: the subscription, or what it cost this month. Null while hz has not said. */
function useAiWords(sessionId: string, name: string): { thinks: string | null; pays: string | null } {
  const [level, access] = [useHeinzelLevel(sessionId), useAiAccess()];
  const ai = aiOf(level.data, access.data);
  const none = level.isPending || access.isPending ? null : t("page.thinks.none", { name });
  const chosen = useChosenAi();
  const billing = ai && chosen?.access === ai.access ? chosen.billing : null;
  return {
    thinks: ai ? t("page.thinks", { name, ai: ai.name }) : none,
    pays: useMonthWords(sessionId, name, billing, ai?.name ?? ""),
  };
}

/** What it was set up with counts as its history too: hz records only what changed since. */
function historyWords(changes: readonly HeinzelChange[], jobs: HeinzelJobs | undefined): string {
  const [last] = changes;
  const [first, ...more] = jobs?.jobs ?? [];
  if (!last) {
    if (!first) return t("page.changed.never");
    return t(more.length > 0 ? "page.changed.bornMore" : "page.changed.born", {
      title: first.job.title,
      count: more.length,
    });
  }
  const when = momentWords(last.at, jobs?.zone);
  if (last.kind === "made" && last.title) return t("page.changed.made", { title: last.title, when });
  return t(changes.length === 1 ? "page.changed.once" : "page.changed.times", { count: changes.length, when });
}

/** The skills that are on for it; no line before there is a skill at all. */
function SkillsLine({ sessionId, name }: { sessionId: string; name: string }) {
  const skills = useSkillsOf(sessionId);
  if (skills.length === 0) return null;
  const [first, ...more] = skills.filter(({ on }) => on);
  const says = !first
    ? t("skills.of.off", { name })
    : more.length > 0
      ? t("skills.of.more", { name, count: more.length + 1 })
      : t("skills.of.one", { name, skill: seen(first.skill.title) });
  return (
    <Line sign={<ScrollText aria-hidden />} says={says}>
      <HeinzelSkills sessionId={sessionId} name={name} />
    </Line>
  );
}

/** What it may bring up on the screen at once: no line before anything was allowed, and it stays when all is taken back. */
function AlertsLine({ sessionId, name }: { sessionId: string; name: string }) {
  const rights = useAlertRights(sessionId).data?.rights ?? [];
  const had = useRef(false);
  had.current ||= rights.length > 0;
  if (!had.current) return null;
  const [first, ...more] = rights;
  const says = !first
    ? t("alerts.says.none", { name })
    : more.length > 0
      ? t("alerts.says.more", { name, count: rights.length })
      : t("alerts.says.one", { name, what: seen(first.what) });
  return (
    <Line sign={<BellRing aria-hidden />} says={says}>
      <AlertRights sessionId={sessionId} name={name} />
    </Line>
  );
}

/** Each says in one line how it is; what can be changed about it, and what else there is to know, is a press away. */
export function Lines({ snapshot, jobs }: { snapshot: Snapshot; jobs: HeinzelJobs | undefined }) {
  const { session_id: sessionId, name, state, schedule } = snapshot;
  const sees = useSeesWords(sessionId, name, jobs);
  const { thinks, pays } = useAiWords(sessionId, name);
  const changes = useHeinzelChanges(sessionId, true).data?.changes;
  const ends =
    state === "paused" ? "page.retire.or.resume" : schedule?.status === "active" ? "page.retire.or.pause" : null;
  return (
    <ul className={LIST}>
      <Line sign={<Eye aria-hidden />} says={sees}>
        <div className="flex flex-col gap-4">
          <AccessSection sessionId={sessionId} name={name} retired={false} bare />
          <GivenFolders sessionId={sessionId} name={name} />
        </div>
      </Line>
      <SkillsLine sessionId={sessionId} name={name} />
      <AlertsLine sessionId={sessionId} name={name} />
      {thinks && (
        <Line sign={<Brain aria-hidden />} says={thinks}>
          <IntelligenceSection sessionId={sessionId} />
        </Line>
      )}
      {pays && (
        <Line sign={<Coins aria-hidden />} says={pays}>
          <CostSection sessionId={sessionId} name={name} />
        </Line>
      )}
      {changes && (
        <Line sign={<History aria-hidden />} says={historyWords(changes, jobs)}>
          {changes.length > 0 && (
            <ChangesSection sessionId={sessionId} name={name} revision={snapshot.profile_revision} bare />
          )}
        </Line>
      )}
      {/* Resuming a paused one is in here, so it stands open then. */}
      <Line
        sign={<Archive aria-hidden />}
        says={ends ? t(ends, { name }) : t("page.retire.says", { name })}
        opened={state === "paused"}
      >
        <LifecycleSection snapshot={snapshot} />
      </Line>
    </ul>
  );
}
