// What keeps a Heinzel from working, one thing at a time and above every tab: while its AI doesn't answer, nothing else
// that keeps it from starting would help. What the chat says itself is left to the chat while that is on the screen.
import type { SchemaSessionSnapshot } from "@/api/schema";
import { WrongAiLine } from "@/chat/WrongAiLine";
import { LifecycleSection } from "@/features/runtime/LifecycleSection";
import { HeldUntilTomorrow } from "@/heinzel/jobs/DayLimit";
import { NoService } from "@/heinzel/jobs/NoService";
import { useHeinzelJobs } from "@/heinzel/jobs/queries";
import type { HeinzelJobs } from "@/heinzel/jobs/types";
import { useOwnSchedule } from "@/heinzel/own/queries";
import { AsksLine } from "@/heinzel/page/AsksLine";
import { Retired } from "@/heinzel/page/Retired";
import { useWrongAi, type WrongAi } from "@/heinzel/wrongAi";
import { t } from "@/i18n";
import { isLocalServer, serverName } from "@/lib/browser";

/** On a phone it says where to sign in too: on the computer hz runs on, by its name where the address has it. */
function withPlace(wrong: WrongAi): WrongAi {
  if (wrong.lacks !== "sign-in" || isLocalServer()) return wrong;
  const computer = serverName();
  return {
    ...wrong,
    says: t(computer ? "page.signIn.there" : "page.signIn.elsewhere", { says: wrong.says, computer }),
  };
}

type Why = { kind: "ai"; wrong: WrongAi; signIn: boolean } | { kind: "service" | "limit" | "paused" };

/** The first thing that keeps it from starting by itself, and the same one for its line and for the times below it. */
export function useWhyStopped(snapshot: SchemaSessionSnapshot): {
  why: Why | null;
  jobs: HeinzelJobs | undefined;
  wakes: boolean;
} {
  const { session_id: id, state } = snapshot;
  const jobs = useHeinzelJobs(id).data;
  const wrong = useWrongAi(id);
  const wakes = Boolean(useOwnSchedule(id).data?.entries.some((entry) => !entry.standing));
  const says = (wrong && withPlace(wrong)) ?? (jobs?.problem ? { says: jobs.problem, own: false } : null);
  const why: Why | null =
    state === "retired"
      ? null
      : says
        ? { kind: "ai", wrong: says, signIn: wrong?.lacks === "sign-in" }
        : jobs && !jobs.service && (wakes || jobs.jobs.length > 0)
          ? { kind: "service" }
          : jobs?.limit.until
            ? { kind: "limit" }
            : state === "paused"
              ? { kind: "paused" }
              : null;
  return { why, jobs, wakes };
}

/**
 * Why nothing is done at its time now, in words for the rows of what it does by itself. A paused check-in is no such
 * reason: jobs and reminders have switches of their own and go on.
 */
export function waitsWords(why: Why | null, name: string): string | null {
  if (!why || why.kind === "paused") return null;
  if (why.kind === "ai") return t(why.signIn ? "page.self.waits.signIn" : "page.self.waits.ai", { name });
  return t(why.kind === "service" ? "page.self.waits.service" : "page.self.waits.tomorrow");
}

type Props = {
  snapshot: SchemaSessionSnapshot;
  chatSeen: boolean;
  /** "Customize" is open: a paused check-in is said there, where it was paused and where its Undo is. */
  customizes: boolean;
  openRow: (what: string) => void;
};

export function Stopped({ snapshot, chatSeen, customizes, openRow }: Readonly<Props>) {
  const { session_id: sessionId, name } = snapshot;
  const { why, jobs, wakes } = useWhyStopped(snapshot);
  if (snapshot.state === "retired") return chatSeen ? null : <Retired snapshot={snapshot} />;
  return (
    <>
      {why?.kind === "ai" && !chatSeen && (
        <WrongAiLine wrong={why.wrong} settings="?settings=ai" onOwn={() => openRow("ai")} />
      )}
      {why?.kind === "service" && jobs && <NoService jobs={jobs} wakes={wakes} />}
      {why?.kind === "limit" && jobs && <HeldUntilTomorrow sessionId={sessionId} jobs={jobs} />}
      {why?.kind === "paused" && !customizes && <LifecycleSection snapshot={snapshot} part="checkIn" />}
      {!chatSeen && <AsksLine key={`asks:${sessionId}`} sessionId={sessionId} name={name} jobs={jobs} />}
    </>
  );
}
