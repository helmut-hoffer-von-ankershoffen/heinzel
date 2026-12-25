// The open questions of one Heinzel, wherever they stand: the chat, its page, Today. A press sends the digest of the
// text on the screen and nothing else; after a yes the card becomes one line with "Try it now", after a no it is gone.
import { type ComponentProps, useEffect, useRef, useState } from "react";
import { ApiError } from "@/api/client";
import type { HeinzelLook } from "@/components/heinzel";
import { t } from "@/i18n";
import { JobAsk } from "./JobAsk";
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

type Said = { place: string; title: string; yes: boolean; jobId: string | null };
type Refused = { place: string; digest: string; reason: string };

/** The card with the line that says who pays; read only while a question stands there. */
function PaidAsk(props: Omit<ComponentProps<typeof JobAsk>, "pays">) {
  return <JobAsk {...props} pays={useWhoPays(props.ask.session_id, props.ask.heinzel !== null)} />;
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
        onSuccess: () => {
          setSaid({ place: place(ask), title: ask.job?.title ?? "", yes, jobId: ask.job?.job_id ?? null });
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
          {t("jobs.done.no")}
        </p>
      )}
      {line && <OnLine sessionId={sessionId} name={name} jobs={jobs} jobId={line} />}
      {open.length > 0 && (
        <ol className="flex flex-col gap-2">
          {open.map((ask) => {
            const last = refused?.place === place(ask) ? refused : null;
            return (
              <li key={place(ask)}>
                <PaidAsk
                  ask={ask}
                  name={name}
                  look={look}
                  home={jobs.home}
                  together={jobs.together_minutes}
                  // A refused text is not sent again before hz has said what stands now.
                  busy={answer.isPending || (last !== null && query.isFetching)}
                  problem={last && last.digest === ask.digest ? last.reason : null}
                  onAnswer={(yes, digest) => press(ask, yes, digest)}
                />
              </li>
            );
          })}
        </ol>
      )}
    </section>
  );
}
