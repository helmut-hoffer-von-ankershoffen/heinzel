// The tab "Done" (ADR 0242): what this Heinzel did to files, which tasks and sub-Heinzels of it have ended, and every
// call of a tool, back to its first day; then its last night, its life, and what was changed about it. Closed at the
// end: what older versions of hz kept, and the numbers for programmers.
import { ChartNoAxesCombined } from "lucide-react";
import { useId, useState } from "react";
import { ChatDiagnostics } from "@/chat/ChatDiagnostics";
import { useConversationBusy } from "@/chat/conversationBusy";
import { ReadComparisons } from "@/chat/readComparisons";
import { useHeinzelJobs } from "@/heinzel/jobs/queries";
import { LastNight } from "@/heinzel/night/LastNight";
import { HelpsWith } from "@/heinzel/page/HelpsWith";
import { BornAndHome, LifeLine } from "@/heinzel/page/LifeSoFar";
import { HistoryLine } from "@/heinzel/page/Lines";
import { OlderSection } from "@/heinzel/page/OlderSection";
import { ReviewsSection } from "@/heinzel/page/ReviewsSection";
import { Timetable } from "@/heinzel/page/Timetable";
import { t } from "@/i18n";
import { Row } from "../Block";
import type { TabProps } from "../Tabs";
import { Calls, Files, Works } from "./Lists";
import { useRenewed } from "./read";

const NOTHING: never[] = [];

function Programmers({ snapshot, known }: Pick<TabProps, "snapshot" | "known">) {
  const [open, setOpen] = useState(false);
  const heading = useId();
  const answered = new Set((snapshot.messages ?? []).flatMap(({ turn_id: turn }) => (turn ? [turn] : [])));
  return (
    <div className="flex flex-col">
      <Row
        icon={ChartNoAxesCombined}
        title={<span id={heading}>{t("done.programmers")}</span>}
        expanded={open}
        onClick={() => setOpen((was) => !was)}
      />
      {open && (
        <section aria-labelledby={heading} className="flex flex-col gap-2 pt-1 pb-3">
          <ChatDiagnostics turns={known?.turns ?? NOTHING} />
          <ReadComparisons sessionId={snapshot.session_id} answered={answered} />
        </section>
      )}
    </div>
  );
}

export default function Done({ snapshot, known, ...props }: Readonly<TabProps>) {
  const { sessionId, name, newest, retired } = props;
  useRenewed(sessionId, newest);
  const jobs = useHeinzelJobs(sessionId).data;
  const busy = useConversationBusy(sessionId);
  return (
    <>
      <Files {...props} />
      <Works {...props} />
      <Calls {...props} />
      <div className="flex flex-col gap-5 px-4 py-4">
        {retired && jobs && <Timetable sessionId={sessionId} name={name} jobs={jobs} retired />}
        <LastNight sessionId={sessionId} />
        <div className="flex flex-col gap-3 empty:hidden">
          {retired && jobs?.role && <HelpsWith sessionId={sessionId} name={name} role={jobs.role} fixed />}
          <BornAndHome sessionId={sessionId} />
          <LifeLine sessionId={sessionId} name={name} />
          <HistoryLine snapshot={snapshot} jobs={jobs} />
        </div>
        <OlderSection snapshot={snapshot} />
        <ReviewsSection snapshot={snapshot} busy={busy} />
        <Programmers snapshot={snapshot} known={known} />
      </div>
    </>
  );
}
