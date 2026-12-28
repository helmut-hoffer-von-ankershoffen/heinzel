// What stands in the tab "Now", beside the chat and on the Heinzel's page: how full its room is, what is at work, when
// it comes by itself and what it senses.
import { type ReactNode, useRef } from "react";
import { AtWork } from "@/crew/AtWork";
import { useAtWork } from "@/crew/works";
import { useHeinzelJobs } from "@/heinzel/jobs/queries";
import { seen } from "@/heinzel/jobs/words";
import { WhenItComes } from "@/heinzel/own/WhenItComes";
import { t } from "@/i18n";
import { Block, NotYet } from "../Block";
import type { Pays } from "../money";
import type { PartProps } from "../parts";
import { RoomView } from "../RoomView";
import type { ChatRoom, useRoomActions } from "../useRoom";
import { Senses } from "./Senses";

type Props = PartProps & {
  room: ChatRoom;
  actions: ReturnType<typeof useRoomActions>;
  pays: Pays;
  /** An answer is being written, so more may begin at any moment. */
  answering: boolean;
  /** Where its times are changed; null where they stand on the same page. */
  onTimes: (() => void) | null;
  /** Below the four, folded. */
  children?: ReactNode;
};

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

export function NowParts({ room, actions, pays, answering, onTimes, children, ...part }: Readonly<Props>) {
  const { sessionId, name } = part;
  return (
    <>
      <Block title={t("inside.mind", { name })}>
        {room.room ? (
          <RoomView
            sessionId={sessionId}
            name={name}
            room={room.room}
            actions={actions}
            pays={pays}
            newest={part.newest}
          />
        ) : (
          <NotYet read={room.read} failed={t("inside.mind.unread")} />
        )}
      </Block>
      <Working {...part} answering={answering} />
      {onTimes && (
        <Block title={t("inside.jobs")}>
          <WhenItComes sessionId={sessionId} onOpen={onTimes} />
        </Block>
      )}
      <Senses {...part} />
      {children}
    </>
  );
}
