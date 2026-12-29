// On Today: all that waits for the person, in one list: every question of a Heinzel, and every change or text it has
// prepared, each as the same card as in its chat. Only the Heinzels that wait are read; one that was answered here
// keeps its line, with "Try it now", for this visit.
import { useQueries } from "@tanstack/react-query";
import { Fragment, useId, useState } from "react";
import { useHeinzelSessions } from "@/api/queries";
import { cardKey, useSteadyCards } from "@/chat/firstClick";
import { HeinzelActions, readActions, waits } from "@/chat/HeinzelActions";
import { appearanceLook } from "@/heinzel/look";
import { standsOpen, useNow } from "@/heinzel/news";
import { t } from "@/i18n";
import { JobAsks } from "./JobAsks";
import { readJobs } from "./queries";

/** What says that its cards have to be read again: another number of things waits. */
const sinceWhen = ({ waiting_count: count }: { waiting_count: number }) => `today ${count}`;

/** The Heinzels whose questions stand on Today now. */
export function useWaitingAsks() {
  const sessions = (useHeinzelSessions().data?.sessions ?? []).filter(({ state }) => state !== "retired");
  const [kept, setKept] = useState<readonly string[]>([]);
  const read = sessions.filter(({ session_id: id, waiting_count: count }) => count > 0 || kept.includes(id));
  const jobs = useQueries({ queries: read.map(({ session_id: id }) => readJobs(id)) });
  const actions = useQueries({ queries: read.map((each) => readActions(each.session_id, sinceWhen(each))) });
  const cards = actions.map(({ data }) => data?.flatMap((chat) => chat.actions ?? []).filter(waits).length ?? 0);
  useNow(null, {}); // hears the news that a card is answered in another window
  const open = jobs.map(({ data }) => (data?.asks ?? []).filter((ask) => standsOpen(ask.session_id, ask.ask_id)));
  const asks = open.map(({ length }) => length);
  // One that is answered moves up what stands below it, also what another Heinzel asks.
  const steady = useSteadyCards([
    ...open.flat().map((ask) => ask.ask_id),
    ...actions.flatMap(({ data }) =>
      (data ?? []).flatMap((chat) => (chat.actions ?? []).filter(waits).map((action) => cardKey(chat.id, action))),
    ),
  ]);
  const shown = read.filter(({ session_id: id }, index) => kept.includes(id) || asks[index] || cards[index]);
  const fresh = shown.filter(({ session_id: id }) => !kept.includes(id)).map(({ session_id: id }) => id);
  if (fresh.length > 0) setKept([...kept, ...fresh]);
  return { shown, steady, open: [...asks, ...cards].reduce((sum, count) => sum + count, 0) };
}

export function WaitingAsks({ shown, steady, open }: ReturnType<typeof useWaitingAsks>) {
  const title = useId();
  if (shown.length === 0) return null;
  // Once all is answered, what came of it stays; nothing waits any more, so nothing says that something does.
  const waiting = open > 0;
  return (
    <section aria-labelledby={waiting ? title : undefined} className="mb-3 flex max-w-2xl flex-col gap-2" {...steady}>
      {waiting && (
        <h2 id={title} className="text-sm font-semibold">
          {t("jobs.today")}
        </h2>
      )}
      {shown.map(({ session_id: id, name, appearance, waiting_count }) => (
        <Fragment key={id}>
          <JobAsks sessionId={id} name={name} look={appearanceLook(appearance)} />
          <HeinzelActions sessionId={id} name={name} refresh={sinceWhen({ waiting_count })} until="today" />
        </Fragment>
      ))}
    </section>
  );
}
