// Where the user works on a day, as a marker in the day header (never an event row), and its editor when the calendar
// connector can set it (`working_location_editable`); and the color accent of a colored event.
import { useQueryClient } from "@tanstack/react-query";
import { Building2, Check, House, type LucideIcon, MapPin, X } from "lucide-react";
import { type FormEvent, useId, useState } from "react";
import { keys } from "@/api/keys";
import { stream } from "@/api/stream";
import { PaneAction, PaneActions } from "@/components/PaneActions";
import { Button } from "@/components/ui/button";
import { SegmentedControl } from "@/components/ui/segmented";
import { t } from "@/i18n";
import { clock, type DayEvent } from "@/layout/agendaModel";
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

export type DayPlace = { key: string; place: Place; from: string | null };

/** When a part of the day's working location begins, as "13:00"; none when it holds from the day's start. */
function segmentStart({ event, edge }: DayEvent<CardEvent>, tz: string | null): string | null {
  if (event.all_day || (edge !== "only" && edge !== "start")) return null;
  const time = clock(event.start, tz);
  return time === "00:00" ? null : time;
}

/**
 * The day's working locations in the order they begin, each place once: two calendars (or a repeat) listing the
 * same place show one marker. A place that begins during the day says when ("Office from 13:00").
 */
export function dayPlaces<E extends CardEvent>(items: DayEvent<E>[], tz: string | null = null): DayPlace[] {
  const seen = new Map<string, DayPlace>();
  const located = items.filter((item) => item.event.kind === "working_location");
  const ordered = located
    .map((item) => ({ item, from: segmentStart(item, tz) }))
    .sort((a, b) => (a.from ?? "").localeCompare(b.from ?? ""));
  for (const { item, from } of ordered) {
    const place = placeOf(item.event);
    const key = `${place.type}|${(place.label ?? "").toLocaleLowerCase()}`;
    if (!seen.has(key)) seen.set(key, { key, place, from });
  }
  return [...seen.values()];
}

/** What one marker says: the place, and when it begins if that is during the day. */
export function dayPlaceText({ place, from }: { place: Place; from?: string | null }): string {
  return from ? t("calendar.place.from", { place: placeText(place), time: from }) : placeText(place);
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
  places: { key: string; place: Place; from?: string | null }[];
  editable: boolean;
  open: boolean;
  onToggle: () => void;
  date: string;
  editor: string;
}) {
  if (places.length === 0 && !editable) return null;
  const pills = places.map((found, index) => {
    const Icon = PLACE_ICON[found.place.type];
    return (
      <span key={found.key} className="inline-flex min-w-0 items-center gap-1">
        {index > 0 && <span aria-hidden="true">·</span>}
        <span data-place={found.place.type} className={PILL}>
          <Icon className="size-3 shrink-0" aria-hidden="true" />
          <span className="sr-only">{`${t("calendar.kind.working_location")}: `}</span>
          <span className="truncate">{dayPlaceText(found)}</span>
        </span>
      </span>
    );
  });
  if (!editable) return <span className="ml-auto flex min-w-0 max-w-[60%] gap-1">{pills}</span>;
  return (
    <Button
      type="button"
      variant="ghost"
      size="sm"
      aria-expanded={open}
      aria-controls={editor}
      aria-label={
        places.length === 0
          ? t("calendar.place.add", { date })
          : t("calendar.place.edit", { date, place: places.map(dayPlaceText).join(", ") })
      }
      className="ml-auto h-auto min-w-0 max-w-[60%] gap-1 rounded-full p-0 font-normal tracking-normal normal-case pointer-coarse:min-h-11"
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
    </Button>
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
      <PaneActions align="end" words="all">
        <PaneAction icon={X} onClick={onDone}>
          {t("calendar.place.cancel")}
        </PaneAction>
        <PaneAction icon={Check} primary type="submit" disabled={saving}>
          {t("calendar.place.save")}
        </PaneAction>
      </PaneActions>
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
