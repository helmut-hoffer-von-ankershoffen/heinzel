// The draft of a new Heinzel (`/heinzel?create=1`): a name and a look, nothing made before Save; and the choices of a
// look with their words, which the look editor shares.
import { useQueryClient } from "@tanstack/react-query";
import { type KeyboardEvent, useEffect, useId, useRef, useState } from "react";
import {
  api,
  problem,
  type SchemaHeinzelAppearance,
  type SchemaSessionList,
  type SchemaSessionSnapshot,
} from "@/api/client";
import { keys } from "@/api/keys";
import { HeinzelAvatar } from "@/components/HeinzelAvatar";
import { ACCESSORIES, AGES, BEARDS, BUILDS, HATS, SHIRTS } from "@/components/heinzel";
import { Button } from "@/components/ui/button";
import { appearanceLook } from "@/heinzel/look";
import { type MessageKey, t } from "@/i18n";
import { cn } from "@/lib/utils";

const newDraftKey = "hz.personal-heinzel.new-draft";
const defaultLook: SchemaHeinzelAppearance = { age: "grown", build: "regular" };
const field = "block w-full rounded border border-border bg-background px-2 py-1 text-sm";

type ProfileDraft = { name: string; appearance: SchemaHeinzelAppearance };
type NewDraft = ProfileDraft & { request_id?: string };
const REQUEST_ID = /^[A-Za-z0-9][A-Za-z0-9_-]{0,127}$/;

function parseDraft(stored: unknown): ProfileDraft | null {
  if (!stored || typeof stored !== "object" || !("name" in stored) || typeof stored.name !== "string") return null;
  if (!("appearance" in stored) || !stored.appearance || typeof stored.appearance !== "object") return null;
  const appearance = stored.appearance as Record<string, unknown>;
  const age = appearance.age;
  const build = appearance.build;
  if (!AGES.includes(age as (typeof AGES)[number]) || !BUILDS.includes(build as (typeof BUILDS)[number])) return null;
  const beard = appearance.beard;
  const hat = appearance.hat;
  const shirt = appearance.shirt;
  const accessories = appearance.accessories ?? [];
  if (
    (beard !== undefined && beard !== null && !BEARDS.includes(beard as (typeof BEARDS)[number])) ||
    (hat !== undefined && hat !== null && !Object.hasOwn(HATS, String(hat))) ||
    (shirt !== undefined && shirt !== null && !Object.hasOwn(SHIRTS, String(shirt))) ||
    !Array.isArray(accessories) ||
    !accessories.every((item) => typeof item === "string" && ACCESSORIES.includes(item as (typeof ACCESSORIES)[number]))
  )
    return null;
  return {
    name: stored.name,
    appearance: {
      age: age as SchemaHeinzelAppearance["age"],
      build: build as SchemaHeinzelAppearance["build"],
      ...(beard === undefined ? {} : { beard: beard as SchemaHeinzelAppearance["beard"] }),
      ...(hat === undefined ? {} : { hat: hat as SchemaHeinzelAppearance["hat"] }),
      ...(shirt === undefined ? {} : { shirt: shirt as SchemaHeinzelAppearance["shirt"] }),
      accessories: accessories as SchemaHeinzelAppearance["accessories"],
    },
  };
}

/** The not yet created Heinzel of this tab; `request_id` is set once its creation was sent and may have happened. */
export function readNewDraft(): NewDraft | null {
  try {
    const stored: unknown = JSON.parse(sessionStorage.getItem(newDraftKey) ?? "null");
    const draft = parseDraft(stored);
    if (!draft) return null;
    const request = (stored as { request_id?: unknown }).request_id;
    if (request === undefined) return draft;
    if (typeof request !== "string" || !REQUEST_ID.test(request)) return null;
    return { ...draft, request_id: request };
  } catch {
    return null;
  }
}

// These private mutations do not use the API's 503-as-result convention: a non-2xx response is always uncertain.
async function personalResult<T>(call: Promise<{ data?: T; error?: unknown; response: Response }>): Promise<T> {
  const { data, error, response } = await call;
  if (response.ok && data !== undefined) return data;
  throw problem(response.status, error);
}

/** A Heinzel that does not exist yet: its name and look are a draft in this tab until Save creates it (ADR 0049). */
export function NewHeinzelDraft({
  onCancel,
  onCreated,
}: {
  onCancel: () => void;
  onCreated: (created: SchemaSessionSnapshot) => void;
}) {
  const client = useQueryClient();
  const [stored] = useState(readNewDraft);
  const [name, setName] = useState(stored?.name ?? "");
  const [look, setLook] = useState<SchemaHeinzelAppearance>(stored?.appearance ?? defaultLook);
  // A sent creation keeps its id and exact body, so a retry recovers the same Heinzel instead of making a second.
  const [pending, setPending] = useState<Required<NewDraft> | null>(
    stored?.request_id ? { ...stored, request_id: stored.request_id } : null,
  );
  const [busy, setBusy] = useState(false);
  const running = useRef(false);
  const [error, setError] = useState(false);
  const [storageFailed, setStorageFailed] = useState(false);

  useEffect(() => {
    if (pending) return;
    try {
      if (!name && JSON.stringify(look) === JSON.stringify(defaultLook)) sessionStorage.removeItem(newDraftKey);
      else sessionStorage.setItem(newDraftKey, JSON.stringify({ name, appearance: look }));
      setStorageFailed(false);
    } catch {
      setStorageFailed(true);
    }
  }, [look, name, pending]);

  const create = async () => {
    if (running.current || (!pending && !name.trim())) return;
    running.current = true;
    const request = pending ?? { request_id: crypto.randomUUID(), name: name.trim(), appearance: look };
    try {
      const serialized = JSON.stringify(request);
      sessionStorage.setItem(newDraftKey, serialized);
      if (sessionStorage.getItem(newDraftKey) !== serialized) throw new Error("Creation recovery unavailable");
    } catch {
      running.current = false;
      setStorageFailed(true);
      setError(true);
      return;
    }
    setPending(request);
    setBusy(true);
    setError(false);
    try {
      const created = await personalResult(api.POST("/heinzel/new-chat", { body: request }));
      if (!/^hz-[0-9A-HJKMNP-TV-Z]{26}$/.test(created.session_id) || created.heinzel_id !== created.session_id) {
        throw new Error("Invalid creation acknowledgement");
      }
      try {
        sessionStorage.removeItem(newDraftKey);
      } catch {
        // The Heinzel exists; a stale draft would only offer the same idempotent request again.
      }
      client.setQueryData(keys.heinzel.session(created.session_id), created);
      // Its card joins the list at once: the page keeps its height while a phone scrolls to the conversation.
      client.setQueryData<SchemaSessionList>(keys.heinzel.sessions, (list) =>
        list && !list.sessions?.some((item) => item.session_id === created.session_id)
          ? {
              ...list,
              sessions: [
                {
                  session_id: created.session_id,
                  name: created.name,
                  state: "proposed",
                  last_seq: 0,
                  updated_at: new Date().toISOString(),
                  appearance: created.appearance,
                  activity: "idle",
                  last_run_failed: false,
                  queued_runs: 0,
                  runs_last_hour: 0,
                  waiting_count: 0,
                },
                ...(list.sessions ?? []),
              ],
            }
          : list,
      );
      void client.invalidateQueries({ queryKey: keys.heinzel.sessions });
      onCreated(created);
    } catch {
      setError(true);
    } finally {
      running.current = false;
      setBusy(false);
    }
  };
  const discard = () => {
    try {
      sessionStorage.removeItem(newDraftKey);
    } catch {
      // Nothing was created by a draft; an unreadable store leaves nothing to clean.
    }
    onCancel();
  };

  return (
    <form
      aria-labelledby="new-heinzel"
      className="space-y-3 rounded-lg border border-border bg-card p-4"
      onSubmit={(event) => {
        event.preventDefault();
        void create();
      }}
    >
      <h2 id="new-heinzel" className="text-base font-semibold">
        {t("personal.draftTitle")}
      </h2>
      <p className="text-sm text-muted-foreground">{t("personal.draftHelp")}</p>
      <LookFields
        name={name}
        look={look}
        disabled={busy || pending !== null}
        onName={setName}
        onLook={setLook}
        autoFocus
      />
      {error && <p role="alert">{t("personal.createError")}</p>}
      {storageFailed && <p role="status">{t("personal.draftStorageFailed")}</p>}
      <div className="flex flex-wrap gap-2">
        <Button type="submit" disabled={busy || (!pending && !name.trim())}>
          {pending && !busy ? t("personal.retryCreate") : t("personal.createSubmit")}
        </Button>
        <Button type="button" variant="outline" disabled={busy} onClick={discard}>
          {t("personal.discardDraft")}
        </Button>
      </div>
      {pending && !busy && <p className="text-sm text-muted-foreground">{t("personal.discardPendingHelp")}</p>}
    </form>
  );
}

export const AGE_LABEL: Record<(typeof AGES)[number], MessageKey> = {
  baby: "personal.age.baby",
  young: "personal.age.young",
  grown: "personal.age.grown",
  old: "personal.age.old",
};
export const BEARD_LABEL: Record<(typeof BEARDS)[number], MessageKey> = {
  none: "personal.beard.none",
  short: "personal.beard.short",
  medium: "personal.beard.medium",
  long: "personal.beard.long",
};
export const BUILD_LABEL: Record<(typeof BUILDS)[number], MessageKey> = {
  slim: "personal.build.slim",
  regular: "personal.build.regular",
  round: "personal.build.round",
};
const COLOUR_LABEL: Record<keyof typeof HATS | keyof typeof SHIRTS, MessageKey> = {
  red: "personal.colour.red",
  rust: "personal.colour.rust",
  ochre: "personal.colour.ochre",
  green: "personal.colour.green",
  teal: "personal.colour.teal",
  blue: "personal.colour.blue",
  purple: "personal.colour.purple",
  slate: "personal.colour.slate",
  "red-brown": "personal.colour.redBrown",
  rose: "personal.colour.rose",
};

const SWATCH_STEP: Record<string, number> = { ArrowDown: 1, ArrowRight: 1, ArrowUp: -1, ArrowLeft: -1 };

/** One colour choice as swatches: the theme's own colour first, then the closed palette, each named for a reader. */
export function Swatches<Colour extends keyof typeof COLOUR_LABEL>({
  label,
  palette,
  value,
  onChange,
}: {
  label: string;
  palette: Record<Colour, string>;
  value: Colour | null;
  onChange: (value: Colour | null) => void;
}) {
  const choices: [Colour | null, string][] = [
    [null, t("personal.themeDefault")],
    ...(Object.keys(palette) as Colour[]).map((item): [Colour, string] => [item, t(COLOUR_LABEL[item])]),
  ];
  const id = useId();
  // The radio pattern (WAI-ARIA): one tab stop, the chosen swatch; arrow keys, Home and End choose and move the focus.
  const at = Math.max(
    0,
    choices.findIndex(([item]) => item === value),
  );
  const onKey = (event: KeyboardEvent<HTMLDivElement>) => {
    const step = SWATCH_STEP[event.key];
    let next = -1;
    if (step !== undefined) next = (at + step + choices.length) % choices.length;
    else if (event.key === "Home") next = 0;
    else if (event.key === "End") next = choices.length - 1;
    const choice = choices[next];
    if (choice === undefined) return;
    event.preventDefault();
    onChange(choice[0]);
    event.currentTarget.querySelectorAll<HTMLElement>('[role="radio"]')[next]?.focus();
  };
  return (
    <div className="space-y-1 text-sm">
      <span id={id}>{label}</span>
      <div role="radiogroup" aria-labelledby={id} onKeyDown={onKey} className="flex flex-wrap gap-1.5">
        {choices.map(([item, name], index) => (
          // A swatch of a radio group: the shared icon button, painted in the colour it chooses.
          <Button
            key={item ?? "theme"}
            type="button"
            variant="ghost"
            size="icon"
            role="radio"
            aria-checked={value === item}
            tabIndex={index === at ? 0 : -1}
            aria-label={name}
            title={name}
            onClick={() => onChange(item)}
            style={item ? { backgroundColor: palette[item] } : undefined}
            className={cn(
              "size-8 shrink-0 rounded-full border border-border pointer-coarse:size-11",
              // The theme's own colour is no colour of the palette: a split disc, half surface and half foreground.
              !item && "bg-linear-to-br from-muted from-50% to-foreground/40 to-50%",
              value === item && "ring-2 ring-primary ring-offset-2 ring-offset-background",
            )}
          />
        ))}
      </div>
    </div>
  );
}

/** A Heinzel's name and its choices, with the figure they make; the draft’s fields. */
function LookFields({
  name,
  look,
  disabled,
  onName,
  onLook,
  autoFocus = false,
}: {
  name: string;
  look: SchemaHeinzelAppearance;
  disabled: boolean;
  onName: (name: string) => void;
  onLook: (look: SchemaHeinzelAppearance) => void;
  autoFocus?: boolean;
}) {
  return (
    <>
      <div className="flex items-center gap-4">
        <HeinzelAvatar label={t("personal.preview")} {...appearanceLook(look)} className="h-24 w-16" />
        <p className="text-sm text-muted-foreground">{t("personal.previewHelp")}</p>
      </div>
      <fieldset disabled={disabled} className="grid min-w-0 gap-3 sm:grid-cols-2">
        <label className="space-y-1 text-sm">
          <span>{t("personal.name")}</span>
          <input
            className={field}
            value={name}
            required
            maxLength={100}
            // biome-ignore lint/a11y/noAutofocus: the draft opens on the person's request and its first step is the name
            autoFocus={autoFocus}
            onChange={(event) => onName(event.target.value)}
          />
        </label>
        <label className="space-y-1 text-sm">
          <span>{t("personal.age")}</span>
          <select
            className={field}
            value={look.age}
            onChange={(event) => onLook({ ...look, age: event.target.value as SchemaHeinzelAppearance["age"] })}
          >
            {AGES.map((item) => (
              <option key={item} value={item}>
                {t(AGE_LABEL[item])}
              </option>
            ))}
          </select>
        </label>
        <label className="space-y-1 text-sm">
          <span>{t("personal.beard")}</span>
          <select
            className={field}
            value={look.beard ?? ""}
            onChange={(event) =>
              onLook({ ...look, beard: (event.target.value || null) as SchemaHeinzelAppearance["beard"] })
            }
          >
            <option value="">{t("personal.ageDefault")}</option>
            {BEARDS.map((item) => (
              <option key={item} value={item}>
                {t(BEARD_LABEL[item])}
              </option>
            ))}
          </select>
        </label>
        <label className="space-y-1 text-sm">
          <span>{t("personal.build")}</span>
          <select
            className={field}
            value={look.build}
            onChange={(event) => onLook({ ...look, build: event.target.value as SchemaHeinzelAppearance["build"] })}
          >
            {BUILDS.map((item) => (
              <option key={item} value={item}>
                {t(BUILD_LABEL[item])}
              </option>
            ))}
          </select>
        </label>
        <Swatches
          label={t("personal.hat")}
          palette={HATS}
          value={look.hat ?? null}
          onChange={(hat) => onLook({ ...look, hat })}
        />
        <Swatches
          label={t("personal.shirt")}
          palette={SHIRTS}
          value={look.shirt ?? null}
          onChange={(shirt) => onLook({ ...look, shirt })}
        />
        <fieldset className="space-y-1 text-sm">
          <legend>{t("personal.accessories")}</legend>
          {ACCESSORIES.map((accessory) => (
            <label key={accessory} className="mr-3 inline-flex min-h-8 items-center gap-1">
              <input
                type="checkbox"
                checked={(look.accessories ?? []).includes(accessory)}
                onChange={(event) =>
                  onLook({
                    ...look,
                    accessories: event.target.checked
                      ? [...(look.accessories ?? []), accessory]
                      : (look.accessories ?? []).filter((item) => item !== accessory),
                  })
                }
              />
              {t(`personal.accessory.${accessory}`)}
            </label>
          ))}
        </fieldset>
      </fieldset>
    </>
  );
}
