// The one question about what a Heinzel may use, and its one press (ADR 0194): what is new first, then what it has
// already or would lose. A yes covers all that stands on the card, for all of its jobs. The words are hz's own; the
// reason is marked as the Heinzel's.
import { Undo2 } from "lucide-react";
import { useId } from "react";
import { t } from "@/i18n";
import { changeOf } from "./access";
import { BetweenFact } from "./BetweenFact";
import { ConnectButton, Fact, MayFacts, ReadsFact } from "./Facts";
import { FolderFacts } from "./Folder";
import { QuestionCard, type QuestionProps } from "./QuestionCard";
import type { Access, Source } from "./types";

/** The entries of one kind of change; a label only where there is more than one kind. */
type PartProps = {
  label: string | null;
  may: Access["may"];
  home?: string;
  sources: readonly Source[];
  has?: Access;
};
function Part({ label, ...props }: PartProps) {
  const id = useId();
  if (props.may.length === 0) return null;
  return (
    <div className="flex min-w-0 flex-col gap-1.5">
      {label && (
        <h4 id={id} className="text-xs font-medium text-muted-foreground">
          {label}
        </h4>
      )}
      <ul aria-labelledby={label ? id : undefined} className="flex flex-col gap-2">
        <MayFacts {...props} />
      </ul>
    </div>
  );
}

type AccessProps = { access: Access; home?: string; sources?: readonly Source[]; jobs?: readonly string[] };

export function AccessAsk({ access, home, sources = [], jobs, ...question }: QuestionProps & AccessProps) {
  const { ask, name } = question;
  const { added, kept, lost } = changeOf(access, ask.has);
  const from = { home, sources };
  const several = kept.length > 0 || lost.length > 0;
  return (
    <QuestionCard
      {...question}
      problem={question.problem ?? ask.problem}
      unable={Boolean(ask.problem)}
      asks={t(ask.by === "heinzel" ? "jobs.may.asks" : "jobs.may.yours", { name })}
      yes={t("jobs.may.yes")}
      no={t("jobs.new.notNow")}
      way={<ConnectButton may={added} sources={sources} />}
    >
      <Part label={several ? t("jobs.may.new") : null} may={added} {...from} has={ask.has} />
      <Part label={t("jobs.may.kept")} may={kept} {...from} />
      <Part label={t("jobs.may.lost")} may={lost} {...from} />
      {several && <hr className="border-border" />}
      <ul className="flex flex-col gap-2">
        <ReadsFact access={access} />
        <FolderFacts access={{ may: added }} servers={ask.servers} jobs={jobs} />
        <BetweenFact access={access} />
        <Fact icon={Undo2}>{t("jobs.may.all", { name })}</Fact>
      </ul>
      {added.length > 0 && <p>{t("jobs.may.until", { name })}</p>}
    </QuestionCard>
  );
}
