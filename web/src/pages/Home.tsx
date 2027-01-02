// Home is "Today" (ADR 0045): cards of what needs you. The chat is the shell's panel, beside Home when the window is
// wide and below it when narrow, as on every screen. A card opens its screen, asks your default Heinzel about it ("Ask
// <Name>": typed into its composer, never sent), or goes away; `?card=<id>` focuses one (a notification's link).

import { ArrowUpRight, MessageSquarePlus, X } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { useOutletContext } from "react-router";
import { MeetingTile } from "@/calendar/MeetingTile";
import { useMeetings } from "@/calendar/meetings";
import { type AskHeinzel, useAskHeinzel } from "@/chat/askHeinzel";
import { type TodayCard, useToday } from "@/chat/today";
import { TodayWidgets } from "@/components/Contributions";
import { HideToast, TodayHiddenWidgets } from "@/components/HiddenWidgets";
import { PaneAction, PaneActions, PaneChrome } from "@/components/PaneActions";
import { ReportComparison, reportComparison } from "@/heinzel/jobs/ReportComparison";
import { useReportsFollowRuns } from "@/heinzel/jobs/todayReports";
import { useWaitingAsks, WaitingAsks } from "@/heinzel/jobs/WaitingAsks";
import { MadeCards } from "@/heinzel/made/MadeCards";
import { t } from "@/i18n";
import { expiredSignIn, SignInFor } from "@/layout/SignInProblem";
import type { ShellContext } from "@/layout/shellContext";
import { useSearchParams } from "@/lib/address";
import { holdCardPlace } from "@/lib/cardPlace";
import { useFollows } from "@/lib/useFollows";
import { cn } from "@/lib/utils";
import { zoneTime } from "@/lib/zoneTime";
import { TodayNotifications } from "@/notifications/TodayNotifications";
import { useOnboardingOpen } from "@/onboarding/progress";

const TONES: Record<TodayCard["tone"], string> = {
  bad: "border-bad",
  warn: "border-warn",
  info: "border-border",
};

function Card({
  card,
  focused,
  ask,
  onDismiss,
}: {
  card: TodayCard;
  focused: boolean;
  ask: AskHeinzel | null;
  onDismiss: () => void;
}) {
  const ref = useRef<HTMLLIElement>(null);
  useEffect(() => {
    if (focused) ref.current?.scrollIntoView?.({ block: "nearest", inline: "nearest" });
  }, [focused]);
  const follows = useFollows(onDismiss);
  const notice = card.jobNoticeAt ? new Date(card.jobNoticeAt) : null;
  const comparison = notice ? reportComparison(card.detail) : null;
  const body = comparison?.body ?? card.detail;
  const place = useCallback(
    (item: HTMLLIElement | null) => {
      ref.current = item;
      return item ? follows(item) : undefined;
    },
    [follows],
  );
  return (
    <li
      ref={place}
      aria-current={focused || undefined}
      className={cn(
        "relative flex min-w-0 flex-col gap-2 self-start rounded-lg border-l-4 bg-card p-3 text-sm shadow-sm",
        TONES[card.tone],
        focused && "ring-2 ring-ring",
      )}
    >
      <PaneChrome>
        <PaneAction ghost icon={X} onClick={onDismiss}>
          {t("today.dismiss", { title: card.title })}
        </PaneAction>
      </PaneChrome>
      <div className="flex flex-wrap items-baseline gap-x-3 pr-10">
        <h3 className="min-w-0 font-semibold [overflow-wrap:anywhere]">{card.title}</h3>
        {notice && (
          <time
            className="text-xs text-muted-foreground tabular-nums"
            dateTime={card.jobNoticeAt}
            title={notice.toLocaleString()}
          >
            {notice.toDateString() === new Date().toDateString()
              ? ""
              : `${notice.toLocaleDateString([], { weekday: "short" })} `}
            {zoneTime(notice)}
          </time>
        )}
      </div>
      {comparison && <ReportComparison data={comparison} />}
      {body && <p className="text-xs whitespace-pre-line text-muted-foreground [overflow-wrap:anywhere]">{body}</p>}
      {card.signIn && <SignInFor name={card.signIn} />}
      <PaneActions className="mt-auto">
        <PaneAction key="open" icon={ArrowUpRight} to={card.route}>
          {t("today.open")}
        </PaneAction>
        {ask && (
          <PaneAction
            key="ask"
            icon={MessageSquarePlus}
            onClick={() =>
              ask.ask(
                card.detail
                  ? t("today.askCard", { title: card.title, text: card.detail })
                  : t("today.askTitle", { title: card.title }),
              )
            }
          >
            {t("today.askHeinzel", { name: ask.name })}
          </PaneAction>
        )}
      </PaneActions>
    </li>
  );
}

export function Home() {
  const today = useToday({ deferSetup: useOnboardingOpen() });
  // One ended sign-in is one card: the calendar's own, when it is the calendar that can't be read.
  const problem = useMeetings().data?.problem ?? "";
  const unread = expiredSignIn(problem)?.named;
  const cards = today.cards.filter((card) => !card.signIn || card.signIn !== unread);
  /** Gone while the line shows, the newest last: each Undo brings one back. */
  const [gone, setGone] = useState<string[]>([]);
  const undone = useCallback(() => setGone([]), []);
  const undo = gone.at(-1);
  const [params] = useSearchParams();
  const focused = params.get("card");
  const ask = useAskHeinzel();
  const shell = useOutletContext<ShellContext | undefined>();
  const waiting = useWaitingAsks();
  useReportsFollowRuns();

  return (
    <div className="mx-auto max-w-6xl">
      <section aria-labelledby="today" className="@container px-4 pt-3 pb-4 sm:px-6">
        {/* The header's screen selector already shows "Today"; the heading stays for screen readers and landmarks. */}
        <h1 id="today" className="sr-only">
          {t("today.title")}
        </h1>
        <div className="mb-1 flex empty:hidden">
          <TodayHiddenWidgets />
        </div>
        <WaitingAsks {...waiting} />
        <ul className="grid grid-cols-[repeat(auto-fill,minmax(min(15rem,100%),1fr))] gap-3 empty:hidden">
          <MadeCards />
          {!shell?.calendarOpen && <MeetingTile onOpen={shell?.openCalendar} />}
          <TodayNotifications />
          {cards.map((card) => (
            <Card
              key={card.id}
              card={card}
              focused={focused === card.id}
              ask={ask}
              onDismiss={() => {
                holdCardPlace();
                today.dismiss(card.id);
                setGone((before) => [...before, card.id]);
              }}
            />
          ))}
          <TodayWidgets ask={ask} />
        </ul>
        {cards.length || waiting.open || unread ? null : (
          <p className="mt-2 text-sm text-muted-foreground">{today.loading ? t("state.loading") : t("today.quiet")}</p>
        )}
        {undo &&
          createPortal(
            <HideToast
              key={undo}
              onUndo={() => {
                today.restore(undo);
                setGone((before) => before.slice(0, -1));
              }}
              onDone={undone}
            />,
            document.body,
          )}
      </section>
    </div>
  );
}
