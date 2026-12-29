// "Where you are" and "Where the workspace is" in Settings (ADR 0251): both places in plain words, how old they are and
// from which device, a switch for each thing they are used for, and a way to forget. Another device is named by its
// kind and last use alone, never by where it is. The town of the workspace set by hand is the setting's own row below,
// and so is the switch for asking online. Whose names of towns these are stands at the end: their licences ask for it.
import { ExternalLink, MapPin, X } from "lucide-react";
import { useEffect, useId, useRef } from "react";
import type { SchemaPlacesView } from "@/api/client";
import { useChangePlaces, usePlaces } from "@/api/queries";
import { PaneAction, PaneActions } from "@/components/PaneActions";
import { Switch } from "@/components/ui/switch";
import { t } from "@/i18n";
import { switchedOff } from "./device";
import { NamedPlaces } from "./NamedPlaces";
import { Names } from "./Names";
import { useSharing } from "./share";

function Toggle({
  label,
  why,
  on,
  busy,
  onToggle,
}: {
  label: string;
  why: string;
  on: boolean;
  busy: boolean;
  onToggle: () => void;
}) {
  const id = useId();
  return (
    <div className="flex items-start gap-6">
      <div className="min-w-0 flex-1">
        <p id={id} className="text-ui">
          {label}
        </p>
        <p className="mt-0.5 text-sm text-muted-foreground">{why}</p>
      </div>
      <Switch labelledBy={id} on={on} disabled={busy} onToggle={onToggle} />
    </div>
  );
}

function You({ view }: { view: SchemaPlacesView }) {
  const { change, own, know, busy, no, tooOld, allow, use, stop } = useSharing(view);
  const toggle = () => {
    if (know) return stop();
    switchedOff.set(false);
    change.mutate({ what: "switch", know: true });
  };
  const forget = () => {
    switchedOff.set(true); // else it would be measured and told again as soon as this window comes to the front
    change.mutate({ what: "forget" });
  };
  return (
    <section aria-label={t("places.you")} className="space-y-3">
      <Toggle label={t("places.know")} why={t("places.why")} on={know} busy={busy} onToggle={toggle} />
      <p role="status" className="text-sm">
        {no ?? view.you.note}
      </p>
      {tooOld && <p className="text-sm text-muted-foreground">{t("places.updateApp")}</p>}
      {change.error && (
        <p role="alert" className="text-xs text-bad">
          {change.error.message}
        </p>
      )}
      {own && (
        <Toggle
          label={t("place.jobs")}
          why={t("places.jobsWhy")}
          on={own.jobs}
          busy={busy}
          onToggle={() => change.mutate({ what: "switch", jobs: !own.jobs })}
        />
      )}
      <PaneActions align="end" words="all">
        {!tooOld && (
          <PaneAction icon={MapPin} type="button" disabled={busy} onClick={() => void use()}>
            {t("places.use")}
          </PaneAction>
        )}
        {allow && (
          <PaneAction icon={ExternalLink} type="button" onClick={allow}>
            {t("places.allow")}
          </PaneAction>
        )}
        {view.you.place && (
          <PaneAction icon={X} type="button" disabled={busy} onClick={forget}>
            {t("places.forget")}
          </PaneAction>
        )}
      </PaneActions>
      <Others view={view} busy={busy} forget={(device) => change.mutate({ what: "forget", device })} />
    </section>
  );
}

function Others({ view, busy, forget }: { view: SchemaPlacesView; busy: boolean; forget: (id: string) => void }) {
  const others = view.devices.filter((device) => !device.this);
  if (!others.length) return null;
  return (
    <ul aria-label={t("places.others")} className="divide-y divide-border/70">
      {others.map((device) => (
        <li key={device.id} className="flex items-center gap-3 py-2 text-sm">
          <span className="min-w-0 flex-1">
            {device.name}
            <span className="text-muted-foreground">
              {" · "}
              {device.used
                ? t("places.used", {
                    when: new Date(device.used).toLocaleString([], { dateStyle: "medium", timeStyle: "short" }),
                  })
                : t("places.neverUsed")}
            </span>
          </span>
          <PaneActions align="end" words="all">
            <PaneAction icon={X} type="button" disabled={busy} onClick={() => forget(device.id)}>
              {t("places.forget")}
            </PaneAction>
          </PaneActions>
        </li>
      ))}
    </ul>
  );
}

function Workspace({ view, looking }: { view: SchemaPlacesView; looking: boolean }) {
  const change = useChangePlaces();
  return (
    <section aria-label={t("places.workspace")} className="space-y-3">
      <p className="text-ui">{t("places.workspace")}</p>
      <p role="status" className="text-sm">
        {looking ? t("places.looking") : view.together ? t("places.together") : view.workspace.note}
      </p>
      <p className="text-sm text-muted-foreground">{t("places.everybody")}</p>
      {change.error && (
        <p role="alert" className="text-xs text-bad">
          {change.error.message}
        </p>
      )}
      <Toggle
        label={t("places.tellOthers")}
        why={t("places.tellOthersWhy")}
        on={view.tell_others}
        busy={change.isPending}
        onToggle={() => change.mutate({ what: "tell-others", tell: !view.tell_others })}
      />
      {view.workspace.place?.at && (
        <PaneActions align="end" words="all">
          <PaneAction
            icon={X}
            type="button"
            disabled={change.isPending}
            onClick={() => change.mutate({ what: "forget", device: "workspace" })}
          >
            {t("places.forget")}
          </PaneAction>
        </PaneActions>
      )}
    </section>
  );
}

/** The section a link names, `?settings=system.place`: the button “Use where I am” of the weather leads here. */
const LINK = "system.place";

/** `looking`: the town just set by hand is being looked up. */
export function PlacesPane({ looking = false }: { looking?: boolean }) {
  const places = usePlaces();
  const pane = useRef<HTMLDivElement>(null);
  const there = Boolean(places.data);
  useEffect(() => {
    // It stands far down a long page, so who was sent here would not find it.
    if (there && new URLSearchParams(window.location.search).get("settings") === LINK)
      pane.current?.scrollIntoView?.({ block: "start" });
  }, [there]);
  if (!places.data) return null; // an hz without it, or not there yet
  return (
    <div ref={pane} className="scroll-mt-14 space-y-8">
      <You view={places.data} />
      <NamedPlaces />
      <Workspace view={places.data} looking={looking} />
      <Names view={places.data} />
    </div>
  );
}
