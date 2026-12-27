// What a Heinzel can put into an answer beside words (ADR 0056's kinds, written as a few lines in a fenced block): a
// draft to use elsewhere, a curve, and bars to compare. Each is only data: nothing in it runs, and a block that does
// not fit is shown as the text it is.
import { Check, Copy, Mail, PencilLine } from "lucide-react";
import { Fragment, type ReactNode, useContext, useId } from "react";
import { prefillDurableDraft } from "@/chat/durableDraft";
import { PaneAction, PaneActions } from "@/components/PaneActions";
import type { Fences, ProseState } from "@/components/Prose";
import { Button } from "@/components/ui/button";
import { t } from "@/i18n";
import { cn } from "@/lib/utils";
import { useCopy } from "./copy";
import { AnswerPlace } from "./place";
import { mailLink, type Numbers, readDraft, readNumbers } from "./read";

type Block = { text: string; state: ProseState };

const Frame = ({ label, children }: { label: string; children: ReactNode }) => (
  <section aria-label={label} className="my-2 min-w-0 rounded-lg border border-border bg-card p-3">
    {children}
  </section>
);

/** A place an AI left for what it doesn't know, such as “[your name]”; a link of Markdown is none. */
const TO_FILL_IN = /\[\p{L}[^\]\n]{1,60}\](?!\()/u;
const Marked = ({ text }: { text: string }) =>
  text.split(new RegExp(`(${TO_FILL_IN.source})`, "u")).map((part, at) =>
    at % 2 ? (
      // biome-ignore lint/suspicious/noArrayIndexKey: a part is its place in the text
      <mark key={at} className="rounded bg-warn/20 px-0.5 text-inherit">
        {part}
      </mark>
    ) : (
      part
    ),
  );

function Draft({ text, state }: Block) {
  const place = useContext(AnswerPlace);
  const [copied, copy] = useCopy();
  const draft = readDraft(text);
  const mail = mailLink(draft);
  const label = draft.about || t("answer.draft");
  const change = () => {
    if (!place) return;
    const words = draft.about ? t("answer.draft.changeText", { title: draft.about }) : t("answer.draft.changeThis");
    prefillDurableDraft(place.sessionId, words);
    requestAnimationFrame(() =>
      document.querySelector<HTMLTextAreaElement>(".chat-panel-composer textarea:not(:disabled)")?.focus(),
    );
  };
  return (
    <Frame label={label}>
      {draft.to || draft.about ? (
        <dl className="mb-2 grid grid-cols-[auto_1fr] gap-x-3 gap-y-0.5 border-b border-border pb-2">
          {draft.to && (
            <>
              <dt className="text-muted-foreground">{t("answer.draft.to")}</dt>
              <dd className="[overflow-wrap:anywhere]">
                <Marked text={draft.to} />
              </dd>
            </>
          )}
          {draft.about && (
            <>
              <dt className="text-muted-foreground">{t("answer.draft.about")}</dt>
              <dd className="font-medium [overflow-wrap:anywhere]">
                <Marked text={draft.about} />
              </dd>
            </>
          )}
        </dl>
      ) : (
        <p className="mt-0! mb-1! text-xs text-muted-foreground">{t("answer.draft")}</p>
      )}
      <p className="my-0! whitespace-pre-wrap [overflow-wrap:anywhere]">
        <Marked text={draft.text} />
      </p>
      {TO_FILL_IN.test(text) && <p className="mt-2! mb-0! text-xs text-muted-foreground">{t("answer.draft.fillIn")}</p>}
      {/* While the letter is written its buttons hold their place unseen, so that nothing moves at its last word. */}
      <div
        className={cn("mt-3 flex flex-wrap items-center gap-2", state === "writing" && "invisible")}
        aria-hidden={state === "writing" || undefined}
        inert={state === "writing"}
      >
        <Button type="button" variant="outline" size="sm" data-pane-action onClick={() => copy(draft.text)}>
          {copied === "yes" ? <Check aria-hidden /> : <Copy aria-hidden />}
          {copied === "yes" ? t("answer.copied") : copied === "failed" ? t("answer.notCopied") : t("answer.draft.copy")}
        </Button>
        {place && (
          <Button type="button" variant="outline" size="sm" data-pane-action onClick={change}>
            <PencilLine aria-hidden />
            {t("answer.draft.change")}
          </Button>
        )}
        {mail && (
          <PaneActions words="all" className="mt-0 border-t-0 p-0">
            <PaneAction icon={Mail} href={mail}>
              {t("answer.draft.mail")}
            </PaneAction>
          </PaneActions>
        )}
      </div>
    </Frame>
  );
}

const AsText = ({ text }: { text: string }) => <p className="whitespace-pre-wrap">{text.trim()}</p>;

const withUnit = (value: number, unit: string) =>
  `${new Intl.NumberFormat("en", { maximumFractionDigits: 2 }).format(value)}${unit ? (/^[%°]/.test(unit) ? unit : ` ${unit}`) : ""}`;

/** Where something stands on the width of a curve, in percent: at its point, and inside the drawing at both ends. */
const along = (percent: number) => ({
  left: `${percent}%`,
  transform: `translateX(${percent < 15 ? "0" : percent > 85 ? "-100%" : "-50%"})`,
});
/** With few short names under it, a curve names every point; else the first, the middle and the last. */
const FEW = { points: 8, letters: 5 };

/** A line through the numbers. The lowest and the highest say at their point what they are; the ground is a line of its
 * own below both, so that a low value never looks like none. */
function Curve({ text, state }: Block) {
  const id = useId();
  const read = readNumbers(text, state === "writing");
  if (!read) return <AsText text={text} />;
  const { title, unit, points } = read;
  const values = points.map((point) => point.value);
  const [low, high] = [Math.min(...values), Math.max(...values)];
  const x = (at: number) => (points.length > 1 ? (100 * at) / (points.length - 1) : 50);
  const y = (value: number) => (high > low ? 100 * (1 - (value - low) / (high - low)) : 50);
  const all = points.length <= FEW.points && points.every((point) => point.label.length <= FEW.letters);
  const named = all ? points.map((_, at) => at) : [0, Math.floor((points.length - 1) / 2), points.length - 1];
  const ends = points.length === 0 ? [] : [values.indexOf(high), ...(high > low ? [values.indexOf(low)] : [])];
  return (
    <Frame label={title || t("answer.chart")}>
      {title && <h3 className="mt-0! text-xs font-normal! text-muted-foreground">{title}</h3>}
      <div role="img" aria-label={title || t("answer.chart")} aria-describedby={id}>
        <div className="relative h-36 border-b border-border">
          <div className="absolute inset-x-1 inset-y-7">
            <svg
              aria-hidden="true"
              viewBox="0 0 100 100"
              preserveAspectRatio="none"
              className="absolute inset-0 size-full overflow-visible fill-none stroke-primary"
            >
              <polyline
                points={values.map((value, at) => `${x(at).toFixed(1)},${y(value).toFixed(1)}`).join(" ")}
                strokeWidth={2}
                strokeLinejoin="round"
                strokeLinecap="round"
                vectorEffect="non-scaling-stroke"
              />
            </svg>
            {ends.map((at) => {
              const { label, value } = points[at] ?? { label: "", value: 0 };
              const top = y(value);
              return (
                <Fragment key={at}>
                  <span
                    className="absolute size-2 -translate-1/2 rounded-full bg-primary"
                    style={{ left: `${x(at)}%`, top: `${top}%` }}
                  />
                  <span
                    data-end={value === high ? "high" : "low"}
                    className={cn(
                      "absolute whitespace-nowrap text-xs tabular-nums",
                      value === high ? "-mt-6 font-medium" : "mt-1.5 font-medium",
                    )}
                    style={{ ...along(x(at)), top: `${top}%` }}
                  >
                    {all ? withUnit(value, unit) : `${label} ${withUnit(value, unit)}`}
                  </span>
                </Fragment>
              );
            })}
          </div>
        </div>
        <div className="relative mx-1 mt-1 h-4 text-xs text-muted-foreground">
          {[...new Set(named)].map((at) => (
            <span key={at} className="absolute whitespace-nowrap" style={along(x(at))}>
              {points[at]?.label}
            </span>
          ))}
        </div>
      </div>
      <p id={id} className="sr-only">
        {points.length > 0 && t("answer.chart.said", { low: withUnit(low, unit), high: withUnit(high, unit) })}{" "}
        {points.map(({ label, value }) => t("answer.chart.point", { label, value: withUnit(value, unit) })).join(", ")}
      </p>
    </Frame>
  );
}

/** One line for each: its name, its bar and its number, so that long names fit a phone and nothing hangs on colour. */
function Bars({ text, state }: Block) {
  const id = useId();
  const read: Numbers | null = readNumbers(text, state === "writing");
  if (!read) return <AsText text={text} />;
  const { title, unit, points } = read;
  const most = Math.max(...points.map((point) => Math.abs(point.value)), 0) || 1;
  return (
    <Frame label={title || t("answer.chart")}>
      {title && (
        <h3 id={id} className="mt-0! text-xs font-normal! text-muted-foreground">
          {title}
        </h3>
      )}
      <ul aria-labelledby={title ? id : undefined} className="my-0! flex list-none! flex-col gap-2 pl-0!">
        {points.map(({ label, value }, at) => (
          // biome-ignore lint/suspicious/noArrayIndexKey: a bar is its place in the list
          <li key={at} className="my-0! grid grid-cols-[1fr_auto] items-baseline gap-x-3">
            <span className="min-w-0 [overflow-wrap:anywhere]">{label}</span>
            <span className="tabular-nums">{withUnit(value, unit)}</span>
            <span aria-hidden className="col-span-2 mt-1 h-1.5 overflow-hidden rounded-full bg-muted">
              <span
                className="block h-full rounded-full bg-primary"
                style={{ width: `${Math.max(1, (100 * Math.abs(value)) / most)}%` }}
              />
            </span>
          </li>
        ))}
      </ul>
    </Frame>
  );
}

export const FENCES: Fences = { draft: Draft, letter: Draft, chart: Curve, curve: Curve, bars: Bars };
