// The window of the sign in the message field: what the Heinzel has in mind. On a phone a sheet from below.
import type { SchemaSessionMessage } from "@/api/schema";
import { t } from "@/i18n";
import { useWidth } from "@/lib/useWidth";
import { Frame, SHEET } from "./Frame";
import { whoPays } from "./money";
import { RoomView } from "./RoomView";
import { type ChatRoom, useRoomActions } from "./useRoom";

const WINDOW = { current: null };
type Props = { of: ChatRoom; sessionId: string; name: string; messages: readonly SchemaSessionMessage[] };

export function RoomWindow(props: Readonly<Props>) {
  return props.of.open && props.of.room ? <Open {...props} /> : null;
}

function Open({ of, sessionId, name, messages }: Readonly<Props>) {
  const form = useWidth(WINDOW) < SHEET ? "sheet" : "above";
  const actions = useRoomActions(sessionId, messages, of.close);
  const title = t("inside.mind", { name });
  return (
    <Frame form={form} label={title} opener={of.button} onClose={of.close} fits>
      <div className="flex min-h-0 flex-col gap-2 overflow-y-auto overscroll-contain px-4 pt-3 pb-4">
        <h2 className="text-ui font-medium">{title}</h2>
        {of.room && (
          <RoomView
            sessionId={sessionId}
            name={name}
            room={of.room}
            actions={actions}
            pays={whoPays(messages)}
            newest={messages.at(-1)?.id}
          />
        )}
      </div>
    </Frame>
  );
}
