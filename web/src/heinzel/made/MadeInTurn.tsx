// Below an answer in the chat: the page its Heinzel made in that turn (ADR 0238). Each change is a new version of the same
// one, so it stands below the answer that changed it last. The newest answer that only set how it goes on has one line of
// hz: it says how it is now, so it would be wrong below an older one.
import { useQueryClient } from "@tanstack/react-query";
import { PanelsTopLeft } from "lucide-react";
import { useEffect } from "react";
import { keys } from "@/api/keys";
import { useThere } from "@/api/there";
import { PaneAction, PaneActions } from "@/components/PaneActions";
import { t } from "@/i18n";
import { MadeBy } from "./MadeCards";
import { MadeGoesOn } from "./MadeGoesOn";
import { MadePage } from "./MadePage";
import { NativeLook } from "./NativeLook";
import { type Made, useChangeMade, useMade } from "./queries";

function InChat({ made }: { made: Made }) {
  const change = useChangeMade(made);
  const { artifact } = made;
  const { shows } = artifact;
  const drawn = shows.kind === "page" && (shows.html || shows.script);
  const elsewhere = useThere(made.session_id)?.workspace;
  const onDevices = artifact.places.includes("device");
  return (
    <section
      data-made={artifact.artifact_id}
      aria-label={artifact.title}
      className="flex w-full min-w-0 flex-col gap-2 rounded-lg border border-l-4 border-border bg-card p-3 text-sm shadow-sm"
    >
      <div className="flex min-w-0 flex-wrap items-baseline justify-between gap-x-3">
        <h3 className="min-w-0 font-medium wrap-anywhere">{artifact.title}</h3>
        <MadeBy made={made} />
      </div>
      {drawn && <MadePage key={made.saved_at} made={made} whole />}
      {artifact.native && !elsewhere && <NativeLook made={made} />}
      {artifact.native && elsewhere && (
        <p className="text-xs text-muted-foreground">
          {t("there.press", { what: t(onDevices ? "made.offDevices" : "made.toDevices"), place: elsewhere })}
        </p>
      )}
      {!elsewhere && <MadeGoesOn made={made} />}
      {!elsewhere && drawn && !artifact.places.includes("today") && (
        <PaneActions>
          <PaneAction
            icon={PanelsTopLeft}
            disabled={change.isPending}
            onClick={() => change.mutate({ place: artifact.places.includes("top") ? "both" : "today" })}
          >
            {t("made.toToday")}
          </PaneAction>
        </PaneActions>
      )}
    </section>
  );
}

export function MadeInTurn({ sessionId, turnId, newest }: { sessionId: string; turnId: string; newest: boolean }) {
  const client = useQueryClient();
  const elsewhere = useThere(sessionId) !== undefined;
  const all = useMade(elsewhere ? sessionId : undefined).data;
  // The answer is there before the list knows what was made in it.
  useEffect(() => {
    if (newest && turnId) void client.invalidateQueries({ queryKey: keys.heinzel.artifacts, exact: !elsewhere });
  }, [client, elsewhere, newest, turnId]);
  const mine = (all ?? []).filter(
    ({ session_id, turns, artifact }) =>
      session_id === sessionId && (artifact.shows.kind === "page" || artifact.native) && turns?.includes(turnId),
  );
  return mine.map((made) =>
    made.shown_in === turnId && made.artifact.places.includes("chat") ? (
      <InChat key={made.artifact.artifact_id} made={made} />
    ) : (
      made.goes_on &&
      made.turns?.at(-1) === turnId && (
        <p key={made.artifact.artifact_id} className="text-xs text-muted-foreground wrap-anywhere">
          {t("made.goesFurther", { title: made.artifact.title, what: made.goes_on })}
        </p>
      )
    ),
  );
}
