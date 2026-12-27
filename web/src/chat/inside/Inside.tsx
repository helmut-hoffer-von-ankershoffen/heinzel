// The side panel of a chat, "Look inside": what this Heinzel has in mind, what it may use, which AI answers and what the
// chat has cost, in words. It stands beside the chat, never on its answers; on a phone it is a sheet from below that a
// finger takes away. Closed, it isn't there and reads nothing.
import {
  Activity,
  BellRing,
  Brain,
  ChartNoAxesCombined,
  Coins,
  Info,
  ListChecks,
  type LucideIcon,
  Puzzle,
  Search,
  X,
} from "lucide-react";
import { type ReactNode, useContext, useEffect, useId, useState } from "react";
import { useNavigate, useSearchParams } from "react-router";
import type { SchemaChatInside, SchemaSessionSnapshot } from "@/api/schema";
import { ChatDiagnostics, type Diagnostics } from "@/chat/ChatDiagnostics";
import type { ChatModel } from "@/chat/model/useChatModel";
import { clock, type Work } from "@/chat/WorkingLine";
import { Button } from "@/components/ui/button";
import { t } from "@/i18n";
import { Ai } from "./Ai";
import { Block, BlockHeading, NotYet, Row } from "./Block";
import { doingWords } from "./doing";
import { Frame } from "./Frame";
import { useChatInside } from "./facts";
import { BesideTabs } from "./InsideTabs";
import { whoPays } from "./money";
import { NowParts } from "./now/NowParts";
import { type InsideTab, PARAM, useBeside } from "./parts";
import { ChatPlaceContext, type InsideControl } from "./place";
import { SoFar } from "./SoFar";
import { Things } from "./Things";
import { Tools } from "./Tools";
import { type ChatRoom, useRoomActions } from "./useRoom";

type Turns = readonly { id: string; snapshot: Diagnostics }[];
type Props = {
  of: InsideControl;
  /** What it has in mind, as the sign in the message field shows it. */
  room: ChatRoom;
  /** What it runs on in this chat, as the button beside Send shows it. */
  model: ChatModel;
  sessionId: string;
  name: string;
  snapshot: SchemaSessionSnapshot | undefined;
  /** The answer that runs now. */
  work: Work | null;
  stopping?: boolean;
  /** What was measured of the turns in this window, for programmers. */
  turns: Turns;
  onSearch: () => void;
  onLog: () => void;
  onCheckIn?: () => void;
};

/** "Now: looks at your calendar, 0:03". */
function Now({ work, stopping }: { work: Work; stopping: boolean }) {
  const [now, setNow] = useState(Date.now);
  useEffect(() => {
    const timer = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(timer);
  }, []);
  return (
    <p className="flex items-center gap-3 border-b border-border px-4 py-3 text-sm">
      <Activity aria-hidden className="size-4 shrink-0 text-primary" />
      <span className="min-w-0 [overflow-wrap:anywhere]">
        {t("inside.now", { doing: doingWords(work, stopping), time: clock((now - work.began) / 1000) })}
      </span>
    </p>
  );
}

/** A line that unfolds what belongs to it; closed it isn't there and reads nothing. */
function Fold({ icon, title, children }: { icon: LucideIcon; title: string; children: ReactNode }) {
  const [open, setOpen] = useState(false);
  const heading = useId();
  return (
    <div className="flex flex-col">
      <Row
        icon={icon}
        title={<span id={heading}>{title}</span>}
        expanded={open}
        onClick={() => setOpen((was) => !was)}
      />
      {open && (
        <section aria-labelledby={heading} className="flex flex-col gap-2 pt-1 pb-3">
          <BlockHeading value={heading}>{children}</BlockHeading>
        </section>
      )}
    </div>
  );
}

/** What hz counts of this chat, read once somebody wants it. */
function Facts(props: { sessionId: string; newest: string; children: (facts: SchemaChatInside) => ReactNode }) {
  const read = useChatInside(props.sessionId, props.newest);
  return read.data ? props.children(read.data) : <NotYet read={read} failed={t("inside.failed")} />;
}

export function Inside(props: Readonly<Props>) {
  return props.of.open ? <Open {...props} /> : null;
}

function Open({
  of,
  room,
  model,
  sessionId,
  name,
  snapshot,
  work,
  stopping = false,
  turns,
  onSearch,
  onLog,
  onCheckIn,
}: Readonly<Props>) {
  const { panel } = useContext(ChatPlaceContext);
  const form = panel === "sheet" ? "sheet" : "column";
  const navigate = useNavigate();
  const [params] = useSearchParams();
  const { close } = of;
  const newest = snapshot?.messages?.at(-1)?.id ?? "";
  // What covers the chat makes room for what one goes to.
  const leave = (action: () => void) => () => {
    if (form !== "column") close();
    action();
  };
  const toPage = (tab?: InsideTab) =>
    leave(() => {
      // Beside the page the panel stays, but the focus goes along: a page takes it only from nobody. Where it stands in
      // the page's place, the shell takes it away for the page that comes.
      if (panel === "page") close();
      if (document.activeElement instanceof HTMLElement) document.activeElement.blur();
      const search = new URLSearchParams(params);
      if (tab) search.set(PARAM, tab);
      else search.delete(PARAM);
      void navigate({ pathname: `/heinzel/${sessionId}`, search: search.toString() });
    })();
  const tab = useBeside();
  const messages = snapshot?.messages ?? [];
  const pays = whoPays(messages);
  const roomActions = useRoomActions(
    sessionId,
    messages,
    leave(() => {}),
  );
  const part = {
    ...{ sessionId, name, newest, leave },
    retired: snapshot?.state === "retired",
    toAll: () => toPage(tab),
  };
  return (
    <Frame form={form} label={t("inside.title", { name })} opener={of.button} onClose={close}>
      <div className="chat-panel-header flex shrink-0 items-center gap-2 border-b border-border pr-2 pl-4">
        <h2 className="min-w-0 flex-1 truncate text-ui font-medium">{t("inside.title", { name })}</h2>
        <Button
          type="button"
          variant="ghost"
          size="icon"
          data-pane-action
          onClick={close}
          aria-label={t("inside.close.of", { name })}
          title={t("inside.close.of", { name })}
        >
          <X aria-hidden />
        </Button>
      </div>
      <BesideTabs
        {...part}
        now={
          <>
            {work && <Now work={work} stopping={stopping} />}
            <NowParts
              {...part}
              size="beside"
              room={room}
              actions={roomActions}
              pays={pays}
              answering={work !== null}
              onTimes={() => toPage()}
            >
              <Things sessionId={sessionId} newest={newest} />
              <Block title={t("inside.more")}>
                <div className="flex flex-col">
                  <Fold icon={Puzzle} title={t("inside.tools")}>
                    <Tools sessionId={sessionId} name={name} onLeave={leave(() => {})} />
                  </Fold>
                  <Fold icon={Brain} title={t("inside.ai")}>
                    <Facts sessionId={sessionId} newest={newest}>
                      {(facts) => (
                        <Ai
                          sessionId={sessionId}
                          name={name}
                          levels={facts.levels}
                          costs={snapshot?.costs}
                          pays={pays}
                          model={model}
                        />
                      )}
                    </Facts>
                  </Fold>
                  <Fold icon={Coins} title={t("inside.far")}>
                    <Facts sessionId={sessionId} newest={newest}>
                      {(facts) => <SoFar soFar={facts.so_far} costs={snapshot?.costs} pays={pays} />}
                    </Facts>
                  </Fold>
                  <Row icon={Search} title={t("inside.more.search")} onClick={leave(onSearch)} />
                  <Row icon={ListChecks} title={t("inside.more.log")} onClick={leave(onLog)} />
                  {onCheckIn && <Row icon={BellRing} title={t("inside.more.checkIn")} onClick={leave(onCheckIn)} />}
                  <Row icon={Info} title={t("inside.more.page", { name })} onClick={() => toPage()} />
                  <Fold icon={ChartNoAxesCombined} title={t("inside.more.numbers")}>
                    <ChatDiagnostics turns={turns} />
                  </Fold>
                </div>
              </Block>
            </NowParts>
          </>
        }
      />
    </Frame>
  );
}
