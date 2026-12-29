import type { SchemaSessionMessage } from "@/api/schema";
import { HadWindow } from "@/chat/answer/HadWindow";
import type { DurableChat } from "@/chat/DurableSession";
import { HeinzelHeader } from "@/chat/HeinzelHeader";
import { SmallInside } from "@/chat/inside/SmallInside";
import { ModelWindow } from "@/chat/model/ModelWindow";
import { StopSaid } from "@/chat/TurnEnding";

const NONE: SchemaSessionMessage[] = [];

/** The top of a chat: who it is with and what it does now, the place for what is inside it, and its model. */
export function SessionHead({ chat }: { chat: DurableChat }) {
  const {
    busy,
    handedOver,
    headWaits,
    heinzelName,
    inside,
    lastMessage,
    look,
    model,
    nameButton,
    onClose,
    ownWaits,
    query,
    sessionId,
    openSearch,
    stopping,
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
        nameButton={nameButton}
        onSearch={openSearch && (() => openSearch())}
        onClose={onClose}
      />
      <SmallInside of={inside} sessionId={sessionId} name={heinzelName} />
      <ModelWindow of={model} name={heinzelName} messages={query.data?.messages ?? NONE} />
      <HadWindow sessionId={sessionId} name={heinzelName} messages={query.data?.messages ?? NONE} />
      <StopSaid stopping={stopping} last={lastMessage} />
    </>
  );
}
