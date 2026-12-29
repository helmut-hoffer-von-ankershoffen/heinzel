// Below an answer in the chat: what it did with other Heinzels at its person's word (ADR 0220). One row each, with the
// face it has now, and its Undo: a new one goes, a retired one comes back, a change is taken back.
import { ArrowRight, Undo2 } from "lucide-react";
import { useNavigate } from "react-router";
import { HeinzelAvatar } from "@/components/HeinzelAvatar";
import { Button } from "@/components/ui/button";
import { appearanceLook } from "@/heinzel/look";
import { type Now, useNow } from "@/heinzel/news";
import { reasonOf } from "@/heinzel/press";
import { t } from "@/i18n";
import { type HeinzelChanges, useHeinzelChanges } from "./changes";
import { useBringBack, useRetire } from "./queries";
import { UndoChange } from "./UndoChange";
import { seen } from "./words";

type Elsewhere = HeinzelChanges["elsewhere"][number];

/** Each change of the other one, read from its own list: so a change that was taken back on its page says so here. */
function ItsChanges({ one }: { one: AsItIs }) {
  const changes = useHeinzelChanges(one.session_id).data?.changes.filter((each) =>
    one.changes.includes(each.change_id),
  );
  if (!changes) return null;
  // Several stand below each other, each in its own words; one alone has said above what it is.
  return (
    <div className={changes.length > 1 ? "flex w-full min-w-0 flex-col gap-2" : "contents"}>
      {changes.map((change) => (
        <div key={change.change_id} className="flex min-w-0 flex-col gap-1">
          {changes.length > 1 && (
            <p className="text-xs text-muted-foreground [overflow-wrap:anywhere]">{seen(change.line)}</p>
          )}
          <UndoChange sessionId={one.session_id} change={change} />
        </div>
      ))}
    </div>
  );
}

/** Undo of a new one, which retires it, and Undo of retiring, which brings it back. */
function ComeOrGo({ one, chat, name }: { one: AsItIs; chat: string; name: string }) {
  const back = useBringBack(one.session_id, chat);
  const retire = useRetire(one.session_id, chat);
  const press = one.retired ? back : retire;
  // It was retired and is back: its page has the rest.
  if (one.did === "retired" && !one.retired)
    return (
      <p role="status" className="text-xs text-muted-foreground">
        {t("other.back.jobs")}
      </p>
    );
  return (
    <>
      <Button
        type="button"
        data-pane-action
        disabled={press.isPending}
        aria-label={t(one.retired ? "elsewhere.bringBack" : "elsewhere.undoNew", { name })}
        onClick={() => press.mutate()}
      >
        <Undo2 aria-hidden />
        {t(one.retired && one.did === "made" ? "elsewhere.back" : "changes.undo")}
      </Button>
      {press.isError && (
        <p role="alert" className="text-sm">
          {t("changes.failed", { reason: reasonOf(press.error) })}
        </p>
      )}
    </>
  );
}

type AsItIs = Omit<Elsewhere, "look"> & Pick<Now, "look">;

/** As it is now, whoever changed it: the answer of this chat has it only as it was when that was read. */
function useAsItIs(one: Elsewhere): AsItIs {
  const { name = one.name, look = one.look, state } = useNow(one.session_id, { name: one.name, look: one.look });
  return { ...one, name, look, retired: state ? state === "retired" : one.retired };
}

export const DoneElsewhere = ({ chat, all }: { chat: string; all: readonly Elsewhere[] }) => (
  <ul className="flex flex-col gap-2">
    {all.map((one) => (
      <Row key={one.session_id} chat={chat} of={one} />
    ))}
  </ul>
);

function Row({ chat, of }: { chat: string; of: Elsewhere }) {
  const navigate = useNavigate();
  const one = useAsItIs(of);
  const name = seen(one.name);
  const state = one.retired ? "other.retired" : one.did === "retired" ? "other.back" : null;
  return (
    <li className="flex min-w-0 items-start gap-3">
      <HeinzelAvatar view="bust" {...appearanceLook(one.look)} className="size-10 shrink-0 overflow-hidden" />
      <div className="flex min-w-0 flex-1 flex-col gap-1">
        <p className="text-sm font-medium [overflow-wrap:anywhere]">{state ? t(state, { name }) : name}</p>
        <div data-row-actions="" className="flex flex-wrap items-center gap-2">
          {one.did === "changed" && !one.retired ? <ItsChanges one={one} /> : null}
          {one.did !== "changed" ? <ComeOrGo one={one} chat={chat} name={name} /> : null}
          {!one.retired && (
            <Button type="button" data-pane-action onClick={() => void navigate(`/heinzel/${one.session_id}`)}>
              <ArrowRight aria-hidden />
              {t("jobs.new.page", { name })}
            </Button>
          )}
        </div>
      </div>
    </li>
  );
}
