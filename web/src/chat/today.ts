// The "Today" strip on Home: what needs you, as cards you can open, ask your default Heinzel about ("Ask <Name>"), or
// dismiss (ADR 0045, 0157). The cards come from the notices of the last day (`hz system notify list`, ADR 0043) and
// from what the app reads anyway: the doctor's report, the daemon's jobs and your profile. A failed run's notice stands
// for its job's card; the doctor's report stands for its notice, because it says what is wrong now.
import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import {
  api,
  type SchemaHealthReport,
  type SchemaJobInfo,
  type SchemaNotice,
  type SchemaNoticeList,
  type SchemaProfile,
  unwrap,
} from "@/api/client";
import { keys } from "@/api/keys";
import { useDoctor, useJobs, useProfile } from "@/api/queries";
import { format, t } from "@/i18n";

export type TodayCard = {
  /** Stable while what it says is the same, so a dismissed card comes back when it changes. */
  id: string;
  tone: "bad" | "warn" | "info";
  title: string;
  detail: string;
  /** The screen that shows it. */
  route: string;
  /** The connector whose sign-in mends it: the card has its button. */
  signIn?: string;
  /** For a notice, what it is about (`failed`, `doctor`, `draft`), so the app doesn't say it twice. */
  kind?: string;
  jobNoticeAt?: string;
};

/** A Doctor finding that isn't in bad tone: setup can still fix it, so it waits behind the open wizard (c2s.4). */
const setupFinding = (card: TodayCard) =>
  card.tone !== "bad" && (card.id.startsWith("doctor:") || card.kind === "doctor");

const KEY = "hz.today.dismissed";

/** One card: the most important finding, who acts and how many more there are; its id names all that fail. */
export function doctorCards(report: SchemaHealthReport | undefined): TodayCard[] {
  // What hz found less than a minute ago may pass by itself, as its own restart after an update does.
  if (!report || report.status === "up" || report.headline?.fresh) return [];
  const failing = Object.entries(report.checks).flatMap(([module, checks]) =>
    checks.filter((check) => check.status !== "up").map((check) => `${module} ${check.name}`),
  );
  // What Heinzel mends by itself is only said, not raised as an alarm. Dismissed, it comes back once that fails.
  const calm = report.status !== "down" && report.headline?.calm === true;
  const more = failing.length - 1;
  const step = report.headline?.next_step;
  const detail =
    step && more > 0
      ? t(more === 1 ? "today.doctor.nextAndOne" : "today.doctor.nextAndMore", { step, count: more })
      : (step ?? report.headline?.detail ?? "");
  return [
    {
      id: `doctor:${calm ? "calm" : report.status}:${failing.join(",")}`,
      tone: calm ? "info" : report.status === "down" ? "bad" : "warn",
      // The doctor chooses and words the first check. An older server may only know the checks themselves.
      title:
        report.headline?.title ??
        (failing.length === 1 ? t("today.doctor.one") : t("today.doctor.many", { count: failing.length })),
      detail,
      route: "/doctor",
      ...(report.headline?.sign_in ? { signIn: report.headline.sign_in } : {}),
    },
  ];
}

/**
 * Whether a check that a doctor notice names is solved by now. The notice itself waits until all it names are up, and is
 * looked at once an hour (ADR 0043); on Today the doctor's own card says at once what is left.
 */
export function outdated(notice: Pick<SchemaNotice, "kind" | "key">, report: SchemaHealthReport | undefined): boolean {
  const [, named] = /^doctor:[a-z]+:(.+)$/.exec(notice.key) ?? [];
  if (!report || notice.kind !== "doctor" || !named) return false;
  // A partial recovery replaces the old group only once all its checks have answered.
  const answers = new Map<string, string>(
    Object.entries(report.checks).flatMap(([module, checks]) =>
      checks.map((check) => [`${module}: ${check.name}`, check.status] as const),
    ),
  );
  const group = named.split("|");
  return group.every((key) => answers.has(key)) && group.some((key) => answers.get(key) === "up");
}

const stoppedDetail = ({ since, reason }: NonNullable<SchemaJobInfo["quarantine"]>): string =>
  since ? t("today.jobStoppedSince", { when: format.dateTime(since), reason }) : reason;

export function jobCards(jobs: SchemaJobInfo[] | undefined): TodayCard[] {
  return (jobs ?? [])
    .filter((job) => job.last_disposition === "failed" || job.problem || job.quarantine)
    .map((job) => ({
      id: `job:${job.job}:${job.quarantine?.since ?? job.last_as_of ?? ""}:${job.problem ?? ""}`,
      tone: "bad" as const,
      title: t(job.quarantine ? "today.jobStopped" : "today.runFailed", { job: job.job }),
      detail: job.quarantine
        ? stoppedDetail(job.quarantine)
        : (job.problem ?? (job.last_as_of ? t("today.lastRun", { when: format.dateTime(job.last_as_of) }) : "")),
      route: "/contracts",
    }));
}

export function profileCards(profile: SchemaProfile | undefined): TodayCard[] {
  if (!profile || profile.complete) return [];
  return [
    {
      id: `profile:${profile.missing.join(",")}`,
      tone: "info",
      title: t("today.profile"),
      detail: t("home.profileMissing", { missing: profile.missing.join(", ") }),
      route: "/profile",
    },
  ];
}

const MINUTE = 60 * 1000;
const DAY = 24 * 60 * MINUTE;
const NOTICES = 5;
const TONE: Record<string, TodayCard["tone"]> = { failed: "bad", doctor: "warn" };

/** The notices of the last day, newest first, at most five. */
export function eventCards(list: SchemaNoticeList | undefined, now = Date.now()): TodayCard[] {
  return (list?.notices ?? [])
    .filter((notice) => now - new Date(notice.at).getTime() < DAY)
    .slice(0, NOTICES)
    .map((notice) => ({
      id: `event:${notice.id}`,
      kind: notice.kind,
      jobNoticeAt: notice.kind === "heinzel" && notice.key.startsWith("heinzel-job:") ? notice.at : undefined,
      // A doctor notice's key says its status: `doctor:<status>:…`.
      tone: notice.kind === "doctor" && notice.key.startsWith("doctor:down:") ? "bad" : (TONE[notice.kind] ?? "info"),
      title: notice.title,
      detail: notice.body,
      route: notice.route,
    }));
}

/** The notices the web app may read; none when the notify module is off or not there. */
const useNotices = () =>
  useQuery({
    queryKey: keys.system.notify.list,
    queryFn: () => unwrap(api.GET("/system/notify/list", { params: { query: { limit: 20 } } })),
    retry: false,
  });

function loadDismissed(): Set<string> {
  try {
    return new Set(JSON.parse(localStorage.getItem(KEY) ?? "[]") as string[]);
  } catch {
    return new Set();
  }
}

/** `deferSetup`: the setup wizard is open, so Doctor cards that aren't in bad tone wait until it closes; nothing is dismissed. */
export function useToday({ deferSetup = false }: { deferSetup?: boolean } = {}) {
  const doctor = useDoctor(MINUTE);
  const jobs = useJobs();
  const profile = useProfile(MINUTE);
  const notices = useNotices();
  const [dismissed, setDismissed] = useState(loadDismissed);
  const events = eventCards(notices.data);
  const said = new Set(events.map((card) => card.kind));
  // The doctor's report says what is wrong now; a notice only what was wrong when it was written, and it stays until
  // everything it names is up again. So the notice counts only while there is no report.
  const live = doctor.data !== undefined;
  const all = [
    ...events.filter((card) => !(live && card.kind === "doctor")),
    ...doctorCards(doctor.data),
    ...(said.has("failed") ? [] : jobCards(jobs.data)),
    ...profileCards(profile.data),
  ];
  const keep = (next: Set<string>) => {
    setDismissed(next);
    try {
      // Only ids still shown, so the list doesn't grow forever.
      localStorage.setItem(KEY, JSON.stringify(all.map((card) => card.id).filter((card) => next.has(card))));
    } catch {
      // No storage: dismissed for this visit only.
    }
  };
  const dismiss = (id: string) => keep(new Set(dismissed).add(id));
  const restore = (id: string) => keep(new Set([...dismissed].filter((other) => other !== id)));
  return {
    cards: all.filter((card) => !dismissed.has(card.id) && !(deferSetup && setupFinding(card))),
    loading: doctor.isLoading || jobs.isLoading || profile.isLoading,
    dismiss,
    restore,
  };
}
