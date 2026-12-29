// The tab "Now": what the Heinzel does at this moment, how full its room is and what the next question costs, what is
// at work, what it has to do, what brings it next, what was given to it, and what it senses. With its chat open it goes
// along with the answer that is being written; without one it reads the talk itself.
import { Activity, CalendarClock } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import type { SchemaSessionMessage } from "@/api/schema";
import { useConversationBusy } from "@/chat/conversationBusy";
import { clock, type Work } from "@/chat/WorkingLine";
import { AtWork } from "@/crew/AtWork";
import { useAtWork } from "@/crew/works";
import { useHeinzelJobs } from "@/heinzel/jobs/queries";
import { momentWords } from "@/heinzel/jobs/when";
import { seen } from "@/heinzel/jobs/words";
import { MoodLine } from "@/heinzel/MoodLine";
import { useOwnSchedule } from "@/heinzel/own/queries";
import { comings } from "@/heinzel/own/WhenItComes";
import { t } from "@/i18n";
import { Block, NotYet, Row } from "../Block";
import { doingWords } from "../doing";
import { whoPays } from "../money";
import type { PartProps } from "../parts";
import { RoomView } from "../RoomView";
import type { TabProps } from "../Tabs";
import { Things } from "../Things";
import { useLed } from "../useLed";
import { useRoom, useRoomActions } from "../useRoom";
import { Senses } from "./Senses";
import { ToDo } from "./ToDo";

const NONE: SchemaSessionMessage[] = [];

/** "Now: looks at your calendar, 0:03". */
function Running({ work, stopping }: { work: Work; stopping: boolean }) {
  const [now, setNow] = useState(Date.now);
  useEffect(() => {
    const timer = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(timer);
  }, []);
  return (
    <p className="flex items-center gap-3 border-b border-border px-4 py-3 text-sm">
      <Activity aria-hidden className="size-4 shrink-0 text-primary" />
      <span className="min-w-0 [overflow-wrap:anywhere]">
        {t("inside.now", { doing: doingWords(work, stopping), time: clock((now - work.began) / 1000) })}
      </span>
    </p>
  );
}

function Working({ sessionId, name, newest, answering }: PartProps & { answering: boolean }) {
  const block = useRef<HTMLDivElement>(null);
  const { known, running } = useAtWork(sessionId, newest, answering);
  const jobs = (useHeinzelJobs(sessionId).data?.jobs ?? []).filter(({ last_run: run }) => run?.outcome === "running");
  if (!known) return null;
  return (
    <Block title={t("inside.atWork")}>
      {/* What ends while somebody looks stays with its end, so the list itself says when it is empty. */}
      <div ref={block} tabIndex={-1} className="-mx-3 flex flex-col outline-none">
        <AtWork {...{ sessionId, name, newest, answering }} field={block} listed />
      </div>
      {jobs.map(({ job }) => (
        <p key={job.job_id} className="flex flex-col text-sm">
          {seen(job.title)}
          <span className="text-xs text-muted-foreground">{t("inside.jobs.works")}</span>
        </p>
      ))}
      {running.length + jobs.length === 0 && (
        <p className="text-sm text-muted-foreground">{t("inside.atWork.none", { name })}</p>
      )}
    </Block>
  );
}

/** What brings it next, as one line that leads to where that is changed; nothing where nothing is planned. */
function ComesNext({ sessionId, onOpen }: { sessionId: string; onOpen: (id: string) => void }) {
  const jobs = useHeinzelJobs(sessionId).data;
  const own = useOwnSchedule(sessionId).data;
  if (!jobs || !own) return null; // half of them would name the wrong one
  const next = comings(jobs.jobs, own.entries, jobs.zone).find((one) => one.next !== null && !one.standing);
  if (!next?.next) return null;
  const words = t("inside.next", { when: momentWords(next.next, jobs.zone), title: next.title });
  return (
    <div className="flex flex-col border-b border-border px-4 py-2 text-sm">
      <Row icon={CalendarClock} title={words} onClick={() => onOpen(next.id)} />
    </div>
  );
}

export default function Now({ snapshot, summary, known, chatSeen, openRow, ...part }: Readonly<TabProps>) {
  const { sessionId, name, newest, leave } = part;
  const busy = useConversationBusy(sessionId);
  const messages = snapshot.messages ?? NONE;
  const own = useRoom(sessionId, messages, true);
  const room = known?.room ?? own;
  const actions = useRoomActions(sessionId, messages, {
    leave: leave(() => {}),
    apart: !chatSeen,
    customize: openRow,
  });
  const mind = useLed("mind");
  const work = known?.work ?? null;
  return (
    <>
      {work ? (
        <Running work={work} stopping={known?.stopping ?? false} />
      ) : (
        <div className="border-b border-border px-4 py-3 empty:hidden">
          <MoodLine mood={summary?.mood} />
        </div>
      )}
      <Block title={t("inside.mind", { name })} heading={mind} part="mind">
        {room.room ? (
          <RoomView
            sessionId={sessionId}
            name={name}
            room={room.room}
            actions={actions}
            pays={whoPays(messages)}
            newest={newest}
          />
        ) : (
          <NotYet read={room.read} failed={t("inside.mind.unread")} />
        )}
      </Block>
      <Working {...part} answering={work !== null || busy} />
      <ToDo sessionId={sessionId} name={name} />
      <ComesNext sessionId={sessionId} onOpen={openRow} />
      <Things sessionId={sessionId} newest={newest} />
      <Senses {...part} />
    </>
  );
}
