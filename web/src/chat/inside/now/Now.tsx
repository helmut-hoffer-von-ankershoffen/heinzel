// The tab "Now" on a Heinzel's own page, where no chat hands over what it knows: it reads its talk itself.
import { useQuery } from "@tanstack/react-query";
import type { SchemaSessionMessage } from "@/api/schema";
import { useConversationBusy } from "@/chat/conversationBusy";
import { sessionOptions } from "@/chat/sessionQuery";
import { whoPays } from "../money";
import type { PartProps } from "../parts";
import { useRoom, useRoomActions } from "../useRoom";
import { NowParts } from "./NowParts";

const NONE: SchemaSessionMessage[] = [];

export default function Now(part: Readonly<PartProps>) {
  const { sessionId, leave } = part;
  const answering = useConversationBusy(sessionId);
  const session = useQuery(sessionOptions(sessionId));
  const messages = session.data?.messages ?? NONE;
  const room = useRoom(sessionId, messages, true);
  const actions = useRoomActions(
    sessionId,
    messages,
    leave(() => {}),
    true,
  );
  return <NowParts {...part} {...{ room, actions, answering }} pays={whoPays(messages)} onTimes={null} />;
}
