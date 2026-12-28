import { useQuery } from "@tanstack/react-query";
import { Bot, ChevronRight, MessageSquare, Plus, RefreshCw } from "lucide-react";
import { Fragment, useContext } from "react";
import { useSearchParams } from "react-router";
import { api, type SchemaSessionSummary, unwrap } from "@/api/client";
import { keys } from "@/api/keys";
import { FooterItem, type State } from "@/components/FooterItem";
import { HeinzelAvatar } from "@/components/HeinzelAvatar";
import { PaneAction, PaneLeave } from "@/components/PaneActions";
import { NavRow } from "@/components/ui/nav-row";
import { ActivityFace } from "@/heinzel/ActivityFace";
import { sessionWord } from "@/heinzel/activity";
import { appearanceLook } from "@/heinzel/look";
import { t } from "@/i18n";
import { createDraftPath, useOpenChat } from "@/lib/chatIntent";

/** The clock of the list, on every page: what another device, the CLI or another Heinzel changed comes with it. */
const useDurableHeinzels = () =>
  useQuery({
    queryKey: keys.heinzel.sessions,
    queryFn: () => unwrap(api.GET("/heinzel/sessions")),
    refetchInterval: 30_000,
    refetchOnWindowFocus: "always", // who comes back sees how each one is now, not how it was half a minute ago
    retry: false,
  });

/** One Heinzel of the pane; a press on the whole row closes the pane and opens the chat with exactly this one. */
function SessionRow({ session, onOpen }: Readonly<{ session: SchemaSessionSummary; onOpen: (id: string) => void }>) {
  const leave = useContext(PaneLeave);
  const word = sessionWord(session);
  return (
    <NavRow
      className="w-full gap-2 px-1.5 py-1"
      // It holds the visible words, name and state, so that who speaks to the screen can say what they see.
      aria-label={`${t("durable.chatWith", { name: session.name })}, ${word}`}
      onClick={() => {
        // First the pane: what it hands back on closing must not take the focus from the chat.
        leave?.();
        onOpen(session.session_id);
      }}
    >
      <ActivityFace
        appearance={session.appearance}
        activity={session.activity}
        mood={session.mood}
        className="size-6 shrink-0 overflow-hidden"
      />
      <span className="min-w-0 flex-1 truncate">{session.name}</span>{" "}
      <span className="shrink-0 text-xs text-muted-foreground">{word}</span>
      <ChevronRight aria-hidden className="size-4 shrink-0 text-muted-foreground" />
    </NavRow>
  );
}

export function DurableHeinzelStatus() {
  const openChat = useOpenChat();
  const query = useDurableHeinzels();
  const [params] = useSearchParams();
  const sessions = query.isError ? undefined : query.data?.sessions;
  const count = sessions?.length;
  const active = sessions?.filter((session) => session.state === "awake").length;
  const paused = sessions?.filter((session) => session.state === "paused").length;
  const attention = sessions?.filter((session) => session.state === "waiting").length;
  const proposed = sessions?.filter((session) => session.state === "proposed").length;
  const asleep = sessions?.filter((session) => session.state === "asleep").length;
  const retired = sessions?.filter((session) => session.state === "retired").length;
  const state: State = query.isError ? "bad" : "off";
  const label = t("nav.heinzelmaennchen");

  return (
    <FooterItem
      label={label}
      triggerLabel={`${count ?? (query.isError ? "?" : "…")} ${label}`}
      state={state}
      content={
        <span aria-hidden className="inline-flex items-center gap-0.5 font-mono text-xs tabular-nums">
          {sessions?.length ? (
            // Up to three faces say whose they are; the number says how many.
            <span className="inline-flex -space-x-1.5">
              {sessions.slice(0, 3).map((session) => (
                <HeinzelAvatar
                  key={session.session_id}
                  view="bust"
                  {...appearanceLook(session.appearance)}
                  className="size-4 overflow-hidden"
                />
              ))}
            </span>
          ) : (
            <Bot className="size-4" />
          )}
          {count ?? (query.isError ? "?" : "…")}
        </span>
      }
      actions={
        <>
          {query.isError ? (
            <PaneAction
              icon={RefreshCw}
              spinning={query.isFetching}
              refreshFailed={query.isError}
              disabled={query.isFetching}
              onClick={() => void query.refetch()}
            >
              {t("error.retry")}
            </PaneAction>
          ) : !query.isPending && !sessions?.length ? (
            // The page's draft asks for a name and a look first; nothing exists until it is saved.
            <PaneAction icon={Plus} to={createDraftPath(params)}>
              {t("durable.create")}
            </PaneAction>
          ) : null}
          <PaneAction icon={MessageSquare} to="/">
            {t("durable.openChat")}
          </PaneAction>
        </>
      }
    >
      <div className="space-y-2 px-1.5 pb-1.5">
        {query.isPending ? (
          <p role="status">{t("state.loading")}</p>
        ) : query.isError ? (
          <p role="status">{t("health.failed")}</p>
        ) : sessions?.length ? (
          <>
            <p>{t(count === 1 ? "durable.countOne" : "durable.count", { count: count ?? 0 })}</p>
            <ul aria-label={t("chat.personalSessions")} className="-mx-1 max-h-60 space-y-0.5 overflow-y-auto p-1">
              {sessions.map((session) => (
                <li key={session.session_id}>
                  <SessionRow session={session} onOpen={openChat} />
                </li>
              ))}
            </ul>
            <dl className="grid grid-cols-2 gap-x-3 gap-y-1 text-xs">
              {[
                { word: "Active", number: active },
                { word: "Paused", number: paused },
                { word: "Needs attention", number: attention },
                { word: "Proposed", number: proposed },
                { word: "Asleep", number: asleep },
                { word: "Retired", number: retired },
              ]
                .filter(({ number }) => number)
                .map(({ word, number }) => (
                  <Fragment key={word}>
                    <dt>{word}</dt>
                    <dd>{number}</dd>
                  </Fragment>
                ))}
            </dl>
          </>
        ) : (
          <p>{t("durable.none")}</p>
        )}
      </div>
    </FooterItem>
  );
}
