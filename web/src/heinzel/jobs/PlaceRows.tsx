// The other places a Heinzel could use here, on its page (ADR 0197): hz, plugins and what is set up in Claude. They are
// many and seldom needed, so they stand behind one press; each has one press of its own, which shows the card.
import { useQuery } from "@tanstack/react-query";
import { Plug } from "lucide-react";
import { useId, useState } from "react";
import { useNavigate } from "react-router";
import { api, unwrap } from "@/api/client";
import { keys } from "@/api/keys";
import { Button } from "@/components/ui/button";
import { reasonOf } from "@/heinzel/press";
import { t } from "@/i18n";
import { CONNECTORS } from "@/layout/settingsSections";
import { type MayTools, placeAsk } from "./places";
import type { Access } from "./types";
import { seen } from "./words";

const usePlaces = (enabled: boolean) =>
  useQuery({
    queryKey: keys.heinzel.jobPlaces,
    queryFn: async () => unwrap(api.GET("/heinzel/job-places")),
    enabled,
    retry: false,
  });

export function PlaceRows({ access, busy, ask }: { access: Access; busy: boolean; ask: (next: Access) => void }) {
  const list = useId();
  const [open, setOpen] = useState(false);
  const navigate = useNavigate();
  const places = usePlaces(open);
  const used = (place: string) =>
    access.may.find((may): may is MayTools => may.kind === "tools" && may.place === place);
  const rows = (places.data ?? []).filter(({ place }) => !used(place)?.changes);
  return (
    <div className="flex flex-col items-start gap-2">
      <Button
        type="button"
        variant="outline"
        data-pane-action
        aria-expanded={open}
        aria-controls={list}
        onClick={() => setOpen(!open)}
      >
        {t("jobs.places.more")}
      </Button>
      <div id={list} className="flex w-full flex-col gap-2">
        {open && places.isPending && <p role="status">{t("jobs.places.loading")}</p>}
        {open && places.isError && <p role="alert">{reasonOf(places.error)}</p>}
        {open && places.isSuccess && rows.length === 0 && (
          <p className="text-muted-foreground">{t("jobs.places.none")}</p>
        )}
        {open && rows.length > 0 && (
          <ul
            aria-label={t("jobs.places.more")}
            className="flex flex-col divide-y divide-border rounded-lg border border-border px-3"
          >
            {rows.map(({ place, name }) => {
              const more = used(place) !== undefined;
              const next = {
                may: [
                  ...access.may.filter((may) => may.kind !== "tools" || may.place !== place),
                  placeAsk(place, more),
                ],
              };
              return (
                <li key={place} data-row-actions="" className="flex min-h-11 items-center gap-3 py-2">
                  <span className="min-w-0 flex-1 [overflow-wrap:anywhere]">{seen(name)}</span>
                  <Button
                    type="button"
                    data-pane-action
                    aria-label={t(more ? "jobs.places.changeLabel" : "jobs.places.lookLabel", { place: seen(name) })}
                    disabled={busy}
                    onClick={() => ask(next)}
                  >
                    {t(more ? "jobs.places.change" : "jobs.places.look")}
                  </Button>
                </li>
              );
            })}
          </ul>
        )}
        {open && places.isSuccess && (
          <>
            <p className="text-muted-foreground">{t("jobs.places.claude")}</p>
            <Button
              type="button"
              variant="outline"
              data-pane-action
              className="self-start"
              onClick={() => void navigate(`?settings=${CONNECTORS}`)}
            >
              <Plug aria-hidden />
              {t("onboarding.connectors.open")}
            </Button>
          </>
        )}
      </div>
    </div>
  );
}
