// The one question about what a Heinzel may use, and its one press (ADR 0194): what is new first, then what it has
// already or would lose. A yes covers all that stands on the card, for all of its jobs. The words are hz's own; the
// reason is marked as the Heinzel's.
import { Undo2 } from "lucide-react";
import { useEffect, useId, useState } from "react";
import { HeinzelAvatar } from "@/components/HeinzelAvatar";
import type { HeinzelLook } from "@/components/heinzel";
import { Button } from "@/components/ui/button";
import { t } from "@/i18n";
import { changeOf } from "./access";
import { Fact, MayFacts, ReadsFact } from "./Facts";
import type { Access, HeinzelAsk } from "./types";

/** How long the buttons rest after the text under them was replaced, so that no press meets words nobody has read. */
export const REREAD_MS = 1_500;

/** The entries of one kind of change; a label only where there is more than one kind. */
function Part({ label, may, home }: { label: string | null; may: Access["may"]; home?: string }) {
  const id = useId();
  if (may.length === 0) return null;
  return (
    <div className="flex min-w-0 flex-col gap-1.5">
      {label && (
        <h4 id={id} className="text-xs font-medium text-muted-foreground">
          {label}
        </h4>
      )}
      <ul aria-labelledby={label ? id : undefined} className="flex flex-col gap-2">
        <MayFacts may={may} home={home} />
      </ul>
    </div>
  );
}

export function AccessAsk({
  ask,
  access,
  name,
  look,
  home,
  busy,
  problem,
  onAnswer,
}: {
  ask: HeinzelAsk;
  access: Access;
  name: string;
  look: HeinzelLook;
  home?: string;
  busy: boolean;
  /** Why the last press did not count, in hz's words. */
  problem?: string | null;
  onAnswer: (yes: boolean, digest: string) => void;
}) {
  const title = useId();
  const note = useId();
  // The text the buttons stand for. Another one under the same card is said, and the buttons wait until it can be read.
  const [text, setText] = useState({ digest: ask.digest, changed: false, resting: false });
  if (text.digest !== ask.digest) setText({ digest: ask.digest, changed: true, resting: true });
  useEffect(() => {
    if (!text.resting) return;
    const timer = setTimeout(() => setText((now) => ({ ...now, resting: false })), REREAD_MS);
    return () => clearTimeout(timer);
  }, [text]);
  const { added, kept, lost } = changeOf(access, ask.has);
  const several = kept.length > 0 || lost.length > 0;
  return (
    <section
      aria-labelledby={title}
      aria-describedby={text.changed ? note : undefined}
      className="flex min-w-0 flex-col gap-3 rounded-lg border border-warn bg-card p-4 text-sm"
    >
      <div className="flex items-center gap-3">
        <HeinzelAvatar view="bust" {...look} className="size-10 shrink-0 overflow-hidden" />
        <h3 id={title} className="min-w-0 flex-1 font-semibold [overflow-wrap:anywhere]">
          {t(ask.by === "heinzel" ? "jobs.may.asks" : "jobs.may.yours", { name })}
        </h3>
      </div>
      {text.changed && (
        <p id={note} role="status" className="text-warn">
          {t("jobs.ask.changed")}
        </p>
      )}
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
      <Part label={several ? t("jobs.may.new") : null} may={added} home={home} />
      <Part label={t("jobs.may.kept")} may={kept} home={home} />
      <Part label={t("jobs.may.lost")} may={lost} home={home} />
      {several && <hr className="border-border" />}
      <ul className="flex flex-col gap-2">
        <ReadsFact access={access} />
        <Fact icon={Undo2}>{t("jobs.may.all")}</Fact>
      </ul>
      {problem && <p role="alert">{problem}</p>}
      <div className="flex flex-wrap gap-2">
        {([true, false] as const).map((yes) => (
          <Button
            key={String(yes)}
            type="button"
            variant={yes ? "solid" : "outline"}
            data-pane-action
            disabled={busy || text.resting}
            onClick={() => onAnswer(yes, text.digest)}
          >
            {t(yes ? "jobs.may.yes" : "jobs.new.notNow")}
          </Button>
        ))}
      </div>
    </section>
  );
}
