import type { SchemaSessionMessage } from "@/api/schema";
import { HadWindow } from "@/chat/answer/HadWindow";
import type { DurableChat } from "@/chat/DurableSession";
import { HeinzelHeader } from "@/chat/HeinzelHeader";
import { Inside } from "@/chat/inside/Inside";
import { RoomWindow } from "@/chat/inside/RoomWindow";
import { ModelWindow } from "@/chat/model/ModelWindow";
import { TOOL_LOG_ALL, ToolLog } from "@/chat/ToolLog";
import { StopSaid } from "@/chat/TurnEnding";

const NONE: SchemaSessionMessage[] = [];

/** The top of a chat: who it is with and what it does now, its side panel, and what can be opened from there. */
export function SessionHead({ chat }: { chat: DurableChat }) {
  const {
    activity,
    activityLimit,
    answers,
    busy,
    diagnostics,
    handedOver,
    headWaits,
    heinzelName,
    inputSnapshots,
    inside,
    lastMessage,
    look,
    model,
    onClose,
    openCheckIn,
    ownWaits,
    query,
    room,
    sessionId,
    setActivityLimit,
    setSearchOpen,
    setToolLogOpen,
    stopping,
    toolLogOpen,
    work,
  } = chat;
  return (
    <>
      <HeinzelHeader
        sessionId={sessionId}
        name={heinzelName}
        look={look}
        busy={busy || handedOver !== null}
        asks={ownWaits === "failed" || headWaits === "failed"}
        locked={busy}
        work={work}
        stopping={stopping}
        schedule={query.data?.schedule?.status ?? "none"}
        inside={inside}
        onClose={onClose}
      />
      <Inside
        of={inside}
        room={room}
        model={model}
        sessionId={sessionId}
        name={heinzelName}
        snapshot={query.data}
        work={work}
        stopping={stopping}
        turns={diagnostics}
        onSearch={() => setSearchOpen(true)}
        onLog={() => setToolLogOpen(true)}
        onCheckIn={query.data ? openCheckIn : undefined}
      />
      <ModelWindow of={model} name={heinzelName} messages={query.data?.messages ?? NONE} />
      <RoomWindow of={room} sessionId={sessionId} name={heinzelName} messages={query.data?.messages ?? NONE} />
      <HadWindow sessionId={sessionId} name={heinzelName} messages={query.data?.messages ?? NONE} />
      {toolLogOpen && (
        <ToolLog
          items={activity.isError ? null : activity.data?.items}
          limit={activityLimit}
          onMore={() => setActivityLimit(TOOL_LOG_ALL)}
          reads={inputSnapshots.isError ? null : inputSnapshots.data?.items}
          answers={answers}
          onClose={() => setToolLogOpen(false)}
        />
      )}
      <StopSaid stopping={stopping} last={lastMessage} />
    </>
  );
}
