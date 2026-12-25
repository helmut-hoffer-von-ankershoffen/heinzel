// The page of your Heinzels: say what you want done, and see each of them with its picture, its name and what it does
// next. With none yet only the message box stands here, and the first message makes the first Heinzel.
import { Plus } from "lucide-react";
import { useState } from "react";
import { useNavigate, useSearchParams } from "react-router";
import { useHeinzelmaennchen, useHeinzelSessions } from "@/api/queries";
import { defaultHeinzel, rememberedHeinzel } from "@/chat/defaultHeinzel";
import { MessageBox } from "@/chat/MessageBox";
import { Loaded, Page } from "@/components/common";
import { Button } from "@/components/ui/button";
import { HeinzelList } from "@/heinzel/HeinzelList";
import { NewHeinzelDraft, readNewDraft } from "@/heinzel/NewHeinzelDraft";
import { t } from "@/i18n";

export function Heinzelmaennchen() {
  const navigate = useNavigate();
  const [params, setParams] = useSearchParams();
  const files = useHeinzelmaennchen();
  const list = useHeinzelSessions();
  // `?create=1` (the chat switcher, the footer) opens the draft; a draft left in this tab comes back with the page.
  const wanted = params.has("create");
  const [kept, setKept] = useState(() => readNewDraft() !== null);
  const closeDraft = () => {
    setKept(false);
    if (!wanted) return;
    setParams(
      (current) => {
        const next = new URLSearchParams(current);
        next.delete("create");
        return next;
      },
      { replace: true },
    );
  };
  return (
    <Page title={t("heinzel.title")}>
      {(wanted || kept) && (
        <NewHeinzelDraft
          onCancel={closeDraft}
          // Replaces `?create=1`: the new Heinzel's conversation opens beside (on a phone: instead of) the page.
          onCreated={({ session_id: id }) => {
            setKept(false);
            navigate(`/heinzel?chat=${encodeURIComponent(id)}`);
          }}
        />
      )}
      <Loaded query={list}>
        {({ sessions = [] }) => {
          const id = defaultHeinzel(sessions, rememberedHeinzel());
          return (
            <>
              <MessageBox to={sessions.find((one) => one.session_id === id) ?? null} />
              <Loaded query={files}>
                {({ heinzelmaennchen }) => <HeinzelList sessions={sessions} files={heinzelmaennchen} />}
              </Loaded>
              {id && !wanted && !kept && (
                <Button type="button" variant="outline" className="min-h-11 self-start" onClick={() => setKept(true)}>
                  <Plus aria-hidden />
                  {t("oneChat.new")}
                </Button>
              )}
            </>
          );
        }}
      </Loaded>
    </Page>
  );
}
