// Where the user works on a day, as a marker in the day header (never an event row), and its editor when the calendar
// connector can set it (`working_location_editable`); and the color accent of a colored event.
import { useQueryClient } from "@tanstack/react-query";
import { Building2, House, type LucideIcon, MapPin } from "lucide-react";
import { type FormEvent, useId, useState } from "react";
import { keys } from "@/api/keys";
import { stream } from "@/api/stream";
import { Button } from "@/components/ui/button";
import { SegmentedControl } from "@/components/ui/segmented";
import { t } from "@/i18n";
import type { DayEvent } from "@/layout/agendaModel";
import type { CardEvent } from "./meetings";

export type PlaceType = "home" | "office" | "custom";
export type Place = { type: PlaceType; label: string | null };

const PLACE_ICON: Record<PlaceType, LucideIcon> = { home: House, office: Building2, custom: MapPin };

/** The place of a working-location entry; a connector without the structured field gives its title as a named place. */
export function placeOf(event: CardEvent): Place {
  const found = event.working_location;
  if (found) return { type: found.type, label: found.label?.trim() || null };
  return { type: "custom", label: event.title.trim() || null };
}

/** What the marker says: "Home", the office's name (else "Office"), or the place's name. */
export function placeText(place: Place): string {
  if (place.type === "home") return t("calendar.place.home");
  return place.label ?? t(place.type === "office" ? "calendar.place.office" : "calendar.kind.working_location");
}

/** The day's working locations, each once: two calendars (or a repeat) listing the same place show one marker. */
export function dayPlaces<E extends CardEvent>(items: DayEvent<E>[]): { key: string; place: Place }[] {
  const seen = new Map<string, Place>();
  for (const { event } of items) {
    if (event.kind !== "working_location") continue;
    const place = placeOf(event);
    const key = `${place.type}|${(place.label ?? "").toLocaleLowerCase()}`;
    if (!seen.has(key)) seen.set(key, place);
  }
  return [...seen].map(([key, place]) => ({ key, place }));
}

const PILL =
  "inline-flex max-w-full items-center gap-1 truncate rounded-full border px-2 py-0.5 text-[11px] font-normal tracking-normal normal-case";

/** The day's working location(s) in its header; a button that opens the editor when it can be changed. */
export function PlaceMarkers({
  places,
  editable,
  open,
  onToggle,
  date,
  editor,
}: {
  places: { key: string; place: Place }[];
  editable: boolean;
  open: boolean;
  onToggle: () => void;
  date: string;
  editor: string;
}) {
  if (places.length === 0 && !editable) return null;
  const pills = places.map(({ key, place }) => {
    const Icon = PLACE_ICON[place.type];
    return (
      <span key={key} data-place={place.type} className={PILL}>
        <Icon className="size-3 shrink-0" aria-hidden="true" />
        <span className="sr-only">{`${t("calendar.kind.working_location")}: `}</span>
        <span className="truncate">{placeText(place)}</span>
      </span>
    );
  });
  if (!editable) return <span className="ml-auto flex min-w-0 max-w-[60%] gap-1">{pills}</span>;
  return (
    <button
      type="button"
      aria-expanded={open}
      aria-controls={editor}
      aria-label={
        places.length === 0
          ? t("calendar.place.add", { date })
          : t("calendar.place.edit", { date, place: places.map(({ place }) => placeText(place)).join(", ") })
      }
      className="ml-auto flex min-w-0 max-w-[60%] gap-1 rounded-full hover:bg-accent focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none pointer-coarse:min-h-11 pointer-coarse:items-center"
      onClick={onToggle}
    >
      {places.length > 0 ? (
        pills
      ) : (
        <span className={`${PILL} border-dashed text-muted-foreground`}>
          <MapPin className="size-3 shrink-0" aria-hidden="true" />
          {t("calendar.place.set")}
        </span>
      )}
    </button>
  );
}

/** Choose home, an office or a named place for one day, and save it through the calendar connector. */
export function PlaceEditor({
  id,
  day,
  date,
  current,
  onDone,
}: {
  id: string;
  /** `YYYY-MM-DD` in the calendar's time zone. */
  day: string;
  date: string;
  current: Place | null;
  onDone: () => void;
}) {
  const queries = useQueryClient();
  const [type, setType] = useState<PlaceType>(current?.type ?? "home");
  const [label, setLabel] = useState(current?.label ?? "");
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const field = useId();
  const named = label.trim();
  const save = async (submitted: FormEvent) => {
    submitted.preventDefault();
    if (type === "custom" && !named) {
      setError(t("calendar.place.needsName"));
      return;
    }
    setSaving(true);
    setError(null);
    try {
      await stream("/org/calendar-working-location", {}, () => {}, undefined, {
        day,
        type,
        label: type === "home" ? null : named || null,
      });
      await queries.invalidateQueries({ queryKey: keys.org.all });
      onDone();
    } catch (failure) {
      setError(t("calendar.place.failed", { error: failure instanceof Error ? failure.message : String(failure) }));
    } finally {
      setSaving(false);
    }
  };
  return (
    <form
      id={id}
      aria-label={t("calendar.place.editor", { date })}
      className="mb-2 space-y-2 rounded-md border p-2 text-sm font-normal tracking-normal normal-case"
      onSubmit={save}
    >
      <SegmentedControl
        legend={t("calendar.kind.working_location")}
        value={type}
        onSelect={setType}
        selectOnArrow
        segments={[
          { value: "home", label: t("calendar.place.home"), icon: House },
          { value: "office", label: t("calendar.place.office"), icon: Building2 },
          { value: "custom", label: t("calendar.place.custom"), icon: MapPin },
        ]}
      />
      {type !== "home" && (
        <div className="space-y-1">
          <label htmlFor={field} className="block text-muted-foreground">
            {t(type === "office" ? "calendar.place.officeName" : "calendar.place.customName")}
          </label>
          <input
            id={field}
            value={label}
            maxLength={100}
            aria-required={type === "custom"}
            onChange={(changed) => setLabel(changed.target.value)}
            className="h-9 w-full rounded-md border bg-background px-2 focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none pointer-coarse:h-11"
          />
        </div>
      )}
      {error && (
        <p role="alert" className="text-bad">
          {error}
        </p>
      )}
      <div className="flex justify-end gap-2">
        <Button type="button" variant="ghost" size="sm" className="pointer-coarse:min-h-11" onClick={onDone}>
          {t("calendar.place.cancel")}
        </Button>
        <Button type="submit" size="sm" disabled={saving} className="pointer-coarse:min-h-11">
          {t("calendar.place.save")}
        </Button>
      </div>
    </form>
  );
}

/** A colored event's accent: a dot in the event's color, ringed in the muted text color so it shows on any theme. */
export function ColorDot({ color, label }: { color: string | null | undefined; label?: string | null }) {
  const hex = color && /^#[0-9a-f]{6}$/i.test(color) ? color : null;
  if (!hex) return null;
  return (
    <span
      data-color={hex}
      role="img"
      aria-label={label ? t("calendar.colorNamed", { label }) : t("calendar.color")}
      className="mt-1.5 size-2.5 shrink-0 rounded-full ring-1 ring-muted-foreground"
      style={{ backgroundColor: hex }}
    />
  );
}
