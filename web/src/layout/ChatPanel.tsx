// The app's chat (ADR 0157, 0045), beside or below every screen, Home included. Every chat is with a Heinzel (canvas
// "Chat sidebar redesign"): the panel opens the Heinzel in the link (`?chat=hz-…`, a notification's or a search's),
// else the one whose page is open, else the last one you talked to in this browser, else your first that is not
// retired; with none yet, the first message makes one. Its conversation lives in hz, so it survives a reload. There is no general chat any more: earlier
// general-chat sessions stay on disk untouched and unused (no migration, owner 2026-11-14).
import { useEffect, useRef, useSyncExternalStore } from "react";
import { useLocation, useSearchParams } from "react-router";
import { useHeinzelSessions } from "@/api/queries";
import { standing } from "@/api/standing";
import { defaultHeinzel, rememberedHeinzel } from "@/chat/defaultHeinzel";
import { FirstHeinzel } from "@/chat/FirstHeinzel";
import { largeIn, QUIETLY } from "@/chat/inside/parts";
import { BareHead } from "@/chat/inside/WayBack";
import { settleFirstHeinzel } from "@/chat/startRequest";
import { OneChat } from "@/chat/there/OneChat";
import { Button } from "@/components/ui/button";
import { useLeaving } from "@/heinzel/news";
import { t } from "@/i18n";
import { clearChatLink, isDurableSession } from "@/lib/chatIntent";
import { splash } from "@/splash/store";

export function ChatPanel({ onCollapse, beside = false }: { onCollapse: () => void; beside?: boolean }) {
  const { pathname } = useLocation();
  const [params, setParams] = useSearchParams();
  /** The address as it is now: the first start is confirmed late, and what was opened since then stays open. */
  const address = useRef(params);
  address.current = params;
  const linked = params.get("chat");
  // Where a Heinzel's large view is on the page, the chat is that Heinzel's: words meant for it never go to another one.
  const itsPage = largeIn(pathname);
  const durableId = linked && isDurableSession(linked) && (!itsPage || linked === itsPage) ? linked : null;
  // The list is read only without a link: it names the default Heinzel, or says there is none yet.
  const heinzels = useHeinzelSessions(durableId === null);
  // While the splash is up (hz isn't answering, or is restarting) it already says what is wrong: the panel's error is
  // then a status, not a second alert (role="alert" only for a new failure in this view).
  const splashUp = useSyncExternalStore(splash.subscribe, splash.get).phase !== "ready";
  const listed = (heinzels.data?.sessions?.length ?? 0) > 0;
  // Once any Heinzel is listed the first start is over: a request a lost answer left behind is settled here.
  useEffect(() => {
    if (listed) settleFirstHeinzel();
  }, [listed]);
  // Deleted for good from this very chat, it leaves the list at once; its chat holds what came of it until that is read.
  const last = useRef<string | null>(null);
  const stays = useLeaving(last.current);
  // One place and one key for the Heinzel's chat, linked or the default: when Start links the Heinzel the panel already
  // shows, it is the same chat, so nothing typed right after Start is lost to a fresh composer.
  const chat = (sessionId: string) => {
    last.current = sessionId;
    return <OneChat key={sessionId} sessionId={sessionId} onClose={onCollapse} />;
  };
  if (durableId) return chat(durableId);
  if (stays && last.current) return chat(last.current);
  if (heinzels.isPending)
    return (
      <>
        <BareHead />
        <p role="status" className="p-3 text-sm text-muted-foreground">
          {t("state.loading")}
        </p>
      </>
    );
  // A failed refresh of a list that is already here never takes the open chat away.
  if (heinzels.isError && !standing(heinzels).shown)
    return (
      <>
        <BareHead />
        <div role={splashUp ? "status" : "alert"} className="space-y-2 p-3 text-sm">
          <p>{t("oneChat.loadError")}</p>
          <Button type="button" variant="outline" onClick={() => void heinzels.refetch()}>
            {t("oneChat.retry")}
          </Button>
        </div>
      </>
    );
  const sessions = heinzels.data?.sessions ?? [];
  const here = sessions.some((one) => one.session_id === itsPage) ? itsPage : undefined;
  const fallback = here ?? defaultHeinzel(sessions, rememberedHeinzel());
  if (fallback) return chat(fallback);
  return (
    <FirstHeinzel
      onClose={onCollapse}
      boxBeside={beside && pathname === "/heinzel"}
      onCreated={(sessionId) =>
        setParams(
          () => {
            const next = new URLSearchParams(address.current);
            clearChatLink(next);
            next.set("chat", sessionId);
            return next;
          },
          // At once: the list may show the chat first, and a press there would go on from an address without it.
          // Quietly: who has gone back to the page since is not taken to the chat again.
          { flushSync: true, state: QUIETLY },
        )
      }
    />
  );
}
