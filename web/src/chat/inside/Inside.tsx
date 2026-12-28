// "Inside NAME": what this Heinzel does now, what it has done, whom it talks with, and all that can be changed about it
// (ADR 0242). One view: small beside the chat, where it goes on while one talks, or large in the page's place. What
// keeps the Heinzel from working is said once, above the tabs, with the one press that helps.
import { useQuery } from "@tanstack/react-query";
import { Maximize2, MessageCircle, PanelRight, X } from "lucide-react";
import { useEffect } from "react";
import { useLocation, useSearchParams } from "react-router";
import { keys } from "@/api/keys";
import { useHeinzelSessions } from "@/api/queries";
import type { SchemaSessionSnapshot } from "@/api/schema";
import { readSession, sharedSession } from "@/chat/sessionQuery";
import { Button } from "@/components/ui/button";
import { turnMark, useReadAfterTurns } from "@/heinzel/afterTurns";
import { t } from "@/i18n";
import { cn } from "@/lib/utils";
import { Block } from "./Block";
import type { Known } from "./known";
import {
  askFor,
  atPart,
  type InsideTab,
  largeIn,
  OPEN,
  openBeside,
  type Part,
  type PartProps,
  QUIETLY,
  syncBeside,
  tabIn,
  useAsked,
  useBeside,
  useBesideRow,
} from "./parts";
import { setInside } from "./place";
import { Stopped } from "./Stopped";
import { InsideTabs } from "./Tabs";

type Props = {
  sessionId: string;
  size: PartProps["size"];
  /** What its open chat knows; null while no chat with it is open. */
  known: Known | null;
  /** The chat is on the screen: it says some things itself, and its messages can be shown. */
  chatSeen: boolean;
  /** It covers the chat. */
  sheet: boolean;
  makeLarge: ((tab: InsideTab) => void) | null;
  makeSmall: (() => void) | null;
  onClose: () => void;
  /** Large only: the way to the chat. */
  toChat: (() => void) | null;
  /** Large only: another tab in its address. */
  go: ((tab: InsideTab, part?: Part) => void) | null;
};

function Sign({
  icon: Icon,
  label,
  title,
  onClick,
}: {
  icon: typeof X;
  label: string;
  title: string;
  onClick: () => void;
}) {
  return (
    <Button
      type="button"
      variant="ghost"
      size="icon"
      data-pane-action
      className="shrink-0"
      aria-label={label}
      title={title}
      onClick={onClick}
    >
      <Icon aria-hidden />
    </Button>
  );
}

function Loaded({ snapshot, ...props }: Readonly<Props & { snapshot: SchemaSessionSnapshot }>) {
  const { sessionId, size, known, chatSeen, sheet, makeLarge, go } = props;
  const large = size === "page";
  const retired = snapshot.state === "retired";
  const { pathname } = useLocation();
  const [params, setParams] = useSearchParams();
  const [tabBeside, rowBeside] = [useBeside(), useBesideRow()];
  // On the way back from it the address is another page's already, and says nothing of a tab.
  const named = large && largeIn(pathname) === sessionId;
  const tab = retired ? "done" : named ? tabIn(params) : tabBeside;
  const row = named ? params.get(OPEN) : rowBeside;
  // One open tab for both sizes: small, it goes on where the large one was.
  useEffect(() => {
    if (named && !retired) syncBeside(tab, row);
  }, [named, retired, tab, row]);
  // Of a retired one there is no part to go to, and nobody else must take the wish for one later.
  const asked = useAsked() !== null;
  useEffect(() => {
    if (retired && asked) askFor(null);
  }, [retired, asked]);
  const summary = useHeinzelSessions(true).data?.sessions?.find((one) => one.session_id === sessionId);
  useReadAfterTurns(summary && turnMark(summary), [
    { queryKey: keys.heinzel.ownSchedule(sessionId) },
    { queryKey: keys.heinzel.jobs(sessionId) },
  ]);
  const open = (next: InsideTab) => (go ? go(next) : openBeside(next));
  /** "Customize" with one thing of it open. */
  const openRow = (what: string) => {
    if (!large) return openBeside("customize", null, what);
    setParams((now) => atPart(now, [[OPEN, what]]), { replace: true, state: QUIETLY, preventScrollReset: true });
  };
  const part: PartProps = {
    ...{ sessionId, name: snapshot.name, size, retired },
    newest: snapshot.messages?.at(-1)?.id ?? "",
    // What covers the chat makes room for what one goes to.
    leave: (action) => () => {
      if (sheet) setInside(false);
      action();
    },
    toAll: makeLarge && (() => makeLarge(tab)),
  };
  return (
    <InsideTabs
      {...{ part, snapshot, summary, known, chatSeen, tab, row, openRow }}
      onOpen={open}
      above={<Stopped {...{ snapshot, chatSeen, openRow }} customizes={tab === "customize"} />}
    />
  );
}

export function Inside(props: Readonly<Props>) {
  const { sessionId, size, chatSeen, makeLarge, makeSmall, onClose, toChat } = props;
  const large = size === "page";
  const read = useQuery({
    queryKey: keys.heinzel.session(sessionId),
    queryFn: () => readSession(sessionId),
    structuralSharing: sharedSession,
    retry: false,
  });
  const snapshot = read.data?.session_id === sessionId ? read.data : undefined;
  const name = snapshot?.name ?? "";
  const title = t("inside.title", { name: name || t("durable.title") });
  const besideTab = useBeside();
  const Title = large ? "h1" : "h2";
  return (
    <div
      data-inside-view=""
      data-size={size}
      className={cn(
        "@container flex flex-col",
        // Isolated: where the chat has the whole screen, the head that stays at the top must not show through it.
        large ? "isolate mx-auto min-h-full w-full max-w-3xl" : "min-h-0 flex-1 bg-background",
      )}
    >
      <div
        data-inside-head=""
        // Large, it scrolls with the page, and its buttons and the tabs stay at the top all the same.
        className={cn(
          "flex shrink-0 items-center gap-1 pr-2 pl-4",
          large ? "sticky top-0 z-10 h-12 bg-background" : "chat-panel-header border-b border-border",
        )}
      >
        <Title
          data-inside-title=""
          tabIndex={-1}
          data-focus-quiet=""
          className={cn(
            "min-w-0 flex-1 truncate outline-none",
            large ? "text-lg font-semibold" : "text-ui font-medium",
          )}
        >
          {title}
        </Title>
        {toChat && !chatSeen && (
          <Button type="button" variant="ghost" size="sm" data-pane-action className="shrink-0" onClick={toChat}>
            <MessageCircle aria-hidden />
            {makeSmall ? t("inside.write", { name }) : t("inside.toChat")}
          </Button>
        )}
        {makeLarge && (
          <Sign
            icon={Maximize2}
            label={t("inside.large")}
            title={t("inside.large")}
            onClick={() => makeLarge(besideTab)}
          />
        )}
        {makeSmall && (
          <Sign icon={PanelRight} label={t("inside.small")} title={t("inside.small")} onClick={makeSmall} />
        )}
        <Sign
          icon={X}
          label={t("inside.close.of", { name: name || t("durable.title") })}
          title={t("inside.close")}
          onClick={onClose}
        />
      </div>
      {snapshot ? (
        <Loaded {...props} snapshot={snapshot} />
      ) : (
        <Block title={title}>
          <p role={read.isError ? "alert" : "status"} className="text-sm">
            {t(read.isError ? "inside.failed" : "state.loading")}
          </p>
        </Block>
      )}
    </div>
  );
}
