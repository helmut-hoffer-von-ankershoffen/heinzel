// The one question about what a Heinzel may use, and its one press (ADR 0194): what is new first, then what it has
// already or would lose. A yes covers all that stands on the card, for all of its jobs. The words are hz's own; the
// reason is marked as the Heinzel's.
import { Undo2 } from "lucide-react";
import { useId } from "react";
import { t } from "@/i18n";
import { changeOf } from "./access";
import { Fact, MayFacts, ReadsFact } from "./Facts";
import { QuestionCard, type QuestionProps } from "./QuestionCard";
import type { Access } from "./types";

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

export function AccessAsk({ access, home, ...question }: QuestionProps & { access: Access; home?: string }) {
  const { ask, name } = question;
  const { added, kept, lost } = changeOf(access, ask.has);
  const several = kept.length > 0 || lost.length > 0;
  return (
    <QuestionCard
      {...question}
      asks={t(ask.by === "heinzel" ? "jobs.may.asks" : "jobs.may.yours", { name })}
      yes={t("jobs.may.yes")}
      no={t("jobs.new.notNow")}
    >
      <Part label={several ? t("jobs.may.new") : null} may={added} home={home} />
      <Part label={t("jobs.may.kept")} may={kept} home={home} />
      <Part label={t("jobs.may.lost")} may={lost} home={home} />
      {several && <hr className="border-border" />}
      <ul className="flex flex-col gap-2">
        <ReadsFact access={access} />
        <Fact icon={Undo2}>{t("jobs.may.all")}</Fact>
      </ul>
    </QuestionCard>
  );
}
