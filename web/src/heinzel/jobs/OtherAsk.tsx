// A change of another Heinzel, said to this one (ADR 0198): how that one would be, how it is, and one press. What came of
// it stands under the answer that asked (`CardResults`).
import { HeinzelAvatar } from "@/components/HeinzelAvatar";
import { appearanceLook } from "@/heinzel/look";
import { type Now, useNow } from "@/heinzel/news";
import { AskedRule } from "@/heinzel/rule/ShowRule";
import { t } from "@/i18n";
import { WhoseClock } from "@/place/WhoseClock";
import { JobParts, Part } from "./JobAsk";
import { choiceOf, JobCosts, sameChoice } from "./JobCosts";
import { QuestionCard, type QuestionProps } from "./QuestionCard";
import { useHeinzelJobs } from "./queries";
import type { HeinzelAsk, HeinzelJob } from "./types";
import { inSentence, jobWhen, momentWords, timeWords } from "./when";
import { lines, seen } from "./words";

type Other = NonNullable<HeinzelAsk["other"]>;

/** Whether the time is all that would be different: then the card is one line, and one line of how it is. */
const onlyWhen = (job: HeinzelJob, was: HeinzelJob) =>
  jobWhen(job) !== jobWhen(was) && JSON.stringify({ ...job, when: null }) === JSON.stringify({ ...was, when: null });

/** Whom a card is about; one of several jobs by its name, for “Anton” alone does not say which one. */
const whom = (name: string, title: string | undefined) => (title ? t("other.of", { name, title: seen(title) }) : name);

/** Its name, its look and what it is there for, as they would be; the look as two figures, for that says it best. */
function ItselfParts({
  itself,
  today,
  name,
  wasRole,
}: {
  itself: NonNullable<Other["itself"]>;
  /** How it looks now. */
  today: Now["look"] | null;
  name: string;
  wasRole: string;
}) {
  const figures = itself.look && today ? { now: today, after: itself.look } : null;
  return (
    <>
      {itself.name && <Part label={t("other.name")} now={seen(itself.name)} before={seen(name)} />}
      {figures && (
        <section aria-label={t("other.look")} className="flex min-w-0 flex-col gap-2">
          <div className="flex items-end gap-6">
            {(["now", "after"] as const).map((when) => (
              <figure key={when} className="flex flex-col items-center gap-1">
                <HeinzelAvatar {...appearanceLook(figures[when])} className="h-24 w-auto" />
                <figcaption className="text-xs text-muted-foreground">{t(`other.look.${when}`)}</figcaption>
              </figure>
            ))}
          </div>
          {itself.looks && <p className="[overflow-wrap:anywhere]">{itself.looks}</p>}
        </section>
      )}
      {itself.role && (
        <Part label={t("changes.part.role")} now={lines(itself.role)} before={wasRole ? lines(wasRole) : null} />
      )}
    </>
  );
}

export function OtherAsk({ other, ...question }: QuestionProps & { other: Other }) {
  const { was, touches, problem } = question.ask;
  const { job, state, itself, job_is: comes } = other;
  // The card comes anew when that one has changed; until then its face and its name are right already.
  const now = useNow(other.session_id, { name: other.name, look: question.ask.look ?? undefined });
  const name = seen(now.name ?? other.name);
  const look = question.ask.look && now.look;
  const zone = useHeinzelJobs(question.ask.session_id).data?.zone;
  // What a job runs on is not what the Heinzel itself runs on in its chat, so there the only job is named, too.
  const model = !!job && !!was && !sameChoice(choiceOf(job), choiceOf(was));
  const who = whom(name, other.several || model ? (touches[0] ?? was)?.title : undefined);
  const time = job && was && onlyWhen(job, was) && !state ? inSentence(jobWhen(job)) : null;
  return (
    <QuestionCard
      {...question}
      look={look ? appearanceLook(look) : null}
      asks={
        time
          ? t("other.asks.when", { name: who, when: time })
          : t(comes ? `other.asks.${comes}` : state ? `other.asks.${state}` : "other.asks", {
              name: comes ? name : who,
            })
      }
      yes={t(comes ? `other.yes.${comes}` : state && !job ? `other.yes.${state}` : "other.yes", { name })}
      no={t("other.no")}
      final={state === "retire"}
      unable={problem !== null}
    >
      {problem ? (
        <p role="alert">{problem}</p>
      ) : time && was ? (
        <>
          <p className="text-muted-foreground [overflow-wrap:anywhere]">
            {t("other.was", { when: inSentence(jobWhen(was)) })}
          </p>
          <AskedRule rule={job?.when.rule} />
          <WhoseClock />
        </>
      ) : itself ? (
        <ItselfParts
          itself={itself}
          today={itself.was_look && (now.look ?? itself.was_look)}
          name={now.name ?? other.name}
          wasRole={question.ask.was_role}
        />
      ) : job ? (
        <>
          <JobParts job={job} was={was} />
          <JobCosts sessionId={other.session_id} job={job} was={was} />
        </>
      ) : (
        touches.length > 0 && (
          <Part
            label={t(comes === "gone" ? "other.goesAway" : state === "resume" ? "other.goes" : "other.stops")}
            now={touches.map((each) => timeWords(each, touches.length === 1 && comes !== "gone")).join("\n")}
            before={null}
          />
        )
      )}
      {other.until && !problem && <p>{t("other.until", { when: momentWords(other.until, zone) })}</p>}
      {state === "retire" && !problem && <p>{t("other.retireKeeps", { name })}</p>}
    </QuestionCard>
  );
}
