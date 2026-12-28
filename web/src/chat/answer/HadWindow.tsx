// What a Heinzel had in mind when it gave one answer: the same parts and the same reading view as for what it has in mind
// now, as far as hz has kept it. It is there only while somebody looks, and only its person sees it.
import { useQuery } from "@tanstack/react-query";
import { X } from "lucide-react";
import { useEffect, useRef } from "react";
import { api, unwrap } from "@/api/client";
import { keys } from "@/api/keys";
import type { SchemaSessionMessage } from "@/api/schema";
import { NotYet } from "@/chat/inside/Block";
import { Frame, SHEET } from "@/chat/inside/Frame";
import { Bar, isFilled, Part, Thing } from "@/chat/inside/PartLines";
import { firstWords, kilo, type RoomItem } from "@/chat/inside/room";
import { useReadingPath } from "@/chat/reading/path";
import { backTo, Reading } from "@/chat/reading/Reading";
import { Button } from "@/components/ui/button";
import { t } from "@/i18n";
import { fullMoment } from "@/lib/dayTime";
import { useWidth } from "@/lib/useWidth";
import { type Asked, showHad, useHad } from "./had";

const WINDOW = { current: null };
type Props = { sessionId: string; name: string; messages: readonly SchemaSessionMessage[] };

export function HadWindow(props: Readonly<Props>) {
  const asked = useHad(props.sessionId);
  return asked && <Open key={asked.turnId} asked={asked} {...props} />;
}

const close = () => showHad(null);

function Open({ asked, sessionId, name, messages }: Props & { asked: Asked }) {
  const form = useWidth(WINDOW) < SHEET ? "sheet" : "above";
  const { turnId } = asked;
  const path = useReadingPath();
  const list = useRef<HTMLDivElement>(null);
  const { left, at } = path;
  useEffect(() => {
    if (left && at === null) backTo(list.current, left);
  }, [left, at]);
  useEffect(() => close, []); // another chat, or none
  const read = useQuery({
    queryKey: keys.heinzel.room.had(sessionId, turnId),
    queryFn: () =>
      unwrap(api.GET("/heinzel/answer-context", { params: { query: { session_id: sessionId, turn_id: turnId } } })),
    retry: false,
  });
  const had = read.data;
  const things = {
    name,
    text: (id: string) => firstWords(messages.find((message) => message.id === id)?.text ?? ""),
    onRead: (item: RoomItem, among: readonly RoomItem[]) =>
      path.open(
        item.ref ?? "",
        among.flatMap(({ ref }) => ref ?? []),
      ),
  };
  const parts = (had?.parts ?? []).filter(isFilled);
  const all = parts.reduce((sum, { tokens }) => sum + tokens, 0);
  return (
    <Frame form={form} label={t("had.title", { name })} opener={asked.opener} onClose={close} roomy>
      <div className="flex shrink-0 items-start gap-2 border-b border-border py-1 pr-2 pl-4">
        <div className="min-w-0 flex-1 py-1.5">
          <h2 className="text-ui font-medium">{t("had.title", { name })}</h2>
          <p className="text-xs text-muted-foreground">{t("had.for", { when: fullMoment(asked.at) })}</p>
        </div>
        <Button
          type="button"
          variant="ghost"
          size="icon"
          data-pane-action
          onClick={close}
          aria-label={t("had.close")}
          title={t("had.close")}
        >
          <X aria-hidden />
        </Button>
      </div>
      <div ref={list} className="flex min-h-0 flex-1 flex-col gap-3 overflow-y-auto overscroll-contain px-4 py-3">
        {!had && <NotYet read={read} failed={t("had.unread")} />}
        {had && !had.recorded && <p className="text-sm">{t("about.unrecorded")}</p>}
        {had?.recorded && (
          <>
            <Bar parts={parts} limit={all} />
            <p className="text-xs text-muted-foreground">{t("had.of", { count: kilo(had.tokens ?? all) })}</p>
            <ul className="flex flex-col">
              {parts.map((part) => (
                <Part key={part.kind} part={part} limit={all} {...things} />
              ))}
            </ul>
            {(had.waiting ?? []).length > 0 && (
              <section aria-label={t("had.waiting")}>
                <h3 className="text-xs text-muted-foreground">{t("had.waiting")}</h3>
                <ul>
                  {(had.waiting ?? []).map((item) => (
                    <Thing key={item.name} item={item} among={had.waiting ?? []} note="" {...things} />
                  ))}
                </ul>
              </section>
            )}
          </>
        )}
      </div>
      <Reading source={{ sessionId, name, turnId, newest: "" }} path={path} />
    </Frame>
  );
}
