// The frame of a question about a Heinzel or its jobs (ADR 0194): who asks, its reason marked as its own, what a yes
// covers, and the one press. A text that changes under the card is said, and its buttons rest until it can be read.
import { type ReactNode, type Ref, useEffect, useId, useState } from "react";
import { HeinzelAvatar } from "@/components/HeinzelAvatar";
import type { HeinzelLook } from "@/components/heinzel";
import { Button } from "@/components/ui/button";
import { t } from "@/i18n";
import { cn } from "@/lib/utils";
import type { HeinzelAsk } from "./types";
import { together } from "./when";
import { seen } from "./words";

/** How long the buttons rest after the text under them was replaced, so that no press meets words nobody has read. */
export const REREAD_MS = 1_500;

/**
 * hz's own warning: these words were written after private data or a page was read, so a stranger may have a hand in
 * them. `heard`: where those words came from; without it hz can't name it all, and none at all: a yes sets only what hz
 * itself has to choose from.
 */
export function AfterReading({ heard }: { heard?: HeinzelAsk["heard"] }) {
  if (heard?.length === 0) return null;
  const what = heard && together(heard.map((from) => t(`jobs.ask.heard.${from}`)));
  return (
    <p className="border-l-2 border-warn pl-3 [overflow-wrap:anywhere]">
      {what ? t("jobs.ask.afterReadingOf", { what }) : t("jobs.ask.afterReading")}
    </p>
  );
}

/** What nobody said of when it comes and how one hears of it, before a yes covers it (ADR 0193). */
export function Guessed({ guessed = [] }: { guessed?: readonly string[] }) {
  const tell = guessed.includes("tell");
  const when = guessed.some((name) => name !== "tell");
  if (!tell && !when) return null;
  return (
    <p className="border-l-2 border-warn pl-3 [overflow-wrap:anywhere]">
      {t(`jobs.ask.guess.${tell && when ? "both" : tell ? "tell" : "when"}`)}
    </p>
  );
}

/** An outside agent gave the task this came from (ADR 0247): the wish is its own, not the Heinzel's. */
export const WantedBy = ({ agent }: { agent: string }) => (
  <p className="[overflow-wrap:anywhere]">{t("outside.wanted", { agent: seen(agent) })}</p>
);

/** Whose card it is, by the face, and what it is about: the same before the press as after it. */
export const CardHead = ({
  id,
  look,
  heading,
  children,
}: {
  id: string;
  /** null: nobody knows how it looks, and no other face stands in for it. */
  look: HeinzelLook | null;
  /** For a card that takes the place of another one: the keyboard goes on from its title. */
  heading?: Ref<HTMLHeadingElement>;
  children: ReactNode;
}) => (
  <div className="flex items-center gap-3">
    {look && <HeinzelAvatar view="bust" {...look} className="size-10 shrink-0 overflow-hidden" />}
    <h3
      id={id}
      ref={heading}
      tabIndex={heading ? -1 : undefined}
      className="min-w-0 flex-1 font-semibold outline-none [overflow-wrap:anywhere]"
    >
      {children}
    </h3>
  </div>
);

export const CARD = "flex min-w-0 flex-col gap-3 rounded-lg border bg-card p-4 text-sm";

export type QuestionProps = {
  ask: HeinzelAsk;
  name: string;
  look: HeinzelLook | null;
  busy: boolean;
  /** Why the last press did not count, in hz's words. */
  problem?: string | null;
  /** The other computer it lives on, where the yes is pressed; here there is only the no. */
  place?: string;
  onAnswer: (yes: boolean, digest: string) => void;
};

export function QuestionCard({
  ask,
  name,
  look,
  busy,
  problem,
  place,
  onAnswer,
  asks,
  yes,
  no,
  way,
  final = false,
  unable = false,
  children,
}: QuestionProps & {
  asks: string;
  yes: string;
  no: string;
  /** Another way out, beside the two answers. */
  way?: ReactNode;
  /** A yes ends something: the card is red. */
  final?: boolean;
  /** A yes could do nothing any more: there is only the no. */
  unable?: boolean;
  children: ReactNode;
}) {
  const title = useId();
  const note = useId();
  // The text the buttons stand for.
  const [text, setText] = useState({ digest: ask.digest, changed: false, resting: false });
  if (text.digest !== ask.digest) setText({ digest: ask.digest, changed: true, resting: true });
  useEffect(() => {
    if (!text.resting) return;
    const timer = setTimeout(() => setText((now) => ({ ...now, resting: false })), REREAD_MS);
    return () => clearTimeout(timer);
  }, [text]);
  return (
    <section
      data-asks-you=""
      aria-labelledby={title}
      aria-describedby={text.changed ? note : undefined}
      className={cn(CARD, final ? "border-bad" : "border-warn")}
    >
      <CardHead id={title} look={look}>
        {asks}
      </CardHead>
      {text.changed && (
        <p id={note} role="status" className="text-warn">
          {t("jobs.ask.changed")}
        </p>
      )}
      {ask.wanted_by && <WantedBy agent={ask.wanted_by} />}
      {ask.after_reading && <AfterReading heard={ask.heard} />}
      <Guessed guessed={ask.guessed} />
      {ask.why && (
        <figure className="flex flex-col gap-1">
          <figcaption className="text-xs font-medium text-muted-foreground">
            {t("jobs.ask.itsReason", { name })}
          </figcaption>
          <blockquote className="border-l-2 border-border pl-3 whitespace-pre-wrap [overflow-wrap:anywhere]">
            {ask.why}
          </blockquote>
        </figure>
      )}
      {children}
      {problem && <p role="alert">{problem}</p>}
      {place && <p>{t("there.pressedThere", { place })}</p>}
      <div className="flex flex-wrap gap-2">
        {(unable || place ? [false] : [true, false]).map((answer) => (
          <Button
            key={String(answer)}
            type="button"
            variant={answer && !final ? "solid" : "outline"}
            className={cn(answer && final && "border-bad text-bad")}
            data-pane-action
            disabled={busy || text.resting}
            onClick={() => onAnswer(answer, text.digest)}
          >
            {answer ? yes : no}
          </Button>
        ))}
        {!place && way}
      </div>
    </section>
  );
}
