// One page per Heinzel (`/heinzel/:id`), read like a person's card: who it is and what it helps with, a box to tell it
// what to change, what comes when, and below it one line each for what it may look at, its AI, who pays, its history
// and retiring it. What keeps it from working is said once, at the top, with the one press that helps.
// More → About in the chat opens it. The chat stays beside it (on a phone, in its tab): there is no "Back to chat".
// A new address moves focus to the page's heading, so a screen reader hears where it landed.

import { useQuery } from "@tanstack/react-query";
import { useEffect, useRef } from "react";
import { useLocation, useParams, useSearchParams } from "react-router";
import { api, problem } from "@/api/client";
import { keys } from "@/api/keys";
import { useHeinzelSessions } from "@/api/queries";
import { useThere } from "@/api/there";
import { useConversationBusy } from "@/chat/conversationBusy";
import { InsideTabs } from "@/chat/inside/InsideTabs";
import { PARAM } from "@/chat/inside/parts";
import { MessageBox } from "@/chat/MessageBox";
import { WrongAiLine } from "@/chat/WrongAiLine";
import { turnMark, useReadAfterTurns } from "@/heinzel/afterTurns";
import { examplesFor } from "@/heinzel/examples";
import { HeldUntilTomorrow } from "@/heinzel/jobs/DayLimit";
import { NoService } from "@/heinzel/jobs/NoService";
import { useHeinzelJobs } from "@/heinzel/jobs/queries";
import { LastNight } from "@/heinzel/night/LastNight";
import { useOwnSchedule } from "@/heinzel/own/queries";
import { LifeLine } from "@/heinzel/page/LifeSoFar";
import { useWrongAi, type WrongAi } from "@/heinzel/wrongAi";
import { t } from "@/i18n";
import { isLocalServer, serverName } from "@/lib/browser";
import { isDurableSession } from "@/lib/chatIntent";
import { focusInPane } from "@/lib/paneFocus";
import { LifecycleSection } from "../features/runtime/LifecycleSection";
import { AsksLine } from "./page/AsksLine";
import { Head } from "./page/Head";
import { Lines } from "./page/Lines";
import { Mind } from "./page/Mind";
import { NotHere } from "./page/NotHere";
import { OlderSection } from "./page/OlderSection";
import { ReviewsSection } from "./page/ReviewsSection";
import { OPEN, Timetable } from "./page/Timetable";
import { ToDo } from "./page/ToDo";

/** On a phone it says where to sign in too: on the computer hz runs on, by its name where the address has it. */
function withPlace(wrong: WrongAi): WrongAi {
  if (wrong.lacks !== "sign-in" || isLocalServer()) return wrong;
  const computer = serverName();
  return {
    ...wrong,
    says: t(computer ? "page.signIn.there" : "page.signIn.elsewhere", { says: wrong.says, computer }),
  };
}

export function HeinzelPage() {
  const { id = "" } = useParams();
  /** What a press on an example has just set up: it stands there with its Undo. */
  const begun: unknown = useLocation().state?.begun;
  const valid = isDurableSession(id);
  /** Its page is where it lives; from here one has its chat (ADR 0243). */
  const there = useThere(id) !== undefined;
  const heading = useRef<HTMLHeadingElement>(null);
  const toTab = useRef(false);
  const [params] = useSearchParams();
  toTab.current = params.has(PARAM) || params.has(OPEN);
  const snapshot = useQuery({
    // The chat's own key for its first page: a save here shows in the chat header at once, and the other way round.
    queryKey: ["heinzel", "session", id],
    queryFn: async () => {
      const { data, error, response } = await api.GET("/heinzel/session", { params: { query: { session_id: id } } });
      if (!response.ok || !data) throw problem(response.status, error);
      if (data.session_id !== id) throw new Error("Unexpected personal session");
      return data;
    },
    enabled: valid && !there,
    retry: false,
  });
  const sessions = useHeinzelSessions(valid && !there);
  const jobsRead = useHeinzelJobs(id, valid && !there);
  const own = useOwnSchedule(id).data;
  const wrong = useWrongAi(id);
  const chatBusy = useConversationBusy(id);
  const summary = sessions.data?.sessions?.find((item) => item.session_id === id);
  useReadAfterTurns(summary && turnMark(summary), [
    { queryKey: keys.heinzel.ownSchedule(id) },
    { queryKey: keys.heinzel.jobs(id) },
  ]);
  const data = snapshot.data?.session_id === id ? snapshot.data : undefined;
  const loaded = data !== undefined;
  // biome-ignore lint/correctness/useExhaustiveDependencies: a new Heinzel's address moves focus too, even when cached
  useEffect(() => {
    // Never out of a menu or dialog someone opened while the page loaded: losing the focus closes a menu.
    const menu = document.activeElement?.closest('[role="dialog"], [aria-haspopup][aria-expanded="true"]');
    // A link to a tab or a job has already led there, so the focus must not pull the page back to its top.
    if (loaded && !menu && !focusInPane()) heading.current?.focus({ preventScroll: toTab.current });
  }, [loaded, id]);
  if (there || !valid || (snapshot.isError && !data)) return <NotHere sessionId={id} />;
  if (!data)
    return (
      <div className="mx-auto max-w-3xl p-6">
        <p role="status">{t("state.loading")}</p>
      </div>
    );
  const jobs = jobsRead.data;
  const inside = (
    <InsideTabs
      key={`inside:${id}`}
      sessionId={id}
      name={data.name}
      newest={data.messages?.at(-1)?.id ?? ""}
      retired={data.state === "retired"}
      done={
        <>
          <LastNight sessionId={id} />
          <LifeLine sessionId={id} name={data.name} />
        </>
      }
    />
  );
  if (data.state === "retired")
    return (
      <div className="mx-auto flex w-full max-w-3xl flex-col gap-6 p-4 sm:p-6">
        <Head key={`head:${id}`} snapshot={data} jobs={jobs} activity={undefined} mood={null} heading={heading}>
          <LifecycleSection key={`lifecycle:${id}`} snapshot={data} />
        </Head>
        {jobs && <Timetable key={`times:${id}`} sessionId={id} name={data.name} jobs={jobs} retired />}
        {inside}
        <OlderSection snapshot={data} />
        <ReviewsSection key={`reviews:${id}`} snapshot={data} busy={chatBusy} />
      </div>
    );
  // One thing at a time: while its AI doesn't answer, nothing else that keeps it from starting would help.
  const says = (wrong && withPlace(wrong)) ?? (jobs?.problem ? { says: jobs.problem, own: false } : null);
  const wakes = Boolean(own?.entries.some((entry) => !entry.standing));
  const stopped = says ? (
    <WrongAiLine wrong={says} settings="?settings=ai" />
  ) : jobs && !jobs.service && (wakes || jobs.jobs.length > 0) ? (
    <NoService jobs={jobs} wakes={wakes} />
  ) : jobs?.limit.until ? (
    <HeldUntilTomorrow sessionId={id} jobs={jobs} />
  ) : data.state === "paused" ? (
    <p className="text-sm">{t("page.who.paused", { name: data.name })}</p>
  ) : null;
  const waits = says
    ? t(wrong?.lacks === "sign-in" ? "page.self.waits.signIn" : "page.self.waits.ai", { name: data.name })
    : jobs && !jobs.service
      ? t("page.self.waits.service")
      : jobs?.limit.until
        ? t("page.self.waits.tomorrow")
        : data.state === "paused"
          ? t("page.self.waits.paused", { name: data.name })
          : null;
  const busy = !jobs || jobs.jobs.length > 0 || wakes;
  return (
    <div className="mx-auto flex w-full max-w-3xl flex-col gap-6 p-4 sm:p-6">
      <Head
        key={`head:${id}`}
        snapshot={data}
        jobs={jobs}
        activity={summary?.activity}
        mood={summary?.mood}
        heading={heading}
      >
        {stopped}
      </Head>
      <AsksLine key={`asks:${id}`} sessionId={id} name={data.name} jobs={jobs} />
      {!says && (jobs || jobsRead.isError) && (
        <MessageBox
          key={`say:${id}`}
          to={{ session_id: id, name: data.name }}
          label={t(busy ? "page.say.change" : "page.say", { name: data.name })}
          hint={t(busy ? "page.say.changeHint" : "page.say.hint")}
          examples={busy ? [] : examplesFor(jobs)}
          drafts={busy}
        />
      )}
      {jobs ? (
        <Timetable key={`times:${id}`} sessionId={id} name={data.name} jobs={jobs} waits={waits} begun={begun} />
      ) : (
        jobsRead.isError && (
          <p role="alert" className="text-sm">
            {t("page.self.unavailable", { name: data.name })}
          </p>
        )
      )}
      <ToDo key={`todo:${id}`} sessionId={id} name={data.name} />
      {inside}
      <Mind key={`mind:${id}`} sessionId={id} name={data.name} back={heading} />
      <Lines key={`lines:${id}`} snapshot={data} jobs={jobs} />
      <OlderSection snapshot={data} />
      <ReviewsSection key={`reviews:${id}`} snapshot={data} busy={chatBusy} />
    </div>
  );
}
