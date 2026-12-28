// The one view in which a person reads what an AI has before it: for the next question, and for an answer it gave
// (ADR 0242). Title, size, where it comes from, then the text, set to be read; the exact form is one press away. It is
// the same for a rule, a tool, a message, a note and what came back from a tool.
import { ArrowLeft, Check, ChevronDown, ChevronRight, ChevronUp, Copy } from "lucide-react";
import { type KeyboardEvent, type ReactNode, useContext, useEffect, useLayoutEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { useCopy } from "@/chat/answer/copy";
import { NotYet } from "@/chat/inside/Block";
import { kilo, pages } from "@/chat/inside/room";
import { PaneAction } from "@/components/PaneActions";
import { Prose } from "@/components/Prose";
import { Button } from "@/components/ui/button";
import { NavRow } from "@/components/ui/nav-row";
import { SearchField } from "@/components/ui/search-field";
import { t } from "@/i18n";
import { fullMoment } from "@/lib/dayTime";
import { usePaneFocus } from "@/lib/paneFocus";
import { cn } from "@/lib/utils";
import { mark, placesOf } from "./find";
import type { ReadingPath } from "./path";
import { ReadingSlot } from "./slot";
import { type ContextText, keptWords, type Source, sourceOf, titleOf, useContextText } from "./text";

/** From so many letters on, a field finds words in it. */
const LONG = 600;

type Props = {
  source: Source;
  path: ReadingPath;
  /** What the person can do about it, once it is read. */
  can?: (text: ContextText) => ReactNode;
  className?: string;
};

export function Reading(props: Readonly<Props>) {
  const { at } = props.path;
  const slot = useContext(ReadingSlot);
  if (at === null) return null;
  const view = <View {...props} at={at} />;
  if (!slot) return view;
  return slot.place && createPortal(view, slot.place);
}

function View({ source, path, at, can, className }: Props & { at: string }) {
  const pane = useRef<HTMLElement>(null);
  const slot = useContext(ReadingSlot);
  const top = useRef<HTMLDivElement>(null);
  // Escape leads back like the arrow, and the row that opened it gets the focus again.
  usePaneFocus({ open: true, pane, onClose: path.back });
  useLayoutEffect(() => {
    const under = slot?.under.current;
    if (!under) return;
    under.inert = true;
    return () => {
      under.inert = false;
    };
  }, [slot]);
  // biome-ignore lint/correctness/useExhaustiveDependencies: each text begins at its first line
  useLayoutEffect(() => {
    top.current?.scrollTo?.({ top: 0 });
  }, [at]);
  const read = useContextText(source, at);
  const text = read.data;
  return (
    <section
      ref={pane}
      data-reading={at}
      aria-label={text ? titleOf(text, source.name) : t("reading.title")}
      className={cn("flex min-h-0 min-w-0 flex-col bg-background outline-none", slot && "h-full", className)}
    >
      <div className="flex shrink-0 items-center gap-1 border-b border-border px-2 py-1">
        <Button type="button" variant="ghost" size="sm" data-pane-action onClick={path.back}>
          <ArrowLeft aria-hidden />
          {t("reading.back")}
        </Button>
        <span className="flex-1" />
        <Step icon={ChevronUp} title={t("reading.previous")} go={path.previous} />
        <Step icon={ChevronDown} title={t("reading.next")} go={path.next} />
      </div>
      <div ref={top} className={cn("flex min-h-0 flex-col gap-3 px-4 py-3", slot && "flex-1 overflow-y-auto")}>
        {text ? (
          <Text key={at} text={text} {...{ source, path, can }} />
        ) : (
          <NotYet read={read} failed={t("reading.unread")} />
        )}
      </div>
    </section>
  );
}

function Step({ icon: Icon, title, go }: { icon: typeof ChevronUp; title: string; go: (() => void) | null }) {
  return (
    <Button
      type="button"
      variant="ghost"
      size="icon"
      data-pane-action
      // Not `disabled`: at the end of the list the button keeps the keyboard's place.
      aria-disabled={go === null}
      className={cn(go === null && "opacity-40")}
      aria-label={title}
      title={title}
      onClick={() => go?.()}
    >
      <Icon aria-hidden />
    </Button>
  );
}

function Text({ text, source, path, can }: Pick<Props, "source" | "path" | "can"> & { text: ContextText }) {
  const [raw, setRaw] = useState(false);
  const [copied, copy] = useCopy();
  const body = useRef<HTMLDivElement>(null);
  const shown = raw ? text.raw : text.text;
  const whole = raw ? text.raw : asShown(text);
  const empty = !text.text && !text.fields?.length && !text.entries?.length;
  const notes = [
    ...keptWords(text, source.turnId, source.name),
    ...(text.hidden ? [t("reading.hidden")] : []),
    ...(text.whole === false ? [t("reading.cut")] : []),
  ];
  const long = shown.length + (raw ? 0 : (text.fields ?? []).reduce((sum, field) => sum + field.text.length, 0)) > LONG;
  return (
    <>
      <header className="flex flex-col gap-0.5">
        <h4 className="text-ui font-semibold [overflow-wrap:anywhere]">{titleOf(text, source.name)}</h4>
        <p className="text-xs text-muted-foreground">
          {[
            text.tokens ? `${t("room.tokens", { count: kilo(text.tokens) })} · ${pages(text.tokens)}` : "",
            text.at ? fullMoment(text.at) : "",
          ]
            .filter(Boolean)
            .join(" · ")}
        </p>
        <p className="text-xs text-muted-foreground">{sourceOf(text, source.name)}</p>
        {notes.map((says) => (
          <p key={says} className="text-xs">
            {says}
          </p>
        ))}
      </header>
      {(!empty || can) && (
        <div className="flex flex-wrap items-center gap-1">
          {can?.(text)}
          {text.raw && (
            <Button type="button" data-pane-action size="sm" aria-pressed={raw} onClick={() => setRaw((was) => !was)}>
              {t("reading.raw")}
            </Button>
          )}
          {whole && !empty && (
            <PaneAction ghost icon={copied === "yes" ? Check : Copy} onClick={() => copy(whole)}>
              {t(copied === "yes" ? "answer.copied" : "reading.copy")}
            </PaneAction>
          )}
          <span role="status" className="sr-only">
            {copied === "no" ? "" : t(copied === "yes" ? "answer.copied" : "answer.notCopied")}
          </span>
        </div>
      )}
      {long && <Find inside={body} text={shown} />}
      <div ref={body} className="flex min-w-0 flex-col gap-3 text-sm [overflow-wrap:anywhere]">
        {raw ? (
          <pre className="font-mono text-xs whitespace-pre-wrap">{text.raw}</pre>
        ) : (
          <>
            {text.text &&
              (text.form === "markdown" ? (
                <Prose small>{text.text}</Prose>
              ) : (
                <p className="whitespace-pre-wrap">{text.text}</p>
              ))}
            <Fields text={text} />
          </>
        )}
      </div>
      {!raw && <Entries text={text} path={path} />}
    </>
  );
}

/** What stands on the screen, as plain text: never the exact form, which one opens first to copy it. */
function asShown({ text, fields = [], entries = [] }: ContextText): string {
  const named = [...fields, ...entries].map(({ name, text: says }) => [name, says].filter(Boolean).join(": "));
  return [text, ...named].filter(Boolean).join("\n");
}

/** The arguments of a tool, or what stands in data: each by its name, then what it means. */
function Fields({ text }: { text: ContextText }) {
  const fields = text.fields ?? [];
  if (fields.length === 0) return null;
  return (
    <>
      {text.what === "tool" && <h5 className="text-xs font-medium">{t("reading.fields")}</h5>}
      <dl className="flex flex-col gap-2">
        {fields.map(({ name, kind, needed, text: says }, at) => (
          // biome-ignore lint/suspicious/noArrayIndexKey: two things in data may have the same name
          <div key={at} className="flex min-w-0 flex-col">
            <dt className={cn("text-xs text-muted-foreground", text.what === "tool" && "font-mono")}>
              {name}
              {kind && ` · ${kind}`}
              {needed && ` · ${t("reading.needed")}`}
            </dt>
            <dd className="whitespace-pre-wrap">{says}</dd>
          </div>
        ))}
      </dl>
    </>
  );
}

/** What is in a place, such as its tools: each is read by itself. */
function Entries({ text, path }: { text: ContextText; path: ReadingPath }) {
  const entries = text.entries ?? [];
  const list = useRef<HTMLUListElement>(null);
  const { left } = path;
  useEffect(() => {
    if (left) backTo(list.current, left);
  }, [left]);
  if (entries.length === 0) return null;
  const refs = entries.map(({ ref }) => ref);
  return (
    <ul ref={list} className="flex flex-col">
      {entries.map(({ ref, name, text: says }) => (
        <li key={ref}>
          <NavRow data-ref={ref} onClick={() => path.open(ref, refs)} className="-mx-2 w-[calc(100%+1rem)] py-1.5">
            <span className="min-w-0 flex-1">
              <span className="block [overflow-wrap:anywhere]">{name || t("reading.noteGone")}</span>
              {says && <span className="line-clamp-2 text-xs text-muted-foreground">{says}</span>}
            </span>
            <ChevronRight aria-hidden className="size-4 shrink-0 text-icon" />
          </NavRow>
        </li>
      ))}
    </ul>
  );
}

/** Brings the row of `ref` back into sight, with the focus on it. */
export function backTo(list: HTMLElement | null, ref: string): void {
  const row = [...(list?.querySelectorAll<HTMLElement>("[data-ref]") ?? [])].find((one) => one.dataset.ref === ref);
  row?.focus({ preventScroll: true });
  row?.scrollIntoView?.({ block: "nearest" });
}

/** Finds words in the text: how often they are there, and Enter goes from one to the next. */
function Find({ inside, text }: { inside: React.RefObject<HTMLElement | null>; text: string }) {
  const [words, setWords] = useState("");
  const [now, setNow] = useState(0);
  const [places, setPlaces] = useState<Range[]>([]);
  const wanted = words.trim();
  // biome-ignore lint/correctness/useExhaustiveDependencies: another form of the text has other places
  useEffect(() => {
    setPlaces(inside.current ? placesOf(inside.current, wanted) : []);
    setNow(0);
  }, [inside, wanted, text]);
  useEffect(() => {
    mark(places, now);
    places[now]?.startContainer.parentElement?.scrollIntoView?.({ block: "nearest" });
    return () => mark([], 0);
  }, [places, now]);
  const go = (event: KeyboardEvent) => {
    if (event.key !== "Enter" || places.length === 0) return;
    event.preventDefault();
    setNow((was) => (was + (event.shiftKey ? -1 : 1) + places.length) % places.length);
  };
  return (
    <div className="flex items-center gap-2">
      <SearchField
        label={t("reading.find")}
        placeholder={t("reading.find")}
        value={words}
        onChange={(event) => setWords(event.target.value)}
        onKeyDown={go}
        className="min-h-11 min-w-0 flex-1"
      />
      <p role="status" className="shrink-0 text-xs text-muted-foreground tabular-nums empty:hidden">
        {wanted &&
          (places.length === 0 ? t("reading.find.none") : t("reading.find.of", { now: now + 1, count: places.length }))}
      </p>
    </div>
  );
}
