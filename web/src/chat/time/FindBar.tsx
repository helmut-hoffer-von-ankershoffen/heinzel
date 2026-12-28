// The search of a chat, in the place of the date: a field, "3 of 17", up and down, and behind one button who, when and
// where. What was found stands as marks on the rail, and as a list for whoever wants to read before going.
import { ChevronDown, ChevronUp, List, SlidersHorizontal, X } from "lucide-react";
import { type ReactNode, useEffect, useRef, useState } from "react";
import { useHeinzelSessions } from "@/api/queries";
import { Button } from "@/components/ui/button";
import { t } from "@/i18n";
import { timeOfDay, useNow } from "@/lib/dayTime";
import { cn } from "@/lib/utils";
import { asks, type Find } from "./useFind";
import { dayShort } from "./words";

/** One message that was found. */
export type Hit = NonNullable<Find["found"]>["hits"][number];

/** The words of a hit, with what was looked for set apart. hz counts whole signs, so an emoji is one and not two. */
function Marked({ text, marks }: Pick<Hit, "text" | "marks">) {
  const signs = Array.from(text);
  const cut = (from: number, to?: number) => signs.slice(from, to).join("");
  const parts: ReactNode[] = [];
  let done = 0;
  for (const [from = 0, to = 0] of marks ?? []) {
    if (from < done || to <= from) continue;
    parts.push(
      cut(done, from),
      <mark key={from} className="rounded-sm bg-primary/20 text-inherit">
        {cut(from, to)}
      </mark>,
    );
    done = to;
  }
  return (
    <>
      {parts}
      {cut(done)}
    </>
  );
}

function Pick({ on, onPress, children }: { on: boolean; onPress: () => void; children: ReactNode }) {
  return (
    <Button
      type="button"
      variant="ghost"
      aria-pressed={on}
      onClick={onPress}
      className="h-auto min-h-9 rounded-full border border-border text-xs font-normal aria-pressed:bg-accent aria-pressed:font-medium aria-pressed:text-accent-foreground hover:bg-accent focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring pointer-coarse:min-h-11"
    >
      {children}
    </Button>
  );
}

export function FindBar({
  find,
  zone,
  focusAgain,
  onClose,
  onHit,
}: {
  find: Find;
  zone: string;
  /** Changes when the search was asked for again while it is open: the field takes the focus. */
  focusAgain: number;
  onClose: () => void;
  onHit: (hit: Hit) => void;
}) {
  const { asked, at, busy, failed, found, places, setAsked, step } = find;
  const now = useNow(zone);
  const [narrows, setNarrows] = useState(false);
  const [listed, setListed] = useState(false);
  const names = new Map((useHeinzelSessions().data?.sessions ?? []).map((one) => [one.session_id, one.name]));
  const field = useRef<HTMLInputElement>(null);
  // biome-ignore lint/correctness/useExhaustiveDependencies: each time it is asked for
  useEffect(() => {
    field.current?.focus();
    field.current?.select();
  }, [focusAgain]);
  const change = (more: Partial<typeof asked>) => setAsked({ ...asked, ...more });
  const total = found?.total ?? 0;
  const damaged = found?.damaged ?? 0;
  const said = !asks(asked)
    ? ""
    : failed
      ? t("chatFind.failed")
      : !found
        ? t("chatSearch.searching")
        : total === 0
          ? t(found.gone ? "chatFind.goneNone" : "chatFind.none")
          : at >= 0
            ? t("chatFind.place", { at: at + 1, count: total })
            : total === 1
              ? t("chatSearch.count.one")
              : t("chatSearch.count.many", { count: total });
  const list = (listed || asked.all) && total > 0;
  // All five in one row leave the field room for some words on the narrowest phone.
  const tool = "size-9 shrink-0 pointer-coarse:h-11 pointer-coarse:w-10";
  return (
    // biome-ignore lint/a11y/useSemanticElements: a form with role="search" is the labelled landmark and submits on Enter
    <form
      role="search"
      aria-label={t("chatSearch.label")}
      aria-busy={busy}
      className="pointer-events-auto mx-2 min-w-0 flex-1 rounded-xl border border-border bg-popover p-1 text-sm text-popover-foreground shadow-lg has-[[type=search]:focus-visible]:ring-2 has-[[type=search]:focus-visible]:ring-ring"
      onSubmit={(event) => {
        event.preventDefault();
        step(1);
      }}
      onKeyDown={(event) => {
        if (event.key === "Escape") {
          event.stopPropagation();
          onClose();
        } else if (event.key === "Enter" && event.shiftKey) {
          event.preventDefault();
          step(-1);
        }
      }}
    >
      <div className="flex min-w-0 items-center">
        <input
          ref={field}
          type="search"
          data-focus-ring="parent"
          enterKeyHint="search"
          aria-label={t("chatSearch.field")}
          placeholder={t("chatSearch.field")}
          maxLength={200}
          value={asked.words}
          onChange={(event) => change({ words: event.target.value })}
          className="h-9 min-w-0 flex-1 bg-transparent px-2 text-base outline-none sm:text-sm pointer-coarse:h-11 [&::-webkit-search-cancel-button]:hidden"
        />
        <span role="status" className="shrink-0 px-1 text-xs text-muted-foreground tabular-nums">
          {said}
        </span>
        {!asked.all && (
          <>
            <Button
              type="button"
              variant="ghost"
              size="icon"
              className={tool}
              disabled={!places.length}
              aria-label={t("chatFind.older")}
              title={t("chatFind.older")}
              onClick={() => step(1)}
            >
              <ChevronUp aria-hidden className="size-4" />
            </Button>
            <Button
              type="button"
              variant="ghost"
              size="icon"
              className={tool}
              disabled={!places.length}
              aria-label={t("chatFind.newer")}
              title={t("chatFind.newer")}
              onClick={() => step(-1)}
            >
              <ChevronDown aria-hidden className="size-4" />
            </Button>
            <Button
              type="button"
              variant="ghost"
              size="icon"
              className={cn(tool, "aria-expanded:bg-accent")}
              disabled={total < 2}
              aria-expanded={listed}
              aria-label={t(listed ? "chatFind.noList" : "chatFind.list")}
              title={t(listed ? "chatFind.noList" : "chatFind.list")}
              onClick={() => setListed(!listed)}
            >
              <List aria-hidden className="size-4" />
            </Button>
          </>
        )}
        <Button
          type="button"
          variant="ghost"
          size="icon"
          className={tool}
          aria-expanded={narrows}
          aria-label={t("chatFind.narrow")}
          title={t("chatFind.narrow")}
          onClick={() => setNarrows(!narrows)}
        >
          <SlidersHorizontal aria-hidden className="size-4" />
        </Button>
        <Button
          type="button"
          variant="ghost"
          size="icon"
          className={tool}
          aria-label={t("chatSearch.close")}
          title={t("chatSearch.close")}
          onClick={onClose}
        >
          <X aria-hidden className="size-4" />
        </Button>
      </div>
      {narrows && (
        <div className="flex flex-wrap items-center gap-2 p-2">
          <Pick on={asked.who === "person"} onPress={() => change({ who: asked.who === "person" ? null : "person" })}>
            {t("chatFind.person")}
          </Pick>
          <Pick
            on={asked.who === "heinzel"}
            onPress={() => change({ who: asked.who === "heinzel" ? null : "heinzel" })}
          >
            {t("chatFind.heinzel")}
          </Pick>
          <Pick on={asked.files} onPress={() => change({ files: !asked.files })}>
            {t("chatFind.files")}
          </Pick>
          <Pick on={asked.all} onPress={() => change({ all: !asked.all })}>
            {t("chatSearch.scopeAll")}
          </Pick>
          {(["since", "until"] as const).map((side) => (
            <label key={side} className="flex items-center gap-1 text-xs text-muted-foreground">
              {t(side === "since" ? "chatSearch.from" : "chatSearch.to")}
              <input
                type="date"
                value={asked[side]}
                onChange={(event) => change({ [side]: event.target.value })}
                className="h-9 rounded-lg border border-border bg-background px-2 text-foreground pointer-coarse:h-11"
              />
            </label>
          ))}
        </div>
      )}
      {damaged > 0 && (
        <p role="status" className="px-2 py-1.5 text-xs text-muted-foreground">
          {damaged === 1 ? t("chatFind.damaged.one") : t("chatFind.damaged.many", { count: damaged })}
        </p>
      )}
      {list && (
        <ol className="max-h-[45dvh] overflow-y-auto overscroll-contain">
          {found?.hits.map((hit) => (
            <li key={`${hit.session_id}:${hit.place}`}>
              <Button
                type="button"
                variant="ghost"
                aria-current={hit.place === find.place && !asked.all ? "location" : undefined}
                onClick={() => {
                  setListed(false); // it covers half of a phone, and now the talk is what one wants to see
                  onHit(hit);
                }}
                className={cn(
                  "block h-auto min-h-11 w-full px-2 py-1.5 text-left font-normal focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring",
                  hit.place === find.place && !asked.all && "bg-accent",
                )}
              >
                <span className="block text-xs text-muted-foreground tabular-nums">
                  {asked.all && `${names.get(hit.session_id) ?? t("chatSearch.otherHeinzel")} · `}
                  {dayShort(hit.at, now, zone)} {timeOfDay(hit.at, zone)}
                </span>
                <span className="line-clamp-2 [overflow-wrap:anywhere]">
                  <Marked text={hit.text} marks={hit.marks} />
                </span>
              </Button>
            </li>
          ))}
          {total > (found?.hits.length ?? 0) && (
            <li className="px-2 py-1.5 text-xs text-muted-foreground">
              {t("chatFind.newest", { count: found?.hits.length ?? 0 })}
            </li>
          )}
        </ol>
      )}
    </form>
  );
}
