// A change of another Heinzel, said to this one (ADR 0198): how that one would be, how it is, and one press. After it, what
// is different stands there with its Undo, as it does on the other one's own page.
import { ArrowRight, Undo2 } from "lucide-react";
import { useId } from "react";
import { useNavigate } from "react-router";
import type { HeinzelLook } from "@/components/heinzel";
import { Button } from "@/components/ui/button";
import { appearanceLook } from "@/heinzel/look";
import { t } from "@/i18n";
import { cn } from "@/lib/utils";
import { type HeinzelChange, useHeinzelChanges } from "./changes";
import { JobParts, Part } from "./JobAsk";
import { reasonOf } from "./JobAsks";
import { CARD, CardHead, QuestionCard, type QuestionProps } from "./QuestionCard";
import { useBringBack } from "./queries";
import { Saved } from "./Saved";
import type { Answered, HeinzelAsk, HeinzelJob } from "./types";
import { UndoChange } from "./UndoChange";
import { inSentence, timeWords, whenWords } from "./when";
import { seen } from "./words";

type Other = NonNullable<HeinzelAsk["other"]>;

/** Whether the time is all that would be different: then the card is one line, and one line of how it is. */
const onlyWhen = (job: HeinzelJob, was: HeinzelJob) =>
  whenWords(job.when) !== whenWords(was.when) &&
  JSON.stringify({ ...job, when: null }) === JSON.stringify({ ...was, when: null });

/** Whom a card is about; one of several jobs by its name, for “Anton” alone does not say which one. */
const whom = (name: string, title: string | undefined) => (title ? t("other.of", { name, title: seen(title) }) : name);

export function OtherAsk({ other, ...question }: QuestionProps & { other: Other }) {
  const { was, touches, look, problem } = question.ask;
  const name = seen(other.name);
  const { job, state } = other;
  const who = whom(name, other.several ? touches[0]?.title : undefined);
  const time = job && was && onlyWhen(job, was) && !state ? inSentence(whenWords(job.when)) : null;
  return (
    <QuestionCard
      {...question}
      look={look ? appearanceLook(look) : question.look}
      asks={
        time
          ? t("other.asks.when", { name: who, when: time })
          : t(state ? `other.asks.${state}` : "other.asks", { name: who })
      }
      yes={t(state && !job ? `other.yes.${state}` : "other.yes", { name })}
      no={t("other.no")}
      final={state === "retire"}
      unable={problem !== null}
    >
      {problem ? (
        <p role="alert">{problem}</p>
      ) : time && was ? (
        <p className="text-muted-foreground [overflow-wrap:anywhere]">
          {t("other.was", { when: inSentence(whenWords(was.when)) })}
        </p>
      ) : job ? (
        <JobParts job={job} was={was} />
      ) : (
        touches.length > 0 && (
          <Part
            label={t(state === "resume" ? "other.goes" : "other.stops")}
            now={touches.map((each) => timeWords(each, touches.length === 1)).join("\n")}
            before={null}
          />
        )
      )}
      {state === "retire" && !problem && <p>{t("other.retireKeeps", { name })}</p>}
    </QuestionCard>
  );
}

/** One matter of a change in hz's own words, when it is only about when a job runs. */
const onlyTimes = (change: HeinzelChange | undefined) => {
  const [part, ...more] = change?.parts ?? [];
  return part?.what === "when" && more.length === 0 ? seen(part.now) : null;
};

/**
 * What a yes did to the other one: the card stays, with the same face. All it says is read from that Heinzel's own list
 * of changes, never from the question, so a change that was saved in another way is seen here.
 */
export function ChangedOther({
  changed,
  look,
  several,
}: {
  changed: NonNullable<Answered["changed"]>;
  look: HeinzelLook | undefined;
  /** It has more than one job, so the card goes on to say which one. */
  several: boolean;
}) {
  const { session_id: id, retired } = changed;
  const navigate = useNavigate();
  const title = useId();
  const back = useBringBack(id);
  const all = useHeinzelChanges(id, !retired).data?.changes ?? [];
  const made = all.filter((one) => changed.changes.includes(one.change_id));
  const name = seen(changed.name);
  const [only, ...others] = made;
  // Taken back, the times are those of the change that took it back.
  const now = only?.undone ? all.find((one) => one.undoes.includes(only.change_id)) : only;
  const when = others.length === 0 ? onlyTimes(now) : null;
  const open = (
    <Button type="button" data-pane-action onClick={() => void navigate(`/heinzel/${id}`)}>
      <ArrowRight aria-hidden />
      {t("jobs.new.page", { name })}
    </Button>
  );
  return (
    <section aria-labelledby={title} className={cn(CARD, "border-border")}>
      <CardHead id={title} look={look ?? {}}>
        {retired
          ? t(back.isSuccess ? "other.back" : "other.retired", { name })
          : when
            ? t("other.asks.when", { name: whom(name, several ? now?.title : undefined), when })
            : name}
      </CardHead>
      {!only?.undone && <p role="status">{back.isSuccess ? t("other.back.jobs") : <Saved />}</p>}
      {only && others.length === 0 && !when && <p className="[overflow-wrap:anywhere]">{seen((now ?? only).line)}</p>}
      {others.length > 0 &&
        made.map((change) => (
          <div key={change.change_id} className="flex min-w-0 flex-col gap-1">
            <p className="[overflow-wrap:anywhere]">{seen(change.line)}</p>
            <UndoChange sessionId={id} change={change} />
          </div>
        ))}
      <div className="flex flex-wrap items-center gap-2">
        {retired && !back.isSuccess && (
          <Button type="button" data-pane-action disabled={back.isPending} onClick={() => back.mutate()}>
            <Undo2 aria-hidden />
            {t("changes.undo")}
          </Button>
        )}
        {only && others.length === 0 && <UndoChange sessionId={id} change={only} />}
        {open}
      </div>
      {back.isError && <p role="alert">{t("changes.failed", { reason: reasonOf(back.error) })}</p>}
    </section>
  );
}
