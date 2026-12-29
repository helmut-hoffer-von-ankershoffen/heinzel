// "Show the rule" (ADR 0264): the expression of a task on a trigger, what each part says now, and the last times it
// turned, so that "why did it not run?" has an answer. It is to look at; what should be different is said in the chat.
import { Check, ChevronDown, CircleHelp, Copy, MessageCircle, Minus, Settings2, Zap } from "lucide-react";
import { useId, useState } from "react";
import { useNavigate } from "react-router";
import { useCopy } from "@/chat/answer/copy";
import { NotYet } from "@/chat/inside/Block";
import { useSettingsTarget } from "@/components/SettingsShortcut";
import { Button } from "@/components/ui/button";
import { momentWords } from "@/heinzel/jobs/when";
import { seen } from "@/heinzel/jobs/words";
import { t } from "@/i18n";
import { cn } from "@/lib/utils";
import { Expression } from "./Expression";
import { type RuleLine, type RulePart, type TaskRule, useTaskRule } from "./queries";
import { useSay } from "./useSay";
import { linesOf, type Rule, turned } from "./words";

const ICON = { yes: Check, no: Minus, unknown: CircleHelp } as const;
const standing = (so: boolean | null) => (so === null ? "unknown" : so ? "yes" : "no");

/** How one part stands: what it says now, whether that counts, since when, and when hz looks. */
function Stands({ text, part, zone }: { text: string; part: RulePart; zone: string | undefined }) {
  const not = turned(text);
  const holds = part.known ? part.holds : null;
  const Icon = ICON[standing(holds === null ? null : holds !== not)];
  const now =
    holds === null
      ? t("rule.part.unknown", { why: seen(part.why) })
      : t(`rule.part.${not ? (holds ? "notYes" : "notNo") : holds ? "yes" : "no"}`, { value: seen(part.value) });
  const since = part.since && t("rule.since", { when: momentWords(part.since, zone) });
  const looks = [
    part.looked_at && t("rule.looked", { when: momentWords(part.looked_at, zone) }),
    part.next_look && t("rule.next", { when: momentWords(part.next_look, zone) }),
  ].filter(Boolean);
  return (
    <div className="flex items-start gap-1.5 text-sm">
      <Icon aria-hidden className="mt-0.5 size-4 shrink-0" />
      <div className="min-w-0 [overflow-wrap:anywhere]">
        <p>{[now, since].filter(Boolean).join(", ")}</p>
        {looks.length > 0 && <p className="text-xs text-muted-foreground">{looks.join(", ")}</p>}
      </div>
    </div>
  );
}

function Turned({ change, zone }: { change: TaskRule["changes"][number]; zone: string | undefined }) {
  const at = momentWords(change.at, zone);
  const when = change.late ? t("rule.late", { when: at }) : at;
  const said = t(change.became ? "rule.became" : "rule.stopped", {
    when: `${when.slice(0, 1).toUpperCase()}${when.slice(1)}`,
  });
  const ran = change.woken ? t("rule.ran") : change.why ? t("rule.ranNot", { why: seen(change.why) }) : "";
  return (
    <li className="flex flex-col gap-0.5 [overflow-wrap:anywhere]">
      <p>{[`${said}.`, ran].filter(Boolean).join(" ")}</p>
      {change.because.length > 0 && (
        <p className="text-xs text-muted-foreground">{change.because.map(seen).join("; ")}</p>
      )}
    </li>
  );
}

function Whole({ rule, zone }: { rule: TaskRule; zone: string | undefined }) {
  const navigate = useNavigate();
  const settings = useSettingsTarget("hz.wake_rules");
  const since = rule.since && t("rule.since", { when: momentWords(rule.since, zone) });
  const now = t(`rule.whole.${standing(rule.outcome)}`);
  return (
    <>
      {rule.switched_off ? (
        <div className="flex flex-col items-start gap-2">
          <p className="border-l-2 border-warn pl-3">{t("rule.off")}</p>
          <Button type="button" className="min-h-11" onClick={() => void navigate(settings)}>
            <Settings2 aria-hidden />
            {t("rule.off.open")}
          </Button>
        </div>
      ) : (
        !rule.active && <p className="border-l-2 border-warn pl-3">{t("rule.rests")}</p>
      )}
      <p>
        <span className="text-muted-foreground">{t("rule.whole")}: </span>
        <strong className="font-medium">{[now, since].filter(Boolean).join(", ")}</strong>
      </p>
    </>
  );
}

function Shown({
  sessionId,
  taskId,
  title,
  zone,
}: {
  sessionId: string;
  taskId: string;
  title: string;
  zone: string | undefined;
}) {
  const read = useTaskRule(sessionId, taskId);
  const [copied, copy] = useCopy();
  const say = useSay(sessionId);
  const rule = read.data;
  if (!rule) return <NotYet read={read} failed={t("rule.failed")} />;
  const wakes = t(`rule.wake.${rule.wake}`);
  return (
    <>
      <p>{wakes}</p>
      <Expression<RuleLine>
        lines={rule.lines}
        label={wakes}
        beside={({ text, part }) => part && <Stands text={text} part={part} zone={zone} />}
      />
      <Whole rule={rule} zone={zone} />
      <section className="flex flex-col gap-2">
        <h5 className="text-xs font-medium text-muted-foreground">{t("rule.changes")}</h5>
        {rule.changes.length === 0 ? (
          <p>{t("rule.changes.none")}</p>
        ) : (
          <ul className="flex flex-col gap-2">
            {rule.changes.map((change) => (
              <Turned key={`${change.at} ${change.became}`} change={change} zone={zone} />
            ))}
          </ul>
        )}
      </section>
      <div data-row-actions="" className="flex flex-wrap gap-2">
        <Button type="button" className="min-h-11" onClick={() => copy(rule.text)}>
          {copied === "yes" ? <Check aria-hidden /> : <Copy aria-hidden />}
          <span role="status">{t(copied === "no" ? "rule.copy" : `rule.copy.${copied}`)}</span>
        </Button>
        <Button type="button" className="min-h-11" onClick={() => say("change", title)}>
          <MessageCircle aria-hidden />
          {t("rule.change")}
        </Button>
      </div>
    </>
  );
}

/** One press opens the rule of a task that stands, with its values as hz found them last. */
export function ShowRule(props: { sessionId: string; taskId: string; title: string; zone: string | undefined }) {
  const id = useId();
  const [open, setOpen] = useState(false);
  return (
    <div className="flex min-w-0 flex-col gap-3">
      <Button
        type="button"
        aria-expanded={open}
        aria-controls={id}
        aria-label={t("rule.showOf", { title: props.title })}
        className="min-h-11 self-start"
        onClick={() => setOpen(!open)}
      >
        <Zap aria-hidden />
        {t("rule.show")}
        <ChevronDown aria-hidden className={cn("size-4", open && "rotate-180")} />
      </Button>
      <div
        id={id}
        hidden={!open}
        className="flex min-w-0 flex-col gap-4 rounded-lg border border-border bg-background p-3 text-sm"
      >
        {open && <Shown {...props} />}
      </div>
    </div>
  );
}

/** The same expression on a card, before a yes: there are no values yet, for hz does not look before. */
export function AskedRule({ rule }: { rule: Rule | null | undefined }) {
  const lines = rule ? linesOf(rule) : [];
  if (!rule || lines.length === 0) return null;
  const wakes = t(`rule.wake.${rule.wake ?? "true"}`);
  return (
    <details className="group min-w-0">
      <summary className="flex min-h-11 w-fit cursor-pointer list-none items-center gap-1.5 [&::-webkit-details-marker]:hidden">
        <Zap aria-hidden className="size-4" />
        {t("rule.show")}
        <ChevronDown aria-hidden className="size-4 text-muted-foreground group-open:rotate-180" />
      </summary>
      <div className="flex min-w-0 flex-col gap-3 rounded-lg border border-border bg-background p-3">
        <p>{wakes}</p>
        <Expression lines={lines} label={wakes} />
        <p className="text-muted-foreground">{t("rule.beforeYes")}</p>
      </div>
    </details>
  );
}
