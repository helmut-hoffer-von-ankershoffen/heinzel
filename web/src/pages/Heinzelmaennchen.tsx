// The page of your Heinzels: say what you want done, and see each of them with its picture, its name and what it does
// next. With none yet only the message box stands here, and the first message makes the first Heinzel. "New Heinzel"
// (`?create=1`, also from the chat's switcher and the footer) puts the box for another one in its place.
import { CalendarClock, Plus, X } from "lucide-react";
import { useState } from "react";
import { useNavigate } from "react-router";
import { useHeinzelmaennchen, useHeinzelSessions } from "@/api/queries";
import { defaultHeinzel, rememberedHeinzel } from "@/chat/defaultHeinzel";
import { Talks } from "@/chat/inside/crew/Talks";
import { MessageBox } from "@/chat/MessageBox";
import { Loaded, Page } from "@/components/common";
import { Button } from "@/components/ui/button";
import { HeinzelList } from "@/heinzel/HeinzelList";
import { freshColours, type Look, newcomer } from "@/heinzel/surprise";
import { t } from "@/i18n";
import { useSearchParams } from "@/lib/address";

/** Nobody is made before the first message, so leaving it leaves nothing behind. */
function Another({ names, looks, onClose }: { names: string[]; looks: Partial<Look>[]; onClose: () => void }) {
  const [fresh] = useState(() => {
    const one = newcomer(names);
    // In colours nobody wears yet, so that it is told apart at a glance.
    const { hat, shirt } = freshColours(looks);
    return { ...one, look: { ...one.look, hat, shirt } };
  });
  return (
    <section aria-label={t("oneChat.new")} className="flex flex-col gap-3 rounded-xl border border-border bg-card p-4">
      <MessageBox to={null} fresh={fresh} opened />
      <Button type="button" className="min-h-11 self-start" onClick={onClose}>
        <X aria-hidden />
        {t("messageBox.notNow")}
      </Button>
    </section>
  );
}

export function Heinzelmaennchen() {
  const [params, setParams] = useSearchParams();
  const navigate = useNavigate();
  const files = useHeinzelmaennchen();
  const list = useHeinzelSessions();
  const create = (wanted: boolean) =>
    setParams(
      (current) => {
        const next = new URLSearchParams(current);
        if (wanted) next.set("create", "1");
        else next.delete("create");
        return next;
      },
      { replace: true },
    );
  return (
    <Page title={t("heinzel.title")}>
      <Loaded query={list}>
        {({ sessions = [] }) => {
          const id = defaultHeinzel(sessions, rememberedHeinzel());
          const another = id !== null && params.has("create");
          return (
            <>
              {another ? (
                <Another
                  names={sessions.map(({ name }) => name)}
                  looks={sessions.map(({ appearance }) => appearance ?? {})}
                  onClose={() => create(false)}
                />
              ) : (
                <MessageBox to={sessions.find((one) => one.session_id === id) ?? null} />
              )}
              <Loaded query={files}>
                {({ heinzelmaennchen }) => <HeinzelList sessions={sessions} files={heinzelmaennchen} />}
              </Loaded>
              {sessions.length > 1 && <Talks heinzel={null} size="page" />}
              {id && !another && (
                <div className="flex flex-wrap gap-2">
                  <Button type="button" variant="outline" className="min-h-11" onClick={() => create(true)}>
                    <Plus aria-hidden />
                    {t("oneChat.new")}
                  </Button>
                  <Button
                    type="button"
                    variant="outline"
                    className="min-h-11"
                    onClick={() => navigate("/heinzel/week")}
                  >
                    <CalendarClock aria-hidden />
                    {t("week.title")}
                  </Button>
                </div>
              )}
            </>
          );
        }}
      </Loaded>
    </Page>
  );
}
