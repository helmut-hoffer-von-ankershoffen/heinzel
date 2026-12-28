// The first start when every chat is with a Heinzel (ADR 0157): with no Heinzel yet the chat shows the message box, and
// the first message makes one. Who wants to choose first finds "Meet your first Heinzelmännchen" (canvas boards 1, 17,
// 17b and 18) behind a quiet button: name, look, mission. The same form is step 7 of the onboarding.
import { X } from "lucide-react";
import { useContext, useState } from "react";
import { Button } from "@/components/ui/button";
import { t } from "@/i18n";
import { ChatPlaceContext } from "./inside/place";
import { WayBack } from "./inside/WayBack";
import { MeetHeinzel } from "./MeetHeinzel";
import { MessageBox } from "./MessageBox";

export function FirstHeinzel({
  onCreated,
  onClose,
  boxBeside,
}: {
  onCreated: (sessionId: string) => void;
  onClose: () => void;
  /** The page beside it shows the message box already: one is enough. */
  boxBeside: boolean;
}) {
  const { back } = useContext(ChatPlaceContext);
  const [choosing, setChoosing] = useState(false);
  return (
    <div className="flex h-full flex-col">
      <div className="chat-panel-header flex h-12 shrink-0 items-center border-b border-border px-2">
        <WayBack />
        <span className="flex-1" />
        {!back && (
          <Button
            type="button"
            variant="ghost"
            size="icon"
            data-pane-action
            onClick={onClose}
            aria-label={t("chat.collapse")}
            title={t("chat.collapse")}
          >
            <X aria-hidden />
          </Button>
        )}
      </div>
      <div className="flex min-h-0 flex-1 flex-col gap-4 overflow-y-auto p-6">
        {choosing ? (
          <div className="flex flex-col items-center gap-4">
            <h2 className="text-center text-xl font-semibold">{t("oneChat.meet")}</h2>
            <MeetHeinzel onCreated={onCreated} />
          </div>
        ) : boxBeside ? (
          <p className="text-sm text-muted-foreground">{t("oneChat.answersHere")}</p>
        ) : (
          <MessageBox to={null} focuses />
        )}
        <Button
          type="button"
          variant="ghost"
          className="min-h-11 self-start px-0 text-muted-foreground"
          onClick={() => setChoosing(!choosing)}
        >
          {t(choosing ? "oneChat.sayInstead" : "oneChat.chooseFirst")}
        </Button>
      </div>
    </div>
  );
}
