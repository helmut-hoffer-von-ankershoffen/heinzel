// What a command or a sub-Heinzel was told and what came of it, read as it grows.

import { useEffect, useLayoutEffect, useRef } from "react";
import type { SchemaDoneCommand } from "@/api/schema";
import { CONVERSATION, showInChat } from "@/chat/showInChat";
import { Reading } from "@/chat/steps/Reading";
import { useSay } from "@/chat/steps/talk";
import { commandWords } from "@/chat/steps/words";
import { t } from "@/i18n";
import { Kept, Older, Quiet } from "./Pieces";
import { useWork } from "./read";

/** So far from its end the box still counts as being there; less than one line. */
const SLACK = 8;

/**
 * What a command prints is read from its end, where the newest line stands and most often an error: the box opens there,
 * and stays there as it grows until the person scrolls up in it, or asks for earlier lines. Whoever saw the lower edge
 * of the box in the talk still does when it gets taller. `parts`: how many pieces of a long output are there.
 */
function useItsEnd(text: string, parts: number, on: boolean) {
  const place = useRef<HTMLDivElement>(null);
  const box = useRef<HTMLElement>(null);
  const follows = useRef(true);
  const was = useRef({ parts, long: 0, tall: 0, drawn: false });
  // biome-ignore lint/correctness/useExhaustiveDependencies: whenever there is more to see
  useLayoutEffect(() => {
    if (!on) return;
    const [inner, before] = [box.current, was.current];
    if (inner && before.drawn && parts > before.parts) {
      // The earlier lines come above the one that was the first, and that one stays in view under them.
      follows.current = false;
      inner.scrollTop = Math.max(0, inner.scrollHeight - before.long - inner.clientHeight * 0.75);
    } else if (inner && follows.current) inner.scrollTop = inner.scrollHeight;
    const outer = place.current;
    const talk = outer?.closest(`[${CONVERSATION}]`);
    const tall = outer?.offsetHeight ?? 0;
    if (outer && talk && before.drawn && tall > before.tall && follows.current) {
      const saw = outer.getBoundingClientRect().top + before.tall <= talk.getBoundingClientRect().bottom;
      if (saw) showInChat(outer);
    }
    was.current = { parts, long: inner?.scrollHeight ?? 0, tall, drawn: outer !== null };
  }, [text, parts, on]);
  const onScroll = () => {
    const inner = box.current;
    if (inner) follows.current = inner.scrollHeight - inner.scrollTop - inner.clientHeight <= SLACK;
  };
  return { place, box, onScroll };
}

export function Printed({ read, helper = false }: Readonly<{ read: ReturnType<typeof useWork>; helper?: boolean }>) {
  const say = useSay();
  const parts = (read.data?.pages ?? []).flatMap(({ opened }) => opened ?? []);
  const [last] = parts;
  const text = parts
    .map((part) => part.text)
    .reverse()
    .join("\n");
  const { place, box, onScroll } = useItsEnd(text, parts.length, !helper);
  if (!last) return null;
  return (
    <>
      {last.line && (
        <Kept title={helper ? t("done.work.task") : say("steps.line")} mono={!helper}>
          {last.line}
        </Kept>
      )}
      {last.outside && <Quiet>{say("steps.outside")}</Quiet>}
      <Older read={read} label={say("steps.earlier")} />
      {helper ? (
        text ? (
          <Kept title={t("done.work.answer")} mono={false}>
            {text}
          </Kept>
        ) : (
          !last.running && <Quiet>{t("done.work.noAnswer")}</Quiet>
        )
      ) : (
        <div ref={place} className="min-w-0">
          {text ? (
            <Kept title={say("steps.printed")} box={box} onScroll={onScroll}>
              {text}
            </Kept>
          ) : (
            <Quiet>{say(last.running ? "steps.silentYet" : "steps.silent")}</Quiet>
          )}
        </div>
      )}
      {!last.whole && <Quiet>{t("done.cut")}</Quiet>}
      {parts.some(({ hidden }) => hidden) && <Quiet>{say("steps.hidden")}</Quiet>}
    </>
  );
}

/** One command of a call. `went`: with its name and how it stands, for the call started more than this one. */
export function Command({
  sessionId,
  id,
  went,
  onRead,
}: Readonly<{
  sessionId: string;
  id: string;
  went?: SchemaDoneCommand | undefined;
  /** It has been read, so there is more of the step to see. */
  onRead: (id: string) => void;
}>) {
  const say = useSay();
  const read = useWork(sessionId, id);
  const last = read.data?.pages[0]?.opened;
  const there = Boolean(last);
  useEffect(() => {
    if (there) onRead(id);
  }, [there, id, onRead]);
  if (!last) return <Reading read={read} />;
  return (
    <div className="flex min-w-0 flex-col gap-3">
      {went && (
        <p className="text-xs [overflow-wrap:anywhere]">
          {last.name && <span className="font-medium">{last.name}</span>}
          <span className="text-muted-foreground">
            {last.name && " · "}
            {commandWords(say, went)}
          </span>
        </p>
      )}
      <Printed read={read} />
    </div>
  );
}
