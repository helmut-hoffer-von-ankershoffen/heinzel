// "Places you named" in Settings > Places (ADR 0264): home, work and any other, each with the distance around it, since
// when hz knows it and which device keeps its exact middle; another name or distance, Forget, and Undo. Below stands
// which device tells now when the person comes and goes, and in words what is missing. The app alone can ask the system
// whether it may tell with the app closed, and only after a press; a browser has no button for it.
import { ExternalLink, MoonStar, Pencil, RotateCcw, Save, X } from "lucide-react";
import { type FormEvent, useCallback, useEffect, useId, useState } from "react";
import type { SchemaNamedPlacesView, SchemaNamedPlaceView } from "@/api/client";
import { PaneAction, PaneActions } from "@/components/PaneActions";
import { momentWords } from "@/heinzel/jobs/when";
import { t } from "@/i18n";
import { appPlace, zone } from "./device";
import { distanceWords, useChangeNamedPlaces, useNamedPlaces } from "./named";

type Changing = ReturnType<typeof useChangeNamedPlaces>;
/** What a person chooses among; a distance of their own words, such as 1.5 km, stands among them. */
const DISTANCES = [0.2, 0.5, 1, 2, 5, 10, 20, 50, 100];
const FIELD = "h-11 w-full rounded-lg border border-border bg-card px-3 text-ui";

const when = (iso: string) => momentWords(iso, zone());
const listed = (words: readonly string[]) => new Intl.ListFormat("en-GB").format(words);
const begun = (words: string) => words.charAt(0).toUpperCase() + words.slice(1);

/** Where its exact middle is, or how to give it one. */
function middle({ held = [], rough }: SchemaNamedPlaceView): string {
  if (held.length) return t("named.held", { devices: listed(held) });
  return t(rough ? "named.rough" : "named.notHeld");
}

function Edit({ place, change, done }: { place: SchemaNamedPlaceView; change: Changing; done: () => void }) {
  const [name, setName] = useState(place.name);
  const [km, setKm] = useState(place.km);
  const id = useId();
  const distances = [...new Set([...DISTANCES, place.km])].sort((one, other) => one - other);
  const save = (event?: FormEvent) => {
    event?.preventDefault();
    if (name.trim() && !change.isPending)
      change.mutate({ what: "change", place: place.id, name: name.trim(), km }, { onSuccess: done });
  };
  return (
    <form onSubmit={save} className="space-y-3">
      <div className="grid gap-3 sm:grid-cols-2">
        <label htmlFor={`${id}-name`} className="text-sm">
          <span className="mb-1 block">{t("named.name")}</span>
          <input
            id={`${id}-name`}
            value={name}
            maxLength={40}
            autoComplete="off"
            onChange={(event) => setName(event.target.value)}
            className={FIELD}
          />
        </label>
        <label htmlFor={`${id}-km`} className="text-sm">
          <span className="mb-1 block">{t("named.distance")}</span>
          <select id={`${id}-km`} value={km} onChange={(event) => setKm(Number(event.target.value))} className={FIELD}>
            {distances.map((each) => (
              <option key={each} value={each}>
                {distanceWords(each)}
              </option>
            ))}
          </select>
        </label>
      </div>
      <PaneActions align="end" words="all">
        <PaneAction icon={X} type="button" onClick={done}>
          {t("named.cancel")}
        </PaneAction>
        <PaneAction
          icon={Save}
          type="button"
          primary
          disabled={!name.trim() || change.isPending}
          onClick={() => save()}
        >
          {t("named.save")}
        </PaneAction>
      </PaneActions>
    </form>
  );
}

function Place({
  place,
  on,
  change,
  forgotten,
}: {
  place: SchemaNamedPlaceView;
  on: boolean;
  change: Changing;
  forgotten: (place: SchemaNamedPlaceView) => void;
}) {
  const [now, setNow] = useState<"seen" | "edited" | "asked">("seen");
  const tasks = place.tasks ?? [];
  const forget = (sure: boolean) =>
    change.mutate({ what: "forget", place: place.id, sure }, { onSuccess: () => forgotten(place) });
  const facts = [place.where, t("named.near", { km: distanceWords(place.km) })];
  if (place.known) facts.push(t("named.since", { when: when(place.known) }));
  return (
    <li aria-label={place.name} className="space-y-2 py-3">
      <div className="flex items-start gap-3">
        <div className="min-w-0 flex-1 text-sm">
          <p className="break-words text-ui">{place.name}</p>
          <p className="mt-0.5">{facts.filter(Boolean).join(" · ")}</p>
          <p className="mt-0.5 text-muted-foreground">{middle(place)}</p>
          {tasks.length > 0 && now !== "asked" && (
            <p className="mt-0.5 break-words text-muted-foreground">
              {t("named.tasks", { tasks: tasks.map((each) => `“${each}”`).join(", ") })}
            </p>
          )}
        </div>
        {now === "seen" && (
          <div data-row-actions="" className="flex shrink-0 items-center gap-1">
            {on && (
              <PaneAction
                ghost
                icon={Pencil}
                type="button"
                disabled={change.isPending}
                onClick={() => setNow("edited")}
              >
                {t("named.changeOne", { name: place.name })}
              </PaneAction>
            )}
            <PaneAction
              ghost
              icon={X}
              type="button"
              disabled={change.isPending}
              onClick={() => (tasks.length ? setNow("asked") : forget(false))}
            >
              {t("named.forgetOne", { name: place.name })}
            </PaneAction>
          </div>
        )}
      </div>
      {now === "edited" && <Edit place={place} change={change} done={() => setNow("seen")} />}
      {now === "asked" && (
        <div role="alert" className="space-y-1">
          <p className="break-words text-sm">
            {t("named.needed", { tasks: tasks.map((each) => `“${each}”`).join(", ") })}
          </p>
          <PaneActions align="end" words="all">
            <PaneAction icon={X} type="button" onClick={() => setNow("seen")}>
              {t("named.cancel")}
            </PaneAction>
            <PaneAction icon={X} type="button" destructive disabled={change.isPending} onClick={() => forget(true)}>
              {t("named.forget")}
            </PaneAction>
          </PaneActions>
        </div>
      )}
    </li>
  );
}

/** What the system lets this app do now; "" in a browser and in an app that can't say it. */
function useMay(): [string, () => void] {
  const [may, setMay] = useState("");
  const look = useCallback(() => {
    void appPlace()
      ?.may?.()
      .then((word) => setMay(typeof word === "string" ? word : ""))
      .catch(() => setMay(""));
  }, []);
  useEffect(() => {
    look();
    const back = () => document.visibilityState === "visible" && look(); // from the system's settings
    document.addEventListener("visibilitychange", back);
    return () => document.removeEventListener("visibilitychange", back);
  }, [look]);
  const ask = () => {
    void appPlace()
      ?.always?.()
      .then((word) => setMay(typeof word === "string" ? word : ""))
      .catch(look);
  };
  return [may, ask];
}

function Tells({ view }: { view: SchemaNamedPlacesView }) {
  const [may, ask] = useMay();
  const can = may === "open" && Boolean(appPlace()?.always);
  const refused = (may === "no" || may === "not-precise") && Boolean(appPlace()?.settings);
  const tells = view.tells;
  const device = tells && (tells.this ? t("named.this") : begun(tells.name));
  return (
    <div className="space-y-2 text-sm">
      {device && (
        <p>
          {tells?.since ? t("named.tellsSince", { device, when: when(tells.since) }) : t("named.tells", { device })}
        </p>
      )}
      {view.missing && <p role="status">{view.missing}.</p>}
      {may === "always" && <p className="text-muted-foreground">{t("named.alwaysOn")}</p>}
      <PaneActions align="end" words="all">
        {can && (
          <PaneAction icon={MoonStar} type="button" onClick={ask}>
            {t("named.always")}
          </PaneAction>
        )}
        {refused && (
          <PaneAction icon={ExternalLink} type="button" onClick={() => void appPlace()?.settings?.()}>
            {t("places.allow")}
          </PaneAction>
        )}
      </PaneActions>
    </div>
  );
}

export function NamedPlaces() {
  const { data: view } = useNamedPlaces();
  const change = useChangeNamedPlaces();
  const [gone, setGone] = useState<SchemaNamedPlaceView | null>(null);
  if (!view) return null; // an hz without it, or not there yet
  const undo = () => gone && change.mutate({ what: "restore", place: gone }, { onSuccess: () => setGone(null) });
  return (
    <section aria-label={t("named.title")} className="space-y-3">
      <div>
        <p className="text-ui">{t("named.title")}</p>
        <p className="mt-0.5 text-sm text-muted-foreground">{t("named.why")}</p>
      </div>
      {!view.on && <p className="text-sm">{t("named.off")}</p>}
      {view.places.length > 0 ? (
        <ul aria-label={t("named.title")} className="divide-y divide-border/70">
          {view.places.map((place) => (
            <Place key={place.id} place={place} on={view.on} change={change} forgotten={setGone} />
          ))}
        </ul>
      ) : (
        view.on && !gone && <p className="text-sm">{t("named.none")}</p>
      )}
      {gone && (
        <div className="space-y-1">
          <p role="status" className="break-words text-sm">
            {t("named.forgotten", { name: gone.name })}
          </p>
          <PaneActions align="end" words="all">
            <PaneAction icon={RotateCcw} type="button" disabled={change.isPending} onClick={undo}>
              {t("named.undo")}
            </PaneAction>
          </PaneActions>
        </div>
      )}
      {change.error && (
        <p role="alert" className="text-xs text-bad">
          {change.error.message}
        </p>
      )}
      {view.on && view.places.length > 0 && <Tells view={view} />}
    </section>
  );
}
