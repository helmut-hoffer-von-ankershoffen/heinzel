// "About this answer", opened: when and by whom it was written, what it did, changed and used, and the way to what its AI
// had before it (ADR 0242). Closed, it is one quiet line that reads nothing and speaks of no money. What hz has not
// recorded it says, or leaves out; it never guesses.
import { useQuery } from "@tanstack/react-query";
import { type ReactNode, useRef } from "react";
import { useNavigate } from "react-router";
import { api, unwrap } from "@/api/client";
import { keys } from "@/api/keys";
import type { SchemaChatAction, SchemaSessionMessage } from "@/api/schema";
import { useThere } from "@/api/there";
import { MadeFiles } from "@/chat/at/MadeFiles";
import { readActions } from "@/chat/HeinzelActions";
import { CacheBar } from "@/chat/inside/CacheBar";
import { kilo } from "@/chat/inside/room";
import { clock, Fold, StepList } from "@/chat/WorkingLine";
import { Button } from "@/components/ui/button";
import { useHeinzelChanges } from "@/heinzel/jobs/changes";
import { UndoChange } from "@/heinzel/jobs/UndoChange";
import { seen } from "@/heinzel/jobs/words";
import { useMade } from "@/heinzel/made/queries";
import { type MessageKey, t } from "@/i18n";
import { costWords } from "@/lib/cost";
import { fullMoment } from "@/lib/dayTime";
import { showHad } from "./had";

type Props = {
  sessionId: string;
  message: SchemaSessionMessage /** The exact record of its tools. */;
  record?: ReactNode;
};

export function About({ sessionId, message, record }: Readonly<Props>) {
  return (
    <div data-steps-taken="" className="min-w-0 text-xs text-muted-foreground">
      <Fold summary={<span>{t("answer.more")}</span>}>
        <Rows sessionId={sessionId} message={message} record={record} />
      </Fold>
    </div>
  );
}

/** One line: what it is about, then the answer. On a narrow place the answer stands below. */
function Row({ title, children }: { title: string; children: ReactNode }) {
  return (
    <div className="flex min-w-0 flex-col gap-x-3 @md:flex-row">
      <dt className="shrink-0 @md:w-32">{title}</dt>
      <dd className="min-w-0 flex-1 space-y-1 text-foreground [overflow-wrap:anywhere]">{children}</dd>
    </div>
  );
}

const inSeconds = (at: string) =>
  new Date(at).toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit", second: "2-digit" });

/** hz tells whole seconds of an answer. */
const whole = (seconds: number) => (seconds < 1 ? t("about.long.short") : clock(seconds));

/** "2.1 s" below a minute, where a tenth says something; else the clock. */
const shortly = (seconds: number) => (seconds < 60 ? `${seconds.toFixed(seconds < 10 ? 1 : 0)} s` : clock(seconds));

function Rows({ sessionId, message, record }: Readonly<Props>) {
  const { turn_id: turn, did, steps, seconds, first_word_seconds: first, used, hz_version: version, at } = message;
  /** What its AI had before it, and what went into its steps, is read only where the Heinzel lives (ADR 0243). */
  const elsewhere = useThere(sessionId) !== undefined;
  return (
    <dl className="@container flex flex-col gap-2">
      {at && (
        <Row title={t("about.when")}>
          <time dateTime={at} title={inSeconds(at)}>
            {fullMoment(at)}
          </time>
        </Row>
      )}
      <Row title={t("about.long")}>
        {typeof seconds !== "number"
          ? t("about.unrecorded")
          : typeof first === "number"
            ? t("about.long.first", { time: whole(seconds), first: shortly(first) })
            : whole(seconds)}
      </Row>
      <Row title={t("about.by")}>
        <By message={message} />
      </Row>
      <Row title={t("about.did")}>
        {turn && steps ? (
          <>
            <p>{t(steps === 1 ? "chat.steps.one" : "chat.steps.many", { count: steps })}</p>
            {/* What it did stands above its words, step by step; here only where it does not (ADR 0252). */}
            {did?.pieces?.length && !elsewhere ? (
              record
            ) : (
              <StepList sessionId={sessionId} turnId={turn}>
                {record}
              </StepList>
            )}
          </>
        ) : (
          <>
            {steps === 0 && <p>{t("chat.steps.none")}</p>}
            {typeof steps !== "number" && !record && t("about.unrecorded")}
            {record}
          </>
        )}
      </Row>
      <Row title={t("about.changed")}>
        <Changed sessionId={sessionId} message={message} />
      </Row>
      <Row title={t("about.used")}>
        {used
          ? t("about.used.tokens", { read: kilo(readBy(used)), written: kilo(used.output_tokens ?? 0) })
          : t("about.unrecorded")}
        <Cost message={message} />
      </Row>
      <Cache used={used} />
      {version && <Row title={t("about.hz")}>{version}</Row>}
      {turn && !elsewhere && (
        <Row title={t("about.had")}>
          <Had sessionId={sessionId} turnId={turn} at={at} />
        </Row>
      )}
    </dl>
  );
}

type Used = NonNullable<SchemaSessionMessage["used"]>;

/** All it read: anew, from the token cache, and into it. */
const readBy = (used: Used) =>
  (used.input_tokens ?? 0) + (used.cache_read_tokens ?? 0) + (used.cache_write_tokens ?? 0);

/**
 * What came from the token cache. Two zeros are what an AI leaves that never speaks of its cache: then no row. Nor where
 * nothing came from it and no model is named: that was stopped before its AI said a word, and hz only estimated it.
 */
function Cache({ used }: { used: Used | null | undefined }) {
  const [cached, stored] = [used?.cache_read_tokens ?? 0, used?.cache_write_tokens ?? 0];
  if (!used || cached + stored === 0 || (cached === 0 && !used.model)) return null;
  return (
    <Row title={t("cache")}>
      <CacheBar below cached={cached} fresh={readBy(used) - cached} />
      {stored > 0 && <p>{t("cache.stored", { count: kilo(stored) })}</p>}
    </Row>
  );
}

function By({ message }: { message: SchemaSessionMessage }) {
  const { ran_on: ran, used, billing } = message;
  const exact = used?.model;
  if (!ran && !exact) return t("about.unrecorded");
  return (
    <>
      <p>
        {ran?.title ?? exact}
        {exact && exact !== ran?.title && <span className="font-mono text-muted-foreground"> {exact}</span>}
      </p>
      <p className="text-muted-foreground">
        {[
          ran?.effort_title && t("about.by.effort", { effort: ran.effort_title }),
          billing && t(billing === "plan" ? "about.by.plan" : "about.by.api"),
        ]
          .filter(Boolean)
          .join(" · ")}
      </p>
    </>
  );
}

/** So many tokens read anew and stored make a question dearer than the last one. */
const MANY = 10_000;

/** Where a key pays by use: what it cost, and why it was more than usual. On a plan nobody is billed. */
function Cost({ message }: { message: SchemaSessionMessage }) {
  const { billing, cost_usd: usd, used } = message;
  if (billing !== "api") return null;
  if (usd == null) return <p data-cost="">{t("about.cost.unknown")}</p>;
  const anew = used?.cache_write_tokens ?? 0;
  return (
    <>
      <p data-cost="">{costWords(usd, 0)}</p>
      {anew >= MANY && anew > (used?.cache_read_tokens ?? 0) && <p>{t("about.cost.anew", { count: kilo(anew) })}</p>}
    </>
  );
}

/** A card belongs to the answer in whose time it was left; one that a job's run left belongs to that run. */
function leftIn({ seconds, at }: SchemaSessionMessage, { proposed, run }: SchemaChatAction): boolean {
  if (run || typeof seconds !== "number" || !at) return false;
  const [end, left] = [Date.parse(at), Date.parse(proposed)];
  // hz tells whole seconds of a turn: one more at its beginning.
  return left <= end && left >= end - (seconds + 1) * 1000;
}

function Changed({ sessionId, message }: { sessionId: string; message: SchemaSessionMessage }) {
  const { turn_id: turn, made, changed } = message;
  const navigate = useNavigate();
  const changes = useHeinzelChanges(sessionId);
  const chats = useQuery(readActions(sessionId, message.id));
  const elsewhere = useThere(sessionId) !== undefined;
  const pages = useMade(elsewhere ? sessionId : undefined);
  const done = useQuery({
    queryKey: keys.heinzel.room.done(sessionId, turn ?? ""),
    queryFn: () =>
      unwrap(api.GET("/heinzel/answer-done", { params: { query: { session_id: sessionId, turn_id: turn ?? "" } } })),
    enabled: Boolean(turn),
    retry: false,
  });
  const own = (changes.data?.changes ?? []).filter((one) => one.turn_id === turn);
  const others = (changes.data?.elsewhere ?? []).filter((one) => one.turn_id === turn);
  const cards = (chats.data ?? []).flatMap((chat) =>
    (chat.actions ?? []).filter((action) => leftIn(message, action)).map((action) => ({ chat: chat.id, action })),
  );
  const mine = (pages.data ?? []).filter(
    ({ session_id, turns }) => session_id === sessionId && turns?.includes(turn ?? ""),
  );
  const { did = [], notes = [], cards_left_out: leftOut } = done.data ?? {};
  const reads = [changes, chats, pages, done];
  // A list of cards says nothing of a file it had to leave out; this one does.
  const unread = leftOut || reads.some((read) => read.isError);
  const none =
    !made?.length && did.length + notes.length === 0 && own.length + others.length + cards.length + mine.length === 0;
  if (none && reads.some((read) => read.isPending && read.fetchStatus !== "idle")) return t("state.loading");
  if (none && unread) return t("about.changed.unread");
  // hz knows that it changed something, though not in these lists what.
  if (none) return t(changed ? "about.changed.steps" : "about.changed.nothing");
  return (
    <div className="flex flex-col gap-1.5">
      {unread && <p>{t("about.changed.part")}</p>}
      {did.length > 0 && <p>{t("about.changed.did", { what: did.join(", ") })}</p>}
      <MadeFiles sessionId={sessionId} made={made} />
      <ul className="flex flex-col gap-1.5 empty:hidden">
        {own.map((change) => (
          <li key={change.change_id} className="flex min-w-0 flex-col gap-1">
            <p>{seen(change.line)}</p>
            <UndoChange sessionId={sessionId} change={change} />
          </li>
        ))}
        {others.map(({ session_id: other, name, changes: all }) => (
          <li key={other}>{[name, ...all.map(seen)].join(": ")}</li>
        ))}
        {notes.map(({ note, title, did: became }) => (
          <li key={note}>
            {became === "deleted" || elsewhere ? (
              title || t("about.note") // a note that is gone, or lies on the other computer, has no page here
            ) : (
              <Button type="button" data-pane-action size="sm" onClick={() => navigate(`/heinzel/note/${note}`)}>
                {title || t("about.note")}
              </Button>
            )}
            <span className="text-muted-foreground"> · {t(`about.note.${became}` as MessageKey)}</span>
          </li>
        ))}
        {mine.map(({ artifact }) => (
          <li key={artifact.artifact_id}>{artifact.title}</li>
        ))}
        {cards.map(({ chat, action }) => (
          <li key={`${chat}-${action.id}`}>
            {action.does || t("durable.heinzelActionThis")}
            <span className="text-muted-foreground"> · {t(`about.card.${action.status}` as MessageKey)}</span>
          </li>
        ))}
      </ul>
    </div>
  );
}

function Had({ sessionId, turnId, at }: { sessionId: string; turnId: string; at: string }) {
  const opener = useRef<HTMLButtonElement>(null);
  return (
    <Button
      ref={opener}
      type="button"
      data-pane-action
      size="sm"
      aria-haspopup="dialog"
      onClick={() => showHad({ sessionId, turnId, at, opener })}
    >
      {t("about.had.open")}
    </Button>
  );
}
