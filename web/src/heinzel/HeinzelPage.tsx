// One page per Heinzel (`/heinzel/:id`, canvas boards Profile, Lifecycle and Doing): what it is there for and its jobs
// (ADR 0194) first, because people come back for the work; then what it may use, intelligence, how it is doing, look
// and name, pause and retire, and what an older Heinzel still has of terms, a schedule and folded records.
// More → About in the chat opens it. The chat stays beside it (on a phone, in its tab): there is no "Back to chat".
// A new address moves focus to the page's heading, so a screen reader hears where it landed.
import { useQuery } from "@tanstack/react-query";
import { useEffect, useRef } from "react";
import { useParams } from "react-router";
import { api, problem } from "@/api/client";
import { useHeinzelSessions } from "@/api/queries";
import { useConversationBusy } from "@/chat/conversationBusy";
import { HeinzelAvatar } from "@/components/HeinzelAvatar";
import { sessionWord } from "@/heinzel/activity";
import { IntelligenceSection } from "@/heinzel/IntelligenceSection";
import { AccessSection } from "@/heinzel/jobs/AccessSection";
import { ChangesSection } from "@/heinzel/jobs/ChangesSection";
import { JobsSection } from "@/heinzel/jobs/JobsSection";
import { appearanceLook, stateLabel } from "@/heinzel/look";
import { t } from "@/i18n";
import { isDurableSession } from "@/lib/chatIntent";
import { focusInPane } from "@/lib/paneFocus";
import { LifecycleSection } from "../features/runtime/LifecycleSection";
import { CostSection } from "./page/CostSection";
import { DoingSection } from "./page/DoingSection";
import { LookSection } from "./page/LookSection";
import { OlderSection } from "./page/OlderSection";
import { ReviewsSection } from "./page/ReviewsSection";

export function HeinzelPage() {
  const { id = "" } = useParams();
  const valid = isDurableSession(id);
  const heading = useRef<HTMLHeadingElement>(null);
  const snapshot = useQuery({
    // The chat's own key for its first page: a save here shows in the chat header at once, and the other way round.
    queryKey: ["heinzel", "session", id],
    queryFn: async () => {
      const { data, error, response } = await api.GET("/heinzel/session", { params: { query: { session_id: id } } });
      if (!response.ok || !data) throw problem(response.status, error);
      if (data.session_id !== id) throw new Error("Unexpected personal session");
      return data;
    },
    enabled: valid,
    retry: false,
  });
  const sessions = useHeinzelSessions(valid);
  const chatBusy = useConversationBusy(id);
  const summary = sessions.data?.sessions?.find((item) => item.session_id === id);
  const data = snapshot.data?.session_id === id ? snapshot.data : undefined;
  const loaded = data !== undefined;
  // biome-ignore lint/correctness/useExhaustiveDependencies: a new Heinzel's address moves focus too, even when cached
  useEffect(() => {
    // Never out of a menu or dialog someone opened while the page loaded: losing the focus closes a menu.
    const menu = document.activeElement?.closest('[role="dialog"], [aria-haspopup][aria-expanded="true"]');
    if (loaded && !menu && !focusInPane()) heading.current?.focus();
  }, [loaded, id]);
  if (!valid || (snapshot.isError && !data))
    return (
      <div className="mx-auto max-w-3xl p-6">
        <p role="alert">{t("page.loadError")}</p>
      </div>
    );
  if (!data)
    return (
      <div className="mx-auto max-w-3xl p-6">
        <p role="status">{t("state.loading")}</p>
      </div>
    );
  // The one word of 5b: a retired Heinzel is Retired, whatever its last counts said.
  const word = summary ? sessionWord({ state: data.state, activity: summary.activity }) : stateLabel(data.state);
  return (
    <div className="mx-auto flex w-full max-w-3xl flex-col gap-8 p-4 sm:p-6">
      <header className="flex flex-wrap items-center gap-3">
        <HeinzelAvatar view="bust" {...appearanceLook(data.appearance)} className="size-14 shrink-0 overflow-hidden" />
        <div className="min-w-0 flex-1">
          <h1 ref={heading} tabIndex={-1} className="truncate text-xl font-semibold outline-none">
            {t("page.title", { name: data.name })}
          </h1>
          <p className="text-sm text-muted-foreground">{word}</p>
        </div>
      </header>
      <JobsSection
        key={`jobs:${id}`}
        sessionId={id}
        name={data.name}
        look={appearanceLook(data.appearance)}
        retired={data.state === "retired"}
      />
      <AccessSection
        key={`access:${id}`}
        sessionId={id}
        name={data.name}
        look={appearanceLook(data.appearance)}
        retired={data.state === "retired"}
      />
      <ChangesSection key={`changes:${id}`} sessionId={id} name={data.name} revision={data.profile_revision} />
      <IntelligenceSection sessionId={id} />
      <DoingSection summary={summary} />
      <CostSection sessionId={id} retired={data.state === "retired"} />
      <LookSection key={`look:${id}`} snapshot={data} />
      <LifecycleSection key={`lifecycle:${id}`} snapshot={data} />
      <OlderSection snapshot={data} />
      <ReviewsSection key={`reviews:${id}`} snapshot={data} busy={chatBusy} />
    </div>
  );
}
