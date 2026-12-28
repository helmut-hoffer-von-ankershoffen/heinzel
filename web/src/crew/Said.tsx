// What was said, oldest first: who, the words, and the time when one looks at it. For a topic and for a talk of two.
import { MessageTime } from "@/chat/MessageTime";
import { t } from "@/i18n";
import { type Known, Who } from "./CrewTalk";
import type { CrewMessage } from "./types";

type Props = { messages: CrewMessage[]; zone: string; known: Known };

export function Said({ messages, zone, known }: Readonly<Props>) {
  return (
    <ul className="flex flex-col gap-1">
      {messages.map((one, index) => (
        <li key={one.message_id} data-topic-message={one.by ? "heinzel" : "you"}>
          <MessageTime at={one.at} own={false} tabbable={index === messages.length - 1} zone={zone}>
            <div className="flex min-w-0 flex-col gap-1">
              <div className="flex text-sm">
                {one.by ? <Who one={one.by} known={known} /> : <span className="font-medium">{t("crew.you")}</span>}
              </div>
              <p className="whitespace-pre-wrap text-sm [overflow-wrap:anywhere]">{one.text || t("crew.lost")}</p>
            </div>
          </MessageTime>
        </li>
      ))}
    </ul>
  );
}
