// Who talks with whom, as a list or as a picture: the same lines in both. A line opens what was said, a Heinzel or a
// topic moves into the middle. With a Heinzel to begin with it is that one's circle, without one it is everybody's.
import { CalendarDays, Hash, History, List, MessagesSquare, Share2, Sun, X } from "lucide-react";
import { useState } from "react";
import { useNavigate } from "react-router";
import { useHeinzelSessions } from "@/api/queries";
import { HeinzelAvatar } from "@/components/HeinzelAvatar";
import { Net, type NetDot } from "@/components/net/Net";
import { Button } from "@/components/ui/button";
import { MoreLine } from "@/components/ui/nav-row";
import { SearchField } from "@/components/ui/search-field";
import { SegmentedControl } from "@/components/ui/segmented";
import type { Known } from "@/crew/CrewTalk";
import { Said } from "@/crew/Said";
import { appearanceLook } from "@/heinzel/look";
import { when } from "@/heinzel/page/when";
import { t } from "@/i18n";
import { cn } from "@/lib/utils";
import { topicAt } from "@/topics/Topics";
import { Block, NotYet, Row } from "../Block";
import { around, type CrewNet, endsOf, idOf, type Line, lineId, nameOn, topicId, useCrewNet, useCrewTalk } from "./net";

type Span = "today" | "week" | "always";
const DAYS: Record<Span, number | null> = { today: 1, week: 7, always: null };
const FEW = 5;
const MANY = 20;
const STEP = 50;
const MOST = 200;

function Talk({ line, days, known }: Readonly<{ line: Line; days: number | null; known: Known }>) {
  const [limit, setLimit] = useState(STEP);
  const read = useCrewTalk(line, days, limit);
  if (!read.data) return <NotYet read={read} failed={t("insideCrew.failed")} />;
  const { messages, more, zone } = read.data;
  if (messages.length === 0) return <p className="text-sm text-muted-foreground">{t("insideCrew.nothing")}</p>;
  return (
    <div className="border-l-2 border-border pl-3">
      {more && limit < MOST && (
        <MoreLine open={false} onClick={() => setLimit(limit + STEP)}>
          {t("topics.older")}
        </MoreLine>
      )}
      <Said messages={messages} zone={zone} known={known} />
    </div>
  );
}

/** What a line is called: seen from the middle only its other end, else both. */
function titleOf(line: Line, middle: string | null): string {
  const [one, other] = endsOf(line);
  if (line.other) {
    if (one === middle) return nameOn(line.other);
    if (other === middle) return nameOn(line.one);
    return t("insideCrew.two", { one: nameOn(line.one), other: nameOn(line.other) });
  }
  if (one === middle) return `#${line.topic}`;
  if (other === middle) return nameOn(line.one);
  return t("insideCrew.inTopic", { one: nameOn(line.one), topic: line.topic });
}

/** What a press has opened is never out of sight below. */
const intoSight = (element: HTMLElement | null) => element?.scrollIntoView({ block: "nearest" });

const countOf = (count: number) => t(count === 1 ? "insideCrew.messages1" : "insideCrew.messages", { count });

function noteOf({ messages, last }: Line): string {
  if (messages === 0) return t("insideCrew.onlyFollows");
  const at = when(last);
  return [countOf(messages), at && t("insideCrew.last", { when: at })].filter(Boolean).join(" · ");
}

function dotsOf(net: CrewNet, lines: Line[], middle: string | null, known: Known): NetDot[] {
  const said = new Map<string, number>();
  for (const line of lines) for (const end of endsOf(line)) said.set(end, (said.get(end) ?? 0) + line.messages);
  const heinzels = net.heinzels
    .filter((one) => said.has(idOf(one)))
    .map((one): NetDot => {
      const id = idOf(one);
      const size = id === middle ? 48 : 36;
      return {
        id,
        title: nameOn(one),
        label: `${nameOn(one)}, ${countOf(said.get(id) ?? 0)}`,
        size,
        weight: id === middle ? Number.POSITIVE_INFINITY : (said.get(id) ?? 0) + 0.5,
        drawing: (
          <span
            aria-hidden
            style={{ width: size, height: size }}
            className={cn(
              "flex items-center justify-center overflow-hidden rounded-full border bg-card",
              id === middle ? "border-2 border-primary" : "border-border",
              one.gone && "opacity-50 grayscale",
            )}
          >
            <HeinzelAvatar
              view="head"
              {...appearanceLook(one.workspace ? one.look : (known.get(one.heinzel)?.appearance ?? one.look))}
              className={id === middle ? "size-11" : "size-8"}
            />
          </span>
        ),
      };
    });
  const topics = net.topics
    .filter(({ topic }) => said.has(topicId(topic)))
    .map(({ topic, messages }): NetDot => {
      const id = topicId(topic);
      return {
        id,
        title: `#${topic}`,
        label: `#${topic}, ${countOf(messages)}`,
        size: 26,
        weight: said.get(id) ?? 0,
        drawing: (
          <span
            aria-hidden
            className={cn(
              "flex size-6.5 items-center justify-center rounded-md border bg-card text-muted-foreground",
              id === middle ? "border-2 border-primary" : "border-border",
            )}
          >
            <Hash className="size-3.5" />
          </span>
        ),
      };
    });
  return [...heinzels, ...topics];
}

type Props = {
  /** Whose circle it is; null: everybody's. */
  heinzel: { sessionId: string; name: string } | null;
  size: "beside" | "page";
  newest?: string;
  toAll?: (() => void) | null;
};

export function Talks({ heinzel, size, newest = "", toAll = null }: Readonly<Props>) {
  const navigate = useNavigate();
  const home = heinzel ? `/${heinzel.sessionId}` : null;
  const [span, setSpan] = useState<Span>("week");
  const [picture, setPicture] = useState(false);
  const [moved, setMoved] = useState<string | null>(null);
  const [chosen, setChosen] = useState<string | null>(null);
  const [words, setWords] = useState("");
  const [all, setAll] = useState(false);
  const middle = moved ?? home;
  const days = DAYS[span];
  const read = useCrewNet(days, middle, newest);
  const known: Known = new Map((useHeinzelSessions(true).data?.sessions ?? []).map((one) => [one.session_id, one]));
  if (read.missing) return null;
  const net = read.data;
  const lines = net ? around(net, middle) : [];
  // The list is about the middle: what its neighbours say among themselves is only in the picture around it, and in
  // the list of the one who is moved into the middle.
  const listed = middle === null ? lines : lines.filter((line) => endsOf(line).includes(middle));
  const found = listed.filter((line) =>
    titleOf(line, middle).toLocaleLowerCase().includes(words.trim().toLocaleLowerCase()),
  );
  const most = size === "beside" ? FEW : MANY;
  const shown = all && size === "page" ? found : found.slice(0, most);
  const open = lines.find((line) => lineId(line) === chosen);
  const nameOf = (id: string) =>
    id.startsWith("#") ? id : (net?.heinzels.find((one) => idOf(one) === id)?.name ?? heinzel?.name ?? "Heinzel");
  const put = (id: string | null) => {
    setMoved(id === home ? null : id);
    setChosen(null);
    setWords("");
  };
  return (
    <Block title={t(heinzel ? "insideCrew.talks" : "insideCrew.talksAll")}>
      <div className="@container">
        <div className="flex flex-col gap-2 @lg:flex-row @lg:*:flex-1">
          <SegmentedControl
            legend={t("insideCrew.when")}
            segments={[
              { value: "today", label: t("insideCrew.today"), icon: Sun },
              { value: "week", label: t("insideCrew.week"), icon: CalendarDays },
              { value: "always", label: t("insideCrew.always"), icon: History },
            ]}
            value={span}
            onSelect={setSpan}
            selectOnArrow
          />
          <SegmentedControl
            legend={t("insideCrew.as")}
            segments={[
              { value: "list", label: t("net.list"), icon: List },
              { value: "picture", label: t("net.picture"), icon: Share2 },
            ]}
            value={picture ? "picture" : "list"}
            onSelect={(next) => setPicture(next === "picture")}
            selectOnArrow
          />
        </div>
      </div>
      {!net ? (
        <NotYet read={read} failed={t("insideCrew.failed")} />
      ) : (
        <>
          {(picture || moved !== null) && (
            // It stands there from the beginning, so that the picture stays where it is when another one is chosen.
            <div className="flex min-h-11 flex-wrap items-center gap-x-2 text-sm">
              <p role="status" className="min-w-0 break-words">
                {middle ? t("insideCrew.middle", { name: nameOf(middle) }) : t("insideCrew.everybody")}
              </p>
              {moved !== null && (
                <Button type="button" variant="ghost" size="sm" data-pane-action onClick={() => put(home)}>
                  {heinzel ? t("insideCrew.backTo", { name: heinzel.name }) : t("insideCrew.backToAll")}
                </Button>
              )}
              {moved?.startsWith("#") && (
                <Button
                  type="button"
                  variant="ghost"
                  size="sm"
                  data-pane-action
                  onClick={() => navigate(topicAt(moved.slice(1)))}
                >
                  {t("insideCrew.openTopic")}
                </Button>
              )}
            </div>
          )}
          {lines.length === 0 ? (
            <p className="text-sm text-muted-foreground">
              {middle && !middle.startsWith("#")
                ? t("insideCrew.nobody", { name: nameOf(middle) })
                : t("insideCrew.nobodyAll")}
            </p>
          ) : picture ? (
            <>
              <Net
                label={t(heinzel ? "insideCrew.talks" : "insideCrew.talksAll")}
                dots={dotsOf(net, lines, middle, known)}
                lines={lines.map((line) => {
                  const [source, target] = endsOf(line);
                  return {
                    source,
                    target,
                    title: `${titleOf(line, null)}, ${noteOf(line)}`,
                    width: Math.min(1.5 + Math.log2(1 + line.messages), 9),
                    dashed: line.messages === 0,
                    chosen: lineId(line) === chosen,
                  };
                })}
                middle={middle ?? undefined}
                onOpen={put}
                onLine={({ source, target }) => setChosen(`${source}>${target}`)}
              />
              {open && (
                <section ref={intoSight} aria-label={titleOf(open, null)} className="flex flex-col gap-1">
                  <div className="flex items-center gap-2">
                    <p role="status" className="min-w-0 flex-1 break-words text-sm font-medium">
                      {titleOf(open, null)}
                      <span className="block text-xs font-normal text-muted-foreground">{noteOf(open)}</span>
                    </p>
                    <Button type="button" variant="ghost" size="sm" data-pane-action onClick={() => setChosen(null)}>
                      <X aria-hidden />
                      {t("insideCrew.close")}
                    </Button>
                  </div>
                  <Talk key={chosen} line={open} days={days} known={known} />
                </section>
              )}
              <p className="text-xs text-muted-foreground">{t("insideCrew.how")}</p>
            </>
          ) : (
            <>
              {size === "page" && listed.length > FEW && (
                <SearchField
                  label={t("insideCrew.find")}
                  placeholder={t("insideCrew.find")}
                  value={words}
                  onChange={(event) => setWords(event.target.value)}
                  className="pointer-coarse:min-h-11"
                />
              )}
              <ul className="flex flex-col">
                {shown.map((line) => {
                  const id = lineId(line);
                  return (
                    <li key={id} className="flex flex-col">
                      <Row
                        icon={line.other ? MessagesSquare : Hash}
                        title={titleOf(line, middle)}
                        note={noteOf(line)}
                        expanded={chosen === id}
                        onClick={() => setChosen(chosen === id ? null : id)}
                      />
                      {chosen === id && <Talk line={line} days={days} known={known} />}
                    </li>
                  );
                })}
              </ul>
              {found.length > shown.length && size === "page" && (
                <MoreLine open={false} onClick={() => setAll(true)}>
                  {t("notes.more")}
                </MoreLine>
              )}
            </>
          )}
          {[
            net.heinzels.some(({ workspace }) => workspace) && t("insideCrew.elsewhere"),
            net.left_out > 0 && t("insideCrew.leftOut", { count: net.left_out }),
            ...net.missing,
          ]
            .filter((one): one is string => !!one)
            .map((one) => (
              <p key={one} className="text-xs text-muted-foreground">
                {one}
              </p>
            ))}
          {toAll && <Row icon={Share2} title={t("insideCrew.all")} onClick={toAll} />}
        </>
      )}
    </Block>
  );
}
