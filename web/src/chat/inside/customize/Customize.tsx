// The tab "Customize": all that can be changed about a Heinzel, in the order a person asks for it. Who it is and what
// it does by itself stand open; what it works with says in one line each how it is now; then where it lives, and retiring
// it comes last, apart.
import { BellRing } from "lucide-react";
import { type RefObject, useId, useRef, useState } from "react";
import { useLocation } from "react-router";
import { useChatModel } from "@/chat/model/useChatModel";
import { Button } from "@/components/ui/button";
import { LifecycleSection } from "@/features/runtime/LifecycleSection";
import { GoesBy } from "@/heinzel/goes-by/GoesBy";
import { useHeinzelJobs } from "@/heinzel/jobs/queries";
import { Head } from "@/heinzel/page/Head";
import { Lines } from "@/heinzel/page/Lines";
import { MoveSection } from "@/heinzel/page/MoveSection";
import { Timetable } from "@/heinzel/page/Timetable";
import { t } from "@/i18n";
import { useOpenChat } from "@/lib/chatIntent";
import { NotYet } from "../Block";
import { useChatInside } from "../facts";
import { askCheckIn } from "../known";
import { whoPays } from "../money";
import { SoFar } from "../SoFar";
import { useWhyStopped, waitsWords } from "../Stopped";
import type { TabProps } from "../Tabs";
import { Tools } from "../Tools";
import { useLed } from "../useLed";
import { useRoom } from "../useRoom";

/** What this chat cost and how far the limits go; read once somebody opens the line. */
function ChatCost({ snapshot, newest, known }: Pick<TabProps, "snapshot" | "newest" | "known">) {
  const { session_id: sessionId, messages = [] } = snapshot;
  const read = useChatInside(sessionId, newest);
  // As in "Now": what the open chat has read already, else the same read under the same key.
  const own = useRoom(sessionId, messages, true);
  const { room } = known?.room ?? own;
  const heading = useId();
  if (!read.data) return <NotYet read={read} failed={t("inside.failed")} />;
  return (
    <section aria-labelledby={heading} className="flex flex-col gap-2">
      <h4 id={heading} className="text-sm font-medium">
        {t("inside.far")}
      </h4>
      <SoFar
        name={snapshot.name}
        soFar={read.data.so_far}
        costs={snapshot.costs}
        pays={whoPays(messages)}
        cachedUntil={room?.cached_until ?? null}
      />
    </section>
  );
}

/** What was chosen beside the send button holds for the chat alone, and is changed there. */
function OnlyHere({ snapshot }: Pick<TabProps, "snapshot">) {
  const { view } = useChatModel(snapshot.session_id, snapshot.messages ?? [], false);
  if (!view?.chosen || !view.next) return null;
  return (
    <p className="text-sm text-muted-foreground">
      {t("customize.chosenHere", { model: view.next.title ?? view.next.model })}
    </p>
  );
}

export default function Customize({ snapshot, summary, known, chatSeen, row, openRow, ...part }: Readonly<TabProps>) {
  const { sessionId, name, newest, leave } = part;
  const read = useHeinzelJobs(sessionId);
  const { why, jobs } = useWhyStopped(snapshot);
  const state = useLocation().state as { begun?: unknown } | null;
  /** What a press on an example has just set up: it stands there with its Undo. */
  const [begun, setBegun] = useState<unknown>(state?.begun);
  const who = useLed("who");
  const works = useRef<HTMLHeadingElement>(null);
  const openChat = useOpenChat();
  const lookIn = leave(() => {
    if (chatSeen && known?.onCheckIn) return known.onCheckIn();
    askCheckIn(sessionId);
    openChat(sessionId);
  });
  return (
    <div className="flex flex-col gap-7 px-4 py-5">
      <Head snapshot={snapshot} jobs={jobs} activity={summary?.activity} mood={summary?.mood} heading={who} />
      <div className="flex flex-col gap-3">
        {jobs ? (
          <Timetable
            sessionId={sessionId}
            name={name}
            jobs={jobs}
            waits={waitsWords(why, name)}
            begun={begun}
            wanted={row}
            onExample={setBegun}
          />
        ) : (
          read.isError && (
            <p role="alert" className="text-sm">
              {t("page.self.unavailable", { name })}
            </p>
          )
        )}
        <CheckIn snapshot={snapshot} onAsk={lookIn} />
      </div>
      <GoesBy sessionId={sessionId} name={name} newest={newest} opened={row === "goes-by"} {...{ leave, openRow }} />
      <WorksWith name={name} heading={works}>
        <Lines
          snapshot={snapshot}
          jobs={jobs}
          row={row}
          back={works}
          leave={leave}
          ai={<OnlyHere snapshot={snapshot} />}
          tools={<Tools sessionId={sessionId} name={name} onLeave={leave(() => {})} />}
          costs={<ChatCost snapshot={snapshot} newest={newest} known={known} />}
        />
      </WorksWith>
      <MoveSection heinzel={sessionId} name={name} />
      <div className="mt-3">
        <LifecycleSection snapshot={snapshot} part="retire" />
      </div>
    </div>
  );
}

function WorksWith({
  name,
  heading,
  children,
}: Readonly<{ name: string; heading: RefObject<HTMLHeadingElement | null>; children: React.ReactNode }>) {
  const id = useId();
  return (
    <section aria-labelledby={id} className="flex flex-col gap-3">
      <h2 id={id} ref={heading} tabIndex={-1} className="text-base font-semibold outline-none">
        {t("customize.worksWith", { name })}
      </h2>
      {children}
    </section>
  );
}

/** A look at this chat every five minutes: the way to ask for it, or where it runs, the way to pause it. */
function CheckIn({ snapshot, onAsk }: Pick<TabProps, "snapshot"> & { onAsk: () => void }) {
  const status = snapshot.schedule?.status;
  if (status === "active" || status === "paused") return <LifecycleSection snapshot={snapshot} part="checkIn" />;
  if (status) return null; // proposed: its card is in the chat
  return (
    <Button type="button" className="min-h-11 self-start" onClick={onAsk}>
      <BellRing aria-hidden />
      {t("customize.lookIn")}
    </Button>
  );
}
