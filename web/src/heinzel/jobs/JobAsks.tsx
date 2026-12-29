// The open questions of one Heinzel, wherever they stand: the chat, its page, Today. A press sends the digest of the
// text on the screen and nothing else. What came of it hz keeps (`CardResults`): in the chat it stands under the answer
// that asked, and here only where there is no such answer.
import { useQuery } from "@tanstack/react-query";
import { type ReactNode, useEffect, useRef, useState } from "react";
import type { SchemaSessionList, SchemaSessionSnapshot } from "@/api/client";
import { sessionsOptions } from "@/api/queries";
import { useThere } from "@/api/there";
import { useSteadyCards } from "@/chat/firstClick";
import { sessionOptions } from "@/chat/sessionQuery";
import type { HeinzelLook } from "@/components/heinzel";
import { standsOpen, useNow } from "@/heinzel/news";
import { othersIn } from "@/heinzel/newsParts";
import { HearsAsk } from "@/heinzel/outside/HearsAsk";
import { WakeAsk } from "@/heinzel/own/WakeAsk";
import { reasonOf } from "@/heinzel/press";
import { SkillAsk } from "@/heinzel/skills/SkillAsk";
import { t } from "@/i18n";
import { useFollows } from "@/lib/useFollows";
import { ProfileAsk } from "@/profile/ProfileAsk";
import { AccessAsk } from "./AccessAsk";
import { AskBoundary, Unreadable } from "./AskBoundary";
import { CardResult, useCardsDone } from "./CardResults";
import { DayAsk } from "./DayAsk";
import { AsksYou } from "./Folder";
import { JobAsk, RoleAsk } from "./JobAsk";
import { keepPress, lostPress } from "./lostPress";
import { NewHeinzelCard } from "./NewHeinzelCard";
import { OtherAsk } from "./OtherAsk";
import { useAnswerAsk, useHeinzelJobs } from "./queries";
import { TalkAsk } from "./TalkAsk";
import type { HeinzelAsk, HeinzelJobs } from "./types";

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

type Refused = { ask_id: string; place: string; digest: string; reason: string };

type AsksProps = {
  sessionId: string;
  name: string;
  look: HeinzelLook;
  /** The newest message of the chat, and nothing outside a chat: it may have brought a new question. */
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

/** What came of the cards that were pressed here. In the chat it stands under the answer that asked, once that is there. */
function usePressedHere(sessionId: string, inChat: boolean, pressed: readonly string[]) {
  const { data: answered } = useQuery({
    ...sessionOptions(sessionId), // the last to ask says how it is kept: also that an older read is not taken
    enabled: false,
    select: ({ messages }: SchemaSessionSnapshot) =>
      (messages ?? []).flatMap(({ role, turn_id }) => (role === "assistant" && turn_id ? [turn_id] : [])),
  });
  return useCardsDone(sessionId).filter(
    ({ kind, ask_id, turn_id }) =>
      kind === "card" && pressed.includes(ask_id) && !(inChat && turn_id && answered?.includes(turn_id)),
  );
}

/** A question or a result about another Heinzel is about how that one is now: read again once that one has changed. */
function useFollowsOthers(sessionId: string, jobs: HeinzelJobs | undefined, reread: () => unknown) {
  const others = othersIn(jobs);
  const { data: now } = useQuery({
    ...sessionsOptions,
    enabled: false,
    select: ({ sessions }: SchemaSessionList) =>
      JSON.stringify(
        (sessions ?? [])
          .filter(({ session_id }) => session_id !== sessionId && others.includes(session_id))
          .map(({ session_id, last_seq }) => [session_id, last_seq])
          .toSorted(),
      ),
  });
  const before = useRef(now);
  useEffect(() => {
    if (before.current !== undefined && now !== before.current) void reread();
    before.current = now;
  }, [now, reread]);
}

function Asks({ sessionId, name, look, refresh, about }: AsksProps) {
  const query = useHeinzelJobs(sessionId);
  const answer = useAnswerAsk(sessionId);
  const elsewhere = useThere(sessionId)?.workspace;
  const box = useRef<HTMLElement>(null);
  const [pressed, setPressed] = useState<readonly string[]>([]);
  const [refused, setRefused] = useState<Refused | null>(null);
  const [lost, setLost] = useState(() => lostPress(sessionId));
  const { refetch } = query;
  const asked = useRef(refresh);
  useEffect(() => {
    if (asked.current !== refresh) {
      void refetch();
      // Under a later answer it would read as said of that one.
      setPressed([]);
      setRefused(null);
    }
    asked.current = refresh;
  }, [refresh, refetch]);
  useFollowsOthers(sessionId, query.data, refetch);
  useNow(sessionId, {}); // hears the news that a card is answered in another window
  const results = useCardsDone(sessionId);
  const done = usePressedHere(sessionId, refresh !== undefined, pressed);
  const jobs: HeinzelJobs | undefined = query.data;
  // What this app can't tell is said beside the jobs, not left out.
  const kind = (ask: HeinzelAsk) => (ask.access ? "access" : "jobs");
  const open = (jobs?.asks ?? []).filter(
    (ask) => ask.state === "open" && (!about || kind(ask) === about) && standsOpen(sessionId, ask.ask_id),
  );
  const steady = useSteadyCards(open.map(place));
  /** The pressed card, whose button had the keyboard. */
  const leaves = useRef<string | null>(null);
  useEffect(() => {
    const id = leaves.current;
    if (!id || answer.isPending || open.some((ask) => ask.ask_id === id)) return;
    leaves.current = null;
    // It is gone, and what came of it stands: the keyboard stays where it was, or goes there.
    requestAnimationFrame(() => {
      if (document.activeElement && document.activeElement !== document.body) return; // the person went on already
      (box.current ?? document.querySelector<HTMLElement>(`[data-came-of="${id}"]`))?.focus();
    });
  });
  // While it is read again these words stay: gone for a moment, they would move the cards under a finger.
  if (query.errorUpdateCount > 0 && !jobs) return <p role="alert">{t("jobs.ask.unavailable")}</p>;
  // Only the answer of the press was lost: what came of the card stands, so nothing was refused.
  const counted = results.some(({ ask_id }) => ask_id === refused?.ask_id);
  const gone = refused && !counted && !open.some((ask) => place(ask) === refused.place);
  if (!jobs || (open.length === 0 && done.length === 0 && !gone)) return null;
  const press = (ask: HeinzelAsk, yes: boolean, digest: string) => {
    if (answer.isPending) return;
    setRefused(null);
    setLost(null);
    keepPress(sessionId, ask.ask_id);
    leaves.current = ask.ask_id;
    setPressed((before) => [...before, ask.ask_id]);
    answer.mutate(
      { ask_id: ask.ask_id, digest, yes },
      {
        onError: (error) => {
          leaves.current = null;
          setRefused({ ask_id: ask.ask_id, place: place(ask), digest, reason: reasonOf(error) });
        },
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
      {done.map((one) => (
        <CardResult key={one.ask_id} chat={sessionId} of={one} />
      ))}
      {open.length > 0 && (
        <ol className="flex flex-col gap-2" {...steady}>
          {open.map((ask) => {
            const last = refused?.place === place(ask) ? refused : null;
            const unheard = lost === ask.ask_id && !answer.isPending ? t("card.lost") : null;
            const card = {
              // A refused text is not sent again before hz has said what stands now.
              busy: answer.isPending || (last !== null && query.isFetching),
              problem: last && last.digest === ask.digest ? last.reason : unheard,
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
                      guessed={ask.guessed}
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
