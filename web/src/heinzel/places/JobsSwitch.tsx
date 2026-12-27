// Whether one Heinzel may use a connector in its jobs, when nobody watches. In a chat it can use every connector that
// works. Switching on asks first, on the Heinzel's own card, and nothing holds before the yes there; switching off holds
// at once.
import { useQueryClient } from "@tanstack/react-query";
import { useId } from "react";
import { keys } from "@/api/keys";
import { Switch } from "@/components/ui/switch";
import { readJobs, useAskAccess, useTakeBack } from "@/heinzel/jobs/queries";
import type { May } from "@/heinzel/jobs/types";
import { t } from "@/i18n";
import type { ToolPlace } from "./places";

export function JobsSwitch({
  place,
  sessionId,
  heinzel,
  brief = false,
}: Readonly<{
  /** The connector as the list of this Heinzel names it: only there `by_itself` is about it. */
  place: Pick<ToolPlace, "place" | "name" | "by_itself" | "yes_as">;
  sessionId: string;
  heinzel: string;
  /** Only the Heinzel's name: the lines around say what for. */
  brief?: boolean;
}>) {
  const client = useQueryClient();
  const ask = useAskAccess(sessionId);
  const takeBack = useTakeBack(sessionId);
  const label = useId();
  const { by_itself: may, yes_as: as } = place;
  if (as === null) return null;
  const on = may === "looks" || may === "changes";
  const flip = async () => {
    // What it may use is one list with one yes: this connector is put to what holds now, or taken from it.
    const { access } = await client.fetchQuery(readJobs(sessionId));
    const others = access.may.filter((one) => !isTools(one, as));
    if (on) await takeBack.mutateAsync({ ...access, may: others });
    else await ask.mutateAsync({ ...access, may: [...others, tools(as)] });
    await client.invalidateQueries({ queryKey: keys.heinzel.toolPlaces.all });
  };
  const failed = ask.isError || takeBack.isError;
  return (
    <div className="flex min-h-11 items-center gap-3 text-sm">
      <span className="min-w-0 flex-1">
        <span id={label} className="block [overflow-wrap:anywhere]">
          {brief ? heinzel : t("places.jobs", { name: heinzel })}
        </span>
        {(may === "asked" || failed) && (
          <span role={failed ? "alert" : "status"} className="block text-xs text-muted-foreground">
            {t(failed ? "places.failed" : "places.jobsAsked", { name: heinzel })}
          </span>
        )}
        {may === "changes" && <span className="block text-xs text-muted-foreground">{t("places.jobsChanges")}</span>}
      </span>
      <Switch
        labelledBy={label}
        on={on}
        disabled={may === "asked" || ask.isPending || takeBack.isPending}
        onToggle={() => void flip().catch(() => undefined)}
      />
    </div>
  );
}

// The generated types learn this kind of yes with the connectors' own routes.
const isTools = (one: May, place: string) => {
  const each = one as unknown as { kind: string; place?: string };
  return each.kind === "tools" && each.place === place;
};
const tools = (place: string) => ({ kind: "tools", place, changes: false }) as unknown as May;
