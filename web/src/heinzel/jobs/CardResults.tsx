// What came of a card, under the answer that asked: in every window, on the phone and after a reload. hz works it out from
// its records at every read (`HeinzelJobs.done`), so nothing here remembers a press, and no card says that a hat is blue
// once it is another one again. The face is the one it has now. Undo stands only beside what still counts.
import { useQuery } from "@tanstack/react-query";
import { ArrowRight, Sun, Undo2 } from "lucide-react";
import { type ReactNode, useId, useRef } from "react";
import { useNavigate } from "react-router";
import type { HeinzelLook } from "@/components/heinzel";
import { PaneAction, PaneActions } from "@/components/PaneActions";
import { Button } from "@/components/ui/button";
import { appearanceLook } from "@/heinzel/look";
import { useNow } from "@/heinzel/news";
import { reasonOf } from "@/heinzel/press";
import { t } from "@/i18n";
import { cn } from "@/lib/utils";
import { ProfileDone } from "@/profile/ProfileAsk";
import type { HeinzelChange } from "./changes";
import { FRAME, Portrait } from "./NewHeinzelCard";
import { CARD, CardHead } from "./QuestionCard";
import { readJobs, useBringBack, useHeinzelJobs } from "./queries";
import type { CardDone, HeinzelJobs } from "./types";
import { UndoChange } from "./UndoChange";
import { createdWords } from "./when";
import { seen } from "./words";

const doneIn = ({ done }: HeinzelJobs): CardDone[] => done ?? []; // an hz from before it says nothing of it

/** What came of the latest cards and Undo buttons of a chat, as the page has read it for the open ones. */
export const useCardsDone = (chat: string): readonly CardDone[] =>
  useQuery({ ...readJobs(chat), enabled: false, select: doneIn }).data ?? [];

const only = (changes: readonly HeinzelChange[], ...kinds: string[]) =>
  changes.length > 0 && changes.every(({ parts }) => parts.every(({ what }) => kinds.includes(what)));

/** Its name and face as they are now; no face where hz knows none and nobody has told of one. */
function useFace({ session_id: id, name, look }: CardDone): { name: string; look: HeinzelLook | null } {
  const then = { name, look: look ?? undefined };
  const now = useNow(id, then);
  return { name: seen(now.name ?? name), look: now === then && !look ? null : appearanceLook(now.look) };
}

/** Retired or deleted since: what the press did counts no more. */
const isAway = (stands: CardDone["stands"]) => stands === "gone" || stands === "deleted";

/** In one line what it did and whether that still counts. */
export function saidOf({ kind, did, stands, yes, says, changes }: CardDone): string {
  const what = seen(says);
  if (!yes || (did === "nothing" && !isAway(stands))) return t("jobs.done.no");
  if (stands === "gone") return t("card.gone");
  if (stands === "deleted") return t("card.deleted");
  if (kind === "undo") return stands === "so" ? what || t("changes.undone") : t("card.undoneThen");
  if (!what)
    return stands === "changed" ? t("card.changed") : `${t(stands === "so" ? "jobs.save.saved" : "changes.undone")}.`;
  if (stands === "so") return t("card.saved", { says: what });
  if (stands === "undone")
    return t(only(changes, "look", "name") ? "card.undone.again" : "card.undone", { says: what });
  return t(only(changes, "look") ? "card.was" : "card.wasSaved", { says: what });
}

/** What it is about has a face of its own: another Heinzel, a new one, or this one's name and look. */
const hasFace = ({ about, yes, did }: CardDone) =>
  yes && did !== "nothing" && (about === "other" || about === "heinzel");

export function CardResult({ chat, of }: { chat: string; of: CardDone }) {
  const place = useRef<HTMLDivElement>(null);
  // The button goes away with what it took back: the keyboard stays where it was.
  const stay = () => requestAnimationFrame(() => place.current?.focus());
  const Drawn = hasFace(of) ? (of.did === "made" ? Made : Changed) : InWords;
  return (
    <div ref={place} tabIndex={-1} data-outcome="" data-came-of={of.ask_id} className="min-w-0 rounded-lg">
      <Drawn chat={chat} of={of} onUndone={stay} />
    </div>
  );
}

type Props = { chat: string; of: CardDone; onUndone: () => void };

/** Each change that can be taken back; one of several by its own words, for the line above names them all. */
function Undos({ of: { session_id: id, stands, changes }, onUndone }: Props) {
  if (stands !== "so" || changes.length === 0) return null;
  if (changes.length === 1)
    return changes.map((change) => (
      <UndoChange key={change.change_id} sessionId={id} change={change} onUndone={onUndone} />
    ));
  return (
    <ul className="flex w-full min-w-0 flex-col gap-2">
      {changes.map((change) => (
        <li key={change.change_id} className="flex min-w-0 flex-col gap-1">
          <p className="[overflow-wrap:anywhere]">{seen(change.line)}</p>
          <UndoChange sessionId={id} change={change} onUndone={onUndone} />
        </li>
      ))}
    </ul>
  );
}

const Says = ({ of }: { of: CardDone }) => (
  <p role="status" className="[overflow-wrap:anywhere]">
    {of.about === "profile" && of.yes && of.stands === "so" ? <ProfileDone /> : saidOf(of)}
  </p>
);

/** About this Heinzel itself, or a no: the answer above names it, and one line says the rest. */
const InWords = (props: Props) => (
  <div className="flex min-w-0 flex-col items-start gap-1 text-sm text-muted-foreground">
    <Says of={props.of} />
    <Undos {...props} />
  </div>
);

function Changed({ chat, of, onUndone }: Props) {
  const { session_id: id, did, stands } = of;
  const title = useId();
  const navigate = useNavigate();
  const back = useBringBack(id, chat);
  const { name, look } = useFace(of);
  const away = did === "retired" && stands === "so" && !back.isSuccess;
  let head = name;
  let says: ReactNode = <Says of={of} />;
  if (did === "retired" && stands !== "deleted") {
    head = t(away ? "other.retired" : "other.back", { name });
    says = away ? null : <p role="status">{t("other.back.jobs")}</p>;
  }
  return (
    <section aria-labelledby={title} className={cn(CARD, "border-border")}>
      <CardHead id={title} look={look}>
        {head}
      </CardHead>
      {says}
      <div className="flex flex-wrap items-center gap-2">
        {away && (
          <Button
            type="button"
            data-pane-action
            disabled={back.isPending}
            onClick={() => back.mutate(undefined, { onSuccess: onUndone })}
          >
            <Undo2 aria-hidden />
            {t("changes.undo")}
          </Button>
        )}
        <Undos chat={chat} of={of} onUndone={onUndone} />
        {stands !== "deleted" && (
          <Button type="button" data-pane-action onClick={() => void navigate(`/heinzel/${id}`)}>
            <ArrowRight aria-hidden />
            {t("jobs.new.page", { name })}
          </Button>
        )}
      </div>
      {back.isError && <p role="alert">{t("changes.failed", { reason: reasonOf(back.error) })}</p>}
    </section>
  );
}

/** A new Heinzel, read from itself, so the sentence follows its first run. */
function Made({ of }: Props) {
  const { session_id: id, stands } = of;
  const there = !isAway(stands);
  const jobs = useHeinzelJobs(id, there).data;
  const { name, look } = useFace(of);
  return (
    <div className={`${FRAME} border-border`}>
      <Portrait look={look}>
        <p className="text-lg font-semibold [overflow-wrap:anywhere]">{name}</p>
        <p role="status" className="[overflow-wrap:anywhere]">
          {there ? (jobs ? createdWords(name, jobs) : t("jobs.new.justCreated")) : saidOf(of)}
        </p>
      </Portrait>
      {there && <p>{t("jobs.new.there", { name })}</p>}
      <PaneActions className="mt-0 px-0" words="fit">
        {there && jobs?.jobs.some(({ job }) => job.today) && (
          <PaneAction icon={Sun} to="/">
            {t("jobs.new.seeToday")}
          </PaneAction>
        )}
        {stands !== "deleted" && (
          <PaneAction icon={ArrowRight} to={`/heinzel/${id}`}>
            {t("jobs.new.page", { name })}
          </PaneAction>
        )}
      </PaneActions>
    </div>
  );
}

/** Under one answer in the chat: what came of the cards it asked with, the first one first. */
export function CardResults({ sessionId, turnId }: { sessionId: string; turnId: string }) {
  const done = useCardsDone(sessionId).filter(({ kind, turn_id }) => kind === "card" && turn_id === turnId);
  if (done.length === 0) return null;
  return (
    <div className="flex min-w-0 flex-col gap-2">
      {done.map((one) => (
        <CardResult key={one.ask_id} chat={sessionId} of={one} />
      ))}
    </div>
  );
}
