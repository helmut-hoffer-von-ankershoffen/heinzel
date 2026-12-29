// The open questions of one Heinzel, wherever they stand: the chat, its page, Today. A press sends the digest of the
// text on the screen and nothing else; after a yes the card says what came of it, after a no it is gone.
import { type ReactNode, useEffect, useRef, useState } from "react";
import { ApiError } from "@/api/client";
import { useThere } from "@/api/there";
import { useSteadyCards } from "@/chat/firstClick";
import type { HeinzelLook } from "@/components/heinzel";
import { appearanceLook } from "@/heinzel/look";
import { HearsAsk } from "@/heinzel/outside/HearsAsk";
import { WakeAsk } from "@/heinzel/own/WakeAsk";
import { SkillAsk } from "@/heinzel/skills/SkillAsk";
import { t } from "@/i18n";
import { useFollows } from "@/lib/useFollows";
import { ProfileAsk, ProfileDone } from "@/profile/ProfileAsk";
import { AccessAsk } from "./AccessAsk";
import { AskBoundary, Unreadable } from "./AskBoundary";
import { DayAsk } from "./DayAsk";
import { AsksYou } from "./Folder";
import { JobAsk, RoleAsk } from "./JobAsk";
import { CreatedHeinzel, NewHeinzelCard } from "./NewHeinzelCard";
import { ChangedOther, OtherAsk } from "./OtherAsk";
import { useAnswerAsk, useHeinzelJobs } from "./queries";
import { TalkAsk } from "./TalkAsk";
import type { Answered, HeinzelAsk, HeinzelJobs, NewHeinzel } from "./types";

/** One place on the screen for one matter: a newer question about access, its own words, the same job, or the same job of
 * another Heinzel takes the older one's place, and says so. New words and a pause of that job are two matters. */
const place = (ask: HeinzelAsk) =>
  ask.access
    ? "access"
    : ask.role
      ? "role"
      : ask.job
        ? `job ${ask.job.job_id}`
        : ask.other
          ? `other ${ask.other.session_id} ${ask.other.job_id ?? ""} ${ask.other.job ? "words" : "state"}`
          : ask.day
            ? "day"
            : ask.talk
              ? "talk"
              : ask.wake
                ? `wake ${ask.wake.entry_id}`
                : ask.skill
                  ? `skill ${ask.skill.name}`
                  : ask.hears
                    ? `hears ${ask.hears.agent}`
                    : ask.profile
                      ? "profile"
                      : ask.ask_id;

/** What is said after a yes, where the card does not say it itself. */
const doneWith = (ask: HeinzelAsk) =>
  ask.job
    ? "jobs.other.done"
    : ask.role
      ? "role.done"
      : ask.day
        ? "jobs.day.done"
        : ask.talk
          ? "jobs.talk.done"
          : ask.wake
            ? "own.ask.done"
            : ask.skill
              ? ask.skill.did === "retire"
                ? "skills.ask.gone"
                : "skills.ask.done"
              : ask.hears
                ? "outside.done"
                : ask.profile
                  ? "mine.ask.done"
                  : "jobs.may.done";

/** hz's own sentence; for anything that is not hz's answer, words that fit every failure. */
export const reasonOf = (error: unknown): string =>
  error instanceof ApiError && !/^HTTP \d+$/.test(error.message)
    ? `${error.message.replace(/[.!]?$/, "")}.`
    : t("jobs.noAnswer");

type Said = {
  yes: boolean;
  heinzel: NewHeinzel | null;
  done: ReturnType<typeof doneWith>;
  created: string | null;
  changed: Answered["changed"];
  /** The face of the other Heinzel the question was about. */
  face: HeinzelLook | undefined;
  several: boolean;
};
type Refused = { place: string; digest: string; reason: string };

type AsksProps = {
  sessionId: string;
  name: string;
  look: HeinzelLook;
  /** Whatever may have brought a new question, such as the newest message of the chat: read again when it changes. */
  refresh?: string;
  /** Only the questions about this: its page shows each beside what it changes. */
  about?: "access" | "jobs";
};

/** It comes along with a pull and springs back: a yes or a no is a press. */
const Waiting = ({ children }: { children: ReactNode }) => <li ref={useFollows()}>{children}</li>;

/** Whatever a question holds, it never takes the chat around it away. */
export const JobAsks = (props: AsksProps) => (
  <AskBoundary name={props.name}>
    <Asks {...props} />
  </AskBoundary>
);

function Asks({ sessionId, name, look, refresh = "", about }: AsksProps) {
  const query = useHeinzelJobs(sessionId);
  const answer = useAnswerAsk(sessionId);
  const elsewhere = useThere(sessionId)?.workspace;
  const box = useRef<HTMLElement>(null);
  const [said, setSaid] = useState<Said | null>(null);
  const [refused, setRefused] = useState<Refused | null>(null);
  const { refetch } = query;
  const asked = useRef(refresh);
  useEffect(() => {
    if (asked.current !== refresh) {
      void refetch();
      // Said after a yes or a no, and only there: under a later answer it would read as said of that one.
      setSaid((now) => (now && !now.changed && !now.created ? null : now));
    }
    asked.current = refresh;
  }, [refresh, refetch]);
  const jobs: HeinzelJobs | undefined = query.data;
  // What this app can't tell is said beside the jobs, not left out.
  const kind = (ask: HeinzelAsk) => (ask.access ? "access" : "jobs");
  const open = (jobs?.asks ?? []).filter((ask) => ask.state === "open" && (!about || kind(ask) === about));
  const steady = useSteadyCards(open.map(place));
  if (query.isError && !jobs) return <p role="alert">{t("jobs.ask.unavailable")}</p>;
  const gone = refused && !open.some((ask) => place(ask) === refused.place);
  if (!jobs || (open.length === 0 && !said && !gone)) return null;
  const press = (ask: HeinzelAsk, yes: boolean, digest: string) => {
    if (answer.isPending) return;
    setRefused(null);
    answer.mutate(
      { ask_id: ask.ask_id, digest, yes },
      {
        onSuccess: ({ created = null, changed = null }) => {
          const face = ask.look ? appearanceLook(ask.look) : undefined;
          const several = ask.other?.several ?? false;
          setSaid({ yes, heinzel: ask.heinzel, done: doneWith(ask), created, changed, face, several });
          box.current?.focus(); // the pressed card goes away: the keyboard stays where it was
        },
        onError: (error) => setRefused({ place: place(ask), digest, reason: reasonOf(error) }),
      },
    );
  };
  return (
    <section
      ref={box}
      tabIndex={-1}
      aria-label={t("jobs.ask.list", { name })}
      className="flex flex-col gap-2 text-sm outline-none"
    >
      {gone && <p role="alert">{t("jobs.ask.closed")}</p>}
      {said?.changed && <ChangedOther changed={said.changed} look={said.face} several={said.several} />}
      {said && !said.changed && !(said.yes && said.heinzel) && (
        <p role="status" className="text-muted-foreground">
          {said.yes && said.done === "mine.ask.done" ? (
            <ProfileDone />
          ) : (
            t(said.yes ? said.done : said.heinzel ? "jobs.new.no" : "jobs.done.no", { name })
          )}
        </p>
      )}
      {said?.heinzel && said.created && <CreatedHeinzel sessionId={said.created} heinzel={said.heinzel} />}
      {open.length > 0 && (
        <ol className="flex flex-col gap-2" {...steady}>
          {open.map((ask) => {
            const last = refused?.place === place(ask) ? refused : null;
            const card = {
              // A refused text is not sent again before hz has said what stands now.
              busy: answer.isPending || (last !== null && query.isFetching),
              problem: last && last.digest === ask.digest ? last.reason : null,
              place: elsewhere,
            };
            return (
              <Waiting key={place(ask)}>
                <AskBoundary of={ask.digest} name={name}>
                  {!(
                    ask.heinzel ||
                    ask.access ||
                    ask.job ||
                    ask.role ||
                    ask.other ||
                    ask.day ||
                    ask.talk ||
                    ask.wake ||
                    ask.hears ||
                    ask.skill ||
                    ask.profile
                  ) && <Unreadable name={name} />}
                  {ask.wake && (
                    <WakeAsk
                      {...card}
                      ask={ask}
                      wake={ask.wake}
                      name={name}
                      look={look}
                      onAnswer={(yes, digest) => press(ask, yes, digest)}
                    />
                  )}
                  {ask.hears && (
                    <HearsAsk
                      {...card}
                      ask={ask}
                      hears={ask.hears}
                      name={name}
                      look={look}
                      onAnswer={(yes, digest) => press(ask, yes, digest)}
                    />
                  )}
                  {ask.heinzel && (
                    <NewHeinzelCard
                      {...card}
                      home={jobs.home}
                      sources={jobs.sources}
                      heinzel={ask.heinzel}
                      unable={ask.problem}
                      afterReading={ask.after_reading}
                      heard={ask.heard}
                      wantedBy={ask.wanted_by}
                      servers={ask.servers}
                      onAnswer={(yes) => press(ask, yes, ask.digest)}
                    />
                  )}
                  {ask.access && (
                    <AccessAsk
                      {...card}
                      ask={ask}
                      access={ask.access}
                      jobs={jobs.jobs.map(({ job }) => job.title)}
                      home={jobs.home}
                      sources={jobs.sources}
                      name={name}
                      look={look}
                      onAnswer={(yes, digest) => press(ask, yes, digest)}
                    />
                  )}
                  {ask.day && (
                    <DayAsk
                      {...card}
                      ask={ask}
                      day={ask.day}
                      limit={jobs.limit}
                      name={name}
                      look={look}
                      onAnswer={(yes, digest) => press(ask, yes, digest)}
                    />
                  )}
                  {ask.talk && (
                    <TalkAsk
                      {...card}
                      ask={ask}
                      talk={ask.talk}
                      name={name}
                      look={look}
                      onAnswer={(yes, digest) => press(ask, yes, digest)}
                    />
                  )}
                  {ask.skill && (
                    <SkillAsk
                      {...card}
                      ask={ask}
                      skill={ask.skill}
                      name={name}
                      look={look}
                      onAnswer={(yes, digest) => press(ask, yes, digest)}
                    />
                  )}
                  {ask.profile && (
                    <ProfileAsk
                      {...card}
                      ask={ask}
                      profile={ask.profile}
                      name={name}
                      look={look}
                      onAnswer={(yes, digest) => press(ask, yes, digest)}
                    />
                  )}
                  {ask.other && (
                    <OtherAsk
                      {...card}
                      ask={ask}
                      other={ask.other}
                      name={name}
                      look={look}
                      onAnswer={(yes, digest) => press(ask, yes, digest)}
                    />
                  )}
                  {ask.role && (
                    <RoleAsk
                      {...card}
                      ask={ask}
                      words={ask.role.words}
                      name={name}
                      look={look}
                      onAnswer={(yes, digest) => press(ask, yes, digest)}
                    />
                  )}
                  {ask.job && (
                    <JobAsk
                      {...card}
                      ask={ask}
                      job={ask.job}
                      name={name}
                      look={look}
                      onAnswer={(yes, digest) => press(ask, yes, digest)}
                    />
                  )}
                  <AsksYou
                    ask={ask}
                    pressed={answer.isPending && answer.variables.yes && answer.variables.ask_id === ask.ask_id}
                  />
                </AskBoundary>
              </Waiting>
            );
          })}
        </ol>
      )}
    </section>
  );
}
