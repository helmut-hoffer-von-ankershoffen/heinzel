// A widget that shows a whole text (`TextWidget`, ADR 0056): a Heinzel's report, or a post that waits for a yes. The
// card is as high as the text needs, with nothing to scroll in it; only a long report shows its start, and all of it on
// a press. A press on the picture and the name opens the chat of the Heinzel that wrote it. The text is somebody's data:
// small Markdown, no picture, no HTML, no command.
import { type ReactNode, useId, useLayoutEffect, useRef, useState } from "react";
import type { components } from "@/api/schema";
import { AboutNumbers, CARD_HEAD, CARD_SIGN } from "@/components/AboutNumbers";
import { HeinzelAvatar } from "@/components/HeinzelAvatar";
import { Prose } from "@/components/Prose";
import { Button } from "@/components/ui/button";
import { ReportComparison, reportComparison } from "@/heinzel/jobs/ReportComparison";
import { momentWords } from "@/heinzel/jobs/when";
import { appearanceLook } from "@/heinzel/look";
import { useNow } from "@/heinzel/news";
import { t } from "@/i18n";
import { useMinute } from "@/lib/minute";
import { cn } from "@/lib/utils";

export type WholeText = components["schemas"]["TextWidget"];

/** Who wrote it, as it looks now: the card may be from before it was changed. */
function Writer({ heinzel: { session_id, look: then } }: Readonly<{ heinzel: NonNullable<WholeText["heinzel"]> }>) {
  const { look } = useNow(session_id, { look: then });
  return (
    <HeinzelAvatar
      view="bust"
      {...appearanceLook(look)}
      className="pointer-events-none relative size-10 shrink-0 overflow-hidden"
    />
  );
}

/** The chat a press opens, and what the press is called; none when no Heinzel wrote it. */
export const chatOf = ({ heinzel }: WholeText) =>
  heinzel
    ? {
        effect: { kind: "navigate", path: `/heinzel?chat=${heinzel.session_id}` } as const,
        label: t("contrib.text.chat", { name: heinzel.name }),
      }
    : null;

/** "Helga, today at 07:00": who wrote it and when, in words that stay true tomorrow. */
function Origin({ widget }: { widget: WholeText }) {
  const now = useMinute();
  const when = widget.made_at && momentWords(widget.made_at.at, undefined, now);
  const name = widget.heinzel?.name;
  if (!when && !name) return null;
  return (
    <p className="text-xs text-muted-foreground">
      {when && name ? t("contrib.text.by", { name, when }) : when ? t("contrib.text.made", { when }) : name}
    </p>
  );
}

/** What stands of a long text, in rem (`max-h-128`). A morning brief of 150 words, 42 rem on a phone, stands whole. */
const FOLDED = 32;
const A_LITTLE_MORE = 12;
/** Beside another report that shows, a text takes no more room than this (`max-h-64`), so a short one leaves no hole. */
const BESIDE = 16;

/** The start of a long text, and all of it on a press or once the keyboard goes into it. */
function Fold({ active, children }: { active: boolean; children: ReactNode }) {
  const id = useId();
  const text = useRef<HTMLDivElement>(null);
  const [height, setHeight] = useState(0);
  const [open, setOpen] = useState(false);
  useLayoutEffect(() => {
    const element = text.current;
    if (!element) return;
    const measure = () => {
      const rem = Number.parseFloat(getComputedStyle(document.documentElement).fontSize) || 16;
      setHeight(element.offsetHeight / rem);
    };
    measure();
    const observer = new ResizeObserver(measure);
    observer.observe(element);
    return () => observer.disconnect();
  }, []);
  const long = height > FOLDED + A_LITTLE_MORE;
  const folded = active ? long && !open : height > BESIDE;
  return (
    <>
      <div
        id={id}
        data-folded={folded || undefined}
        className={cn(
          folded && (active ? "max-h-128" : "max-h-64"),
          folded && "overflow-hidden [mask-image:linear-gradient(to_bottom,black_80%,transparent)]",
        )}
        onFocusCapture={() => setOpen(true)}
      >
        <div ref={text}>{children}</div>
      </div>
      {long && (
        <Button
          type="button"
          variant="ghost"
          data-pane-action
          aria-expanded={open}
          aria-controls={id}
          onClick={() => setOpen(!open)}
          className="mt-1 self-start px-0"
        >
          {t(open ? "contrib.text.less" : "contrib.text.all")}
        </Button>
      )}
    </>
  );
}

/** hz's own lines about a report, such as what could not be read: plain text, never folded, before the first word of it. */
export const Notes = ({ notes, calm = false }: { notes: readonly string[]; calm?: boolean }) =>
  notes.length > 0 && (
    <ul
      className={cn(
        "mt-2 flex flex-col gap-1 border-l-2 pl-3 text-sm [overflow-wrap:anywhere]",
        calm ? "border-border" : "border-warn",
      )}
    >
      {notes.map((note) => (
        <li key={note}>{note}</li>
      ))}
    </ul>
  );

export function TextCard({
  widget,
  jobReport,
  active = true,
  onOpen,
}: {
  widget: WholeText;
  jobReport: boolean;
  /** False while another view of the card shows. */
  active?: boolean;
  onOpen: () => void;
}) {
  const chat = chatOf(widget);
  const comparison = jobReport && !widget.notes?.length ? reportComparison(widget.text) : null;
  const body = comparison?.body ?? widget.text;
  const text = body && (
    <Prose small className="mt-2 text-sm">
      {body}
    </Prose>
  );
  return (
    <>
      <div
        data-widget-head=""
        data-about={widget.about ? "" : undefined}
        className={widget.about ? cn(CARD_HEAD, "flow-root") : undefined}
      >
        <div className="relative -m-1 flex max-w-full items-center gap-3 p-1 sm:w-fit">
          {chat && (
            <Button
              type="button"
              variant="ghost"
              aria-label={chat.label}
              title={chat.label}
              onClick={onOpen}
              className="absolute inset-0 h-auto"
            />
          )}
          {widget.heinzel && <Writer heinzel={widget.heinzel} />}
          <div className="pointer-events-none relative min-w-0 [overflow-wrap:anywhere]">
            <h3 className="font-semibold">{widget.title}</h3>
            <Origin widget={widget} />
          </div>
        </div>
        <AboutNumbers about={widget.about} className={CARD_SIGN} />
      </div>
      {/* A first report that is being written is nothing to worry about; whatever went wrong is. */}
      <Notes notes={widget.notes ?? []} calm={!widget.text.trim() && !widget.actions?.length} />
      {comparison && (
        <div className="mt-2">
          <ReportComparison data={comparison} />
        </div>
      )}
      {/* What a button answers for is always read whole. A newer report starts folded again. */}
      {!body.trim() ? null : widget.actions?.length ? (
        text
      ) : (
        <Fold key={widget.made_at?.at} active={active}>
          {text}
        </Fold>
      )}
    </>
  );
}
