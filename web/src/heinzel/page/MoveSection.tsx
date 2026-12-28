// Where a Heinzel lives (ADR 0225): move it to another of your workspaces, see how far it is, stop it, and give it
// again with one press what it was allowed where it lived before. Without another workspace there is nothing to see.
import { Check, House, Undo2, X } from "lucide-react";
import { PaneAction, PaneActions } from "@/components/PaneActions";
import { format, t } from "@/i18n";
import { type HeinzelMove, useMove, useMovePress } from "@/workspaces/moves";
import { useNeighbours } from "@/workspaces/workspaces";
import { NeighbourRow } from "../NeighbourRow";

const CARD = "space-y-2 rounded-md border border-border p-3";

export function MoveSection({ heinzel, name }: Readonly<{ heinzel: string; name: string }>) {
  const { data } = useMove(heinzel);
  if (!data || (data.way === "here" && !data.homes.length && !data.moved_in && !data.says)) return null;
  return (
    <section aria-label={t("move.title")} className="space-y-3 text-sm">
      <h2 className="text-base font-semibold">{t("move.title")}</h2>
      {data.says && <p role="status">{data.says}</p>}
      {data.way === "elsewhere" && <There heinzel={heinzel} connection={data.connection} />}
      <Presses heinzel={heinzel} move={data} name={name} />
    </section>
  );
}

/** Its row as in the list: a press opens its chat where it lives now. */
function There({ heinzel, connection }: Readonly<{ heinzel: string; connection: string }>) {
  const one = (useNeighbours().data ?? []).find((each) => each.id === heinzel && each.connection === connection);
  return (
    one && (
      <ul>
        <NeighbourRow one={one} face="size-9" />
      </ul>
    )
  );
}

function Presses({ heinzel, move, name }: Readonly<{ heinzel: string; move: HeinzelMove; name: string }>) {
  const press = useMovePress(heinzel);
  const busy = press.isPending;
  const came = move.moved_in;
  const now = came?.again.filter((each) => !each.needs) ?? [];
  return (
    <>
      {came && (
        <p className="text-muted-foreground">
          {t("move.cameFrom", { there: came.came_from, when: format.dateTime(came.at) })}
        </p>
      )}
      {came && came.again.length > 0 && (
        <article aria-label={t("move.again", { name })} className={CARD}>
          <p className="font-medium">{t("move.again", { name })}</p>
          <p className="text-muted-foreground">{t("move.againBody", { there: came.came_from })}</p>
          <ul className="list-disc space-y-1 pl-5">
            {came.again.map((each) => (
              <li key={each.says}>
                {each.says}
                {each.needs && <span className="block text-muted-foreground">{each.needs}</span>}
              </li>
            ))}
          </ul>
          <PaneActions words="fit">
            {now.length > 0 && (
              <PaneAction
                icon={Check}
                disabled={busy}
                onClick={() => press.mutate({ what: "allow", shown: came.shown, yes: true })}
              >
                {t(now.length === came.again.length ? "move.allowAll" : "move.allowThose")}
              </PaneAction>
            )}
            <PaneAction
              icon={X}
              disabled={busy}
              onClick={() => press.mutate({ what: "allow", shown: came.shown, yes: false })}
            >
              {t("move.leaveOut")}
            </PaneAction>
          </PaneActions>
        </article>
      )}
      {move.can_stay && (
        <PaneActions words="fit">
          <PaneAction icon={Undo2} disabled={busy} onClick={() => press.mutate({ what: "stop" })}>
            {t("move.stop")}
          </PaneAction>
        </PaneActions>
      )}
      {move.can_take_back && (
        <PaneActions words="fit">
          <PaneAction icon={Undo2} disabled={busy} onClick={() => press.mutate({ what: "back" })}>
            {t("move.takeBack")}
          </PaneAction>
        </PaneActions>
      )}
      {move.homes.map((each) =>
        each.problem ? (
          <p key={each.connection} className="text-muted-foreground">
            {each.problem}
          </p>
        ) : (
          <PaneActions key={each.connection} words="fit">
            <PaneAction
              icon={House}
              disabled={busy}
              onClick={() => press.mutate({ what: "start", connection: each.connection })}
            >
              {t("move.start", { there: each.name })}
            </PaneAction>
          </PaneActions>
        ),
      )}
      {press.error && (
        <p role="alert" className="text-destructive">
          {press.error.message}
        </p>
      )}
    </>
  );
}
