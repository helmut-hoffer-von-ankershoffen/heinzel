// The open questions of one Heinzel, wherever they stand: the chat, its page, Today. A press sends the digest of the
// text on the screen and nothing else; after a yes the card becomes one line with "Try it now", after a no it is gone.
import { type ComponentProps, useEffect, useRef, useState } from "react";
import { ApiError } from "@/api/client";
import type { HeinzelLook } from "@/components/heinzel";
import { t } from "@/i18n";
import type { NewHeinzel } from "./access";
import { JobAsk } from "./JobAsk";
import { CreatedHeinzel, NewHeinzelCard } from "./NewHeinzelCard";
import { OnLine } from "./OnLine";
import { useAnswerAsk, useHeinzelJobs } from "./queries";
import type { HeinzelAsk, HeinzelJobs } from "./types";
import { useWhoPays } from "./WhoPays";

/** One place on the screen for one matter: a job that is asked for anew keeps its card, and the card says so. */
const place = (ask: HeinzelAsk) => ask.job?.job_id ?? ask.ask_id;

/** hz's own sentence; for anything that is not hz's answer, words that fit every failure. */
export const reasonOf = (error: unknown): string =>
  error instanceof ApiError && !/^HTTP \d+$/.test(error.message)
    ? `${error.message.replace(/[.!]?$/, "")}.`
    : t("jobs.noAnswer");

type Said = { place: string; yes: boolean; jobId: string | null; heinzel: NewHeinzel | null; created: string | null };
type Refused = { place: string; digest: string; reason: string };

/** The card with the line that says who pays; read only while a question stands there. */
function PaidAsk(props: Omit<ComponentProps<typeof JobAsk>, "pays">) {
  return <JobAsk {...props} pays={useWhoPays(props.ask.session_id)} />;
}

export function JobAsks({
  sessionId,
  name,
  look,
  refresh = "",
  only,
  onAnswered,
}: {
  sessionId: string;
  name: string;
  look: HeinzelLook;
  /** Whatever may have brought a new question, such as the newest message of the chat: read again when it changes. */
  refresh?: string;
  /** Only the question with this id: the last step of the form. */
  only?: string;
  onAnswered?: (yes: boolean) => void;
}) {
  const query = useHeinzelJobs(sessionId);
  const answer = useAnswerAsk(sessionId);
  const box = useRef<HTMLElement>(null);
  const [said, setSaid] = useState<Said | null>(null);
  const [refused, setRefused] = useState<Refused | null>(null);
  const { refetch } = query;
  const asked = useRef(refresh);
  useEffect(() => {
    if (asked.current !== refresh) void refetch();
    asked.current = refresh;
  }, [refresh, refetch]);
  if (query.isError && !query.data) return <p role="alert">{t("jobs.ask.unavailable")}</p>;
  const jobs: HeinzelJobs | undefined = query.data;
  const open = (jobs?.asks ?? []).filter((ask) => ask.state === "open" && (!only || ask.ask_id === only));
  const gone = refused && !open.some((ask) => place(ask) === refused.place);
  if (!jobs || (open.length === 0 && !said && !gone)) return null;
  const press = (ask: HeinzelAsk, yes: boolean, digest: string) => {
    if (answer.isPending) return;
    setRefused(null);
    answer.mutate(
      { ask_id: ask.ask_id, digest, yes },
      {
        onSuccess: ({ created = null }) => {
          setSaid({ place: place(ask), yes, jobId: ask.job?.job_id ?? null, heinzel: ask.heinzel, created });
          onAnswered?.(yes);
          box.current?.focus(); // the pressed card goes away: the keyboard stays where it was
        },
        onError: (error) => setRefused({ place: place(ask), digest, reason: reasonOf(error) }),
      },
    );
  };
  const line = said?.yes && said.jobId && !open.some((ask) => place(ask) === said.place) ? said.jobId : null;
  return (
    <section
      ref={box}
      tabIndex={-1}
      aria-label={t("jobs.ask.list", { name })}
      className="flex flex-col gap-2 text-sm outline-none"
    >
      {gone && <p role="alert">{t("jobs.ask.closed")}</p>}
      {said && !said.yes && (
        <p role="status" className="text-muted-foreground">
          {t(said.heinzel ? "jobs.new.no" : "jobs.done.no")}
        </p>
      )}
      {said?.heinzel && said.created && <CreatedHeinzel sessionId={said.created} heinzel={said.heinzel} />}
      {line && <OnLine sessionId={sessionId} name={name} jobs={jobs} jobId={line} />}
      {open.length > 0 && (
        <ol className="flex flex-col gap-2">
          {open.map((ask) => {
            const last = refused?.place === place(ask) ? refused : null;
            const card = {
              home: jobs.home,
              // A refused text is not sent again before hz has said what stands now.
              busy: answer.isPending || (last !== null && query.isFetching),
              problem: last && last.digest === ask.digest ? last.reason : null,
            };
            return (
              <li key={place(ask)}>
                {ask.heinzel ? (
                  <NewHeinzelCard {...card} heinzel={ask.heinzel} onAnswer={(yes) => press(ask, yes, ask.digest)} />
                ) : (
                  <PaidAsk
                    {...card}
                    ask={ask}
                    name={name}
                    look={look}
                    together={jobs.together_minutes}
                    onAnswer={(yes, digest) => press(ask, yes, digest)}
                  />
                )}
              </li>
            );
          })}
        </ol>
      )}
    </section>
  );
}
