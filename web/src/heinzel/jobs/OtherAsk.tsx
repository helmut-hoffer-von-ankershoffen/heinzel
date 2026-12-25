// A change of another Heinzel, said to this one (ADR 0198): how that one would be, how it is, and one press. After it, what
// is different stands there with its Undo, as it does on the other one's own page.
import { ArrowRight, Undo2 } from "lucide-react";
import { PaneAction, PaneActions } from "@/components/PaneActions";
import { Button } from "@/components/ui/button";
import { appearanceLook } from "@/heinzel/look";
import { t } from "@/i18n";
import { useHeinzelChanges } from "./changes";
import { JobParts, Part } from "./JobAsk";
import { reasonOf } from "./JobAsks";
import { QuestionCard, type QuestionProps } from "./QuestionCard";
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

export function OtherAsk({ other, ...question }: QuestionProps & { other: Other }) {
  const { was, touches, look, problem } = question.ask;
  const name = seen(other.name);
  const { job, state } = other;
  const time = job && was && onlyWhen(job, was) && !state ? inSentence(whenWords(job.when)) : null;
  return (
    <QuestionCard
      {...question}
      look={look ? appearanceLook(look) : question.look}
      asks={
        time ? t("other.asks.when", { name, when: time }) : t(state ? `other.asks.${state}` : "other.asks", { name })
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

/** What a yes did to the other one: what is different now, each with its Undo. */
export function ChangedOther({ changed }: { changed: NonNullable<Answered["changed"]> }) {
  const { session_id: id, retired } = changed;
  const name = seen(changed.name);
  const made = useHeinzelChanges(id, !retired).data?.changes.filter((one) => changed.changes.includes(one.change_id));
  return (
    <div className="flex flex-col gap-2">
      <p role="status">{retired ? t("other.retired", { name }) : <Saved />}</p>
      {retired ? (
        <BringBack sessionId={id} name={name} />
      ) : (
        made?.map((change) => (
          <div key={change.change_id} className="flex min-w-0 flex-col gap-1">
            <p className="[overflow-wrap:anywhere]">{t("other.done", { name, line: seen(change.line) })}</p>
            <UndoChange sessionId={id} change={change} />
          </div>
        ))
      )}
      <PaneActions className="mt-0">
        <PaneAction icon={ArrowRight} to={`/heinzel/${id}`}>
          {t("jobs.new.page", { name })}
        </PaneAction>
      </PaneActions>
    </div>
  );
}

/** Undo of retiring: it is there again, and its jobs wait until the person starts them. */
function BringBack({ sessionId, name }: { sessionId: string; name: string }) {
  const back = useBringBack(sessionId);
  if (back.isSuccess) return <p role="status">{t("other.back", { name })}</p>;
  return (
    <div className="flex flex-wrap items-center gap-2">
      <Button type="button" data-pane-action disabled={back.isPending} onClick={() => back.mutate()}>
        <Undo2 aria-hidden />
        {t("changes.undo")}
      </Button>
      {back.isError && <p role="alert">{t("changes.failed", { reason: reasonOf(back.error) })}</p>}
    </div>
  );
}
