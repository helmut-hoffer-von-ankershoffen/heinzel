// The shared SDK hosts installed factories; provider identities and routes remain declarations (ADR 0094).

import { notifyManager, useQuery, useQueryClient } from "@tanstack/react-query";
import * as React from "react";
import * as ReactDOM from "react-dom";
// biome-ignore lint/style/noRestrictedImports: for plugins, with the app's own `useSearchParams` in it
import * as router from "react-router";
import { useLocation } from "react-router";
import { requestMenuAction } from "@/about/menu";
import { afresh } from "@/api/afresh";
import { api, type SchemaOperationCall, unwrap } from "@/api/client";
import { readDeadline, timedOut } from "@/api/deadline";
import { keys } from "@/api/keys";
import { readInTurn } from "@/api/readTurns";
import { ReadError, standing } from "@/api/standing";
import { token } from "@/api/token";
import { type About, AboutNumbers } from "@/components/AboutNumbers";
import { type Effect, useEffectRunner } from "@/components/Contributions";
import { NotFresh } from "@/components/common";
import { PaneAction, PaneActions, PaneTitle } from "@/components/PaneActions";
import { SettingsShortcut } from "@/components/SettingsShortcut";
import { Button } from "@/components/ui/button";
import { pointOffered, usePointOffered } from "@/features/point/entry";
import { t } from "@/i18n";
import { clock } from "@/layout/agendaModel";
import { useSearchParams } from "@/lib/address";
import { openLink } from "@/lib/openLink";
import { confirmOperation, LONG_FORM_VALUE, plainCall, saveOnClickChosen, writeRunning } from "@/lib/operationRun";
import { NotFound } from "@/pages/Profile";
import { deviceHeaders } from "@/place/device";
import {
  CLICK_SAVE_BUSY,
  clickSaveFree,
  holdClickSave,
  releaseClickSave,
  runOnClick,
  SaveToast,
  type Saving,
  takePress,
  useGesture,
} from "./saveOnClick";
import { ViewPlaceholder } from "./ViewPlaceholder";

export type ViewEntry = {
  id: string;
  /** Whose it is: the module that declares it, and the plugin that brings the module. */
  module?: string;
  plugin?: string | null;
  title: string;
  icon_src?: string | null;
  fallback: string;
  slot: "page" | "panel" | "sidebar" | "settings" | "background";
  order: number;
  refresh: number;
  abi: number;
  section: string | null;
  route: string | null;
  bundle: string | null;
  styles: string[];
  actions: Record<string, Effect>;
  source: { path: string; method: string; query: Record<string, string | number | boolean> } | null;
  problem: string | null;
  /** Where the page's numbers come from: a small (i) beside its title. */
  about?: About | null;
};

export type ViewProps = {
  data: unknown;
  loading: boolean;
  visible: boolean;
  onClose: () => void;
  flowing: boolean;
  compact: boolean;
  /**
   * Run a declared action; a write asks first, with `summary` as its line under the headline when given. A write its
   * operation declares as saving on click saves on the person's own click instead, with a toast (ADR 0186).
   */
  run: (action: string, options?: RunOptions) => void;
  /**
   * Send what the person typed to a declared action's inputs; the app asks first (or saves on the click, as `run`)
   * and settles with the result.
   */
  submit: (action: string, values: Record<string, FormValue>, options?: RunOptions) => Promise<unknown>;
  /**
   * What the person's press does for a declared write now, so the view words its button by it: it `saves` at once, or
   * it `asks` in the confirmation first. Undefined for anything that is no write of this view. The view is drawn again,
   * with a new function, when an answer changes. It only tells: `run` and `submit` decide anew at the press (ADR 0186).
   */
  pressDoes: (action: string) => PressAnswer | undefined;
};
export type PressAnswer = "saves" | "asks";
export type FormValue = string | number | boolean;
/**
 * What the page knows at the click, e.g. `{ summary: "Save 10 verdicts: 7 approved, 2 rejected, 1 amended" }`:
 * shown as plain text (never markup), on one line of at most `SUMMARY_LENGTH` characters.
 */
export type RunOptions = { summary?: string };

/** The longest page summary the confirmation shows; a longer one ends in an ellipsis. */
export const SUMMARY_LENGTH = 160;
const PLACEHOLDER_LENGTH = 60;
/** The longest words an action's own toast shows; the server's limit for them before anything is filled in. */
const TOAST_LENGTH = 40;

/** One line of plain text: control and invisible characters gone, spaces collapsed, at most `limit` characters. */
function oneLine(value: unknown, limit: number): string {
  // biome-ignore lint/suspicious/noControlCharactersInRegex: removing them is the point
  const text = String(value).replace(/[\u0000-\u001f\u007f-\u009f\u200b-\u200f\u2028-\u202e\u2060-\u206f\ufeff]/g, " ");
  const line = text.split(/\s+/).filter(Boolean).join(" ");
  return line.length > limit ? `${line.slice(0, limit - 1)}…` : line;
}

/** `words` with each `{name}` replaced by what the person typed into the input `name`. */
function filled(words: string | null | undefined, values: Record<string, FormValue>): string | null | undefined {
  return words?.replace(/\{([a-z_][a-z0-9_]*)\}/g, (whole, name: string) =>
    name in values ? oneLine(values[name], PLACEHOLDER_LENGTH) : whole,
  );
}

/** The call with the page's own summary as the line under the headline; plain text, one line, capped. */
export function withSummary<T extends { summary: string; confirm_detail?: string | null }>(
  call: T,
  options?: RunOptions,
): T & { confirm_detail?: string | null } {
  const summary = options?.summary === undefined ? "" : oneLine(options.summary, SUMMARY_LENGTH);
  return summary ? { ...call, confirm_detail: summary } : call;
}

const quoted = (value: FormValue) =>
  typeof value === "string" ? `'${value.replaceAll("'", `'"'"'`)}'` : JSON.stringify(value);

export { LONG_FORM_VALUE };

const SHOWN_OF_LONG = 200;
// A file a view sends as text (base64) would fill the dialog with noise; its start and its length say enough.
const shown = (value: FormValue) =>
  typeof value === "string" && value.length > LONG_FORM_VALUE
    ? `${quoted(`${value.slice(0, SHOWN_OF_LONG)}…`)} (${value.length.toLocaleString("en")} characters)`
    : quoted(value);

/** The call a view's form makes: only a private mutation's declared inputs, shown in the dialog as they will run. */
export function formCall(effect: Effect | undefined, values: Record<string, FormValue>, options?: RunOptions) {
  if (effect?.kind !== "operation" || !effect.call?.body) throw new Error("This view has no form for that");
  const inputs = new Set(effect.inputs ?? []);
  const typed = Object.entries(values);
  for (const [name, value] of typed) {
    if (!inputs.has(name)) throw new Error(`This form takes no ${name}`);
    const plain = typeof value === "string" || typeof value === "boolean" || Number.isFinite(value);
    if (!plain) throw new Error(`${name} must be text, a number or yes/no`);
  }
  const words = typed.map(([name, value]) => `--${name.replaceAll("_", "-")} ${shown(value)}`);
  return withSummary(
    {
      ...effect.call,
      body: { ...effect.call.body, ...values },
      command: [effect.call.command, ...words].join(" "),
      confirm: filled(effect.call.confirm, values),
      confirm_detail: filled(effect.call.confirm_detail, values),
      saving: filled(effect.call.saving, values),
      saved: filled(effect.call.saved, values),
      not_saved: filled(effect.call.not_saved, values),
    },
    options,
  );
}

/**
 * Whether the person's press saves `call` without asking: the server allows it, or they just did (`justChosen`). The
 * press itself and what a view hears about it both ask here, so they can't differ.
 */
const savesOnPress = (call: SchemaOperationCall, justChosen: ReadonlySet<string>): boolean =>
  call.consent === "click" || justChosen.has(call.consent_operation ?? "");

/**
 * As the footer's button does, but only for the press of a person: a page never starts it by itself. Asked again on the
 * press, for a page may have kept this from when it was offered.
 */
const pointFromView = (): void => {
  if (pointOffered() && takePress()) requestMenuAction("suggest");
};
// Plugins draw actions with the same components as the app (design/README.md, "Actions").
export const viewSDK = {
  abi: 1,
  // What this app's SDK can do beyond the first ABI 1 release, so a view offers only what works here.
  // `form-long-values`: the confirmation shortens a long typed value, so a form may send a file as text.
  // `settings-diagnostics`: a connector's Diagnostics mounts the plugin's `settings` views only while it is open.
  // `open-link`: `openLink(url)` opens an http(s) link in the app's built-in browser, else a new browser tab.
  // `confirm-summary`: `run` and `submit` take `{ summary }`, the confirmation's line under its headline.
  // `save-on-click`: a write declared `consent="click"` saves on the person's click with a toast (ADR 0186).
  // `save-retry`: `submit` settles as the toast's Retry ends, instead of failing before the person pressed it.
  // `key-press`: the key a button names in `aria-keyshortcuts` counts as a press of it while the focus is in the view.
  // `press-answer`: a view's `pressDoes(action)` says whether the person's press saves at once or asks first.
  // `about-numbers`: `AboutNumbers`, the small (i) that says where the numbers of a chart or table come from.
  features: [
    "form-long-values",
    "settings-diagnostics",
    "open-link",
    "confirm-summary",
    "save-on-click",
    "save-retry",
    "key-press",
    "press-answer",
    "about-numbers",
  ] as readonly string[],
  React,
  ReactDOM,
  // A plugin changes the address as hz does, from the newest one.
  router: { ...router, useSearchParams },
  Button,
  SettingsShortcut,
  PaneActions,
  PaneAction,
  PaneTitle,
  AboutNumbers,
  openLink,
  /** "Suggest a change" for a button of the view's own; undefined while it can't be offered, so the view hides it. */
  get startPointing(): (() => void) | undefined {
    return pointOffered() ? pointFromView : undefined;
  },
};
Reflect.set(globalThis, Symbol.for("heinzel.plugin-sdk.1"), viewSDK);
export type ViewSDK = typeof viewSDK;
export type ViewFactory = (sdk: ViewSDK) => React.ComponentType<ViewProps>;

/** Only active provider projections are returned; query failure cannot resurrect an absent provider. */
export function useViews() {
  const views = useQuery({
    queryKey: ["ui", "views"],
    queryFn: (): Promise<ViewEntry[]> => unwrap(api.GET("/system/ui/views")),
    refetchInterval: 60_000,
    // What a press does may have been changed in another window or on the command line meanwhile (ADR 0186).
    refetchOnWindowFocus: "always",
    retry: false,
  });
  const listed = views.data;
  React.useEffect(() => {
    if (listed) dropOldStylesheets(listed);
  }, [listed]);
  return views;
}

const factories = new Map<string, Promise<React.ComponentType<ViewProps>>>();

/** How long a view waits for its stylesheets before it paints without them. */
export const STYLE_WAIT_MS = 1500;
const stylesheets = new Map<string, Promise<void>>();

/**
 * Put a view's stylesheet into the page once, outside React's render, and settle when it loaded, failed or took too
 * long. React's own `<link precedence>` holds a commit until the sheet loads; a view that re-renders synchronously
 * then never yields, the load event never fires and the page freezes (kmc9s). A sheet never holds back paint here.
 */
export function addStylesheet(href: string): Promise<void> {
  const url = new URL(href, window.location.origin).href;
  const known = stylesheets.get(url);
  if (known) return known;
  const link = document.createElement("link");
  link.rel = "stylesheet";
  link.href = url;
  link.dataset.pluginStyle = "";
  const settled = new Promise<void>((resolve) => {
    link.addEventListener("load", () => resolve(), { once: true });
    link.addEventListener("error", () => resolve(), { once: true });
  });
  document.head.append(link);
  stylesheets.set(url, settled);
  return settled;
}

/**
 * Take out the stylesheets no listed view has any more. An update gives a plugin's files new addresses, so its new
 * sheet comes beside the old one, whose rules would go on until the page is loaded again.
 */
function dropOldStylesheets(listed: readonly ViewEntry[]): void {
  const current = new Set(
    listed.flatMap((entry) => (entry.styles ?? []).map((href) => new URL(href, window.location.origin).href)),
  );
  for (const link of document.head.querySelectorAll<HTMLLinkElement>("link[data-plugin-style]")) {
    if (current.has(link.href)) continue;
    link.remove();
    stylesheets.delete(link.href);
  }
}

/** All of a view's stylesheets, or the wait budget, whichever comes first; never rejects. */
export function viewStyles(hrefs: readonly string[], wait = STYLE_WAIT_MS): Promise<void> {
  if (hrefs.length === 0) return Promise.resolve();
  let timer: ReturnType<typeof setTimeout> | undefined;
  const budget = new Promise<void>((resolve) => {
    timer = setTimeout(resolve, wait);
  });
  return Promise.race([Promise.all(hrefs.map(addStylesheet)).then(() => undefined), budget]).finally(() =>
    clearTimeout(timer),
  );
}

export function loadView(entry: ViewEntry): Promise<React.ComponentType<ViewProps>> {
  if (entry.abi !== viewSDK.abi || !entry.bundle || entry.problem) return Promise.reject(new Error(entry.fallback));
  const url = new URL(entry.bundle, window.location.origin);
  if (url.origin !== window.location.origin || !url.pathname.startsWith("/plugin-assets/"))
    return Promise.reject(new Error("View bundle must be an installed local asset"));
  const cached = factories.get(url.href);
  if (cached) return cached;
  const deadline = readDeadline();
  const late = new Promise<never>((_, reject) => deadline.addEventListener("abort", () => reject(deadline.reason)));
  const loaded = Promise.race([import(/* @vite-ignore */ url.href), late]).then((module: { default?: ViewFactory }) => {
    return viewComponent(module.default);
  });
  factories.set(url.href, loaded);
  // A bundle that did not arrive is asked again the next time.
  loaded.catch((error) => timedOut(error) && factories.delete(url.href));
  return loaded;
}

/** Validate React element types, including memo, lazy and forwardRef objects. */
export function viewComponent(factory: unknown): React.ComponentType<ViewProps> {
  if (typeof factory !== "function") throw new Error("View factory is missing");
  const component = (factory as ViewFactory)(viewSDK);
  if (typeof component === "function") return component;
  if (component && typeof component === "object") {
    const type = Reflect.get(component, "$$typeof");
    if ([Symbol.for("react.memo"), Symbol.for("react.forward_ref"), Symbol.for("react.lazy")].includes(type))
      return component;
  }
  throw new Error("View factory returned no component");
}

class ViewBoundary extends React.Component<{ fallback: string; children: React.ReactNode }, { failed: boolean }> {
  state = { failed: false };
  static getDerivedStateFromError() {
    return { failed: true };
  }
  render() {
    const { fallback, children } = this.props;
    return this.state.failed ? fallback && <p role="status">{fallback}</p> : children;
  }
}

export function InstalledView({
  entry,
  onClose,
  flowing = false,
  compact = false,
  visible = true,
}: {
  entry: ViewEntry;
  onClose: () => void;
  flowing?: boolean;
  compact?: boolean;
  visible?: boolean;
}) {
  const effects = useEffectRunner();
  const queries = useQueryClient();
  usePointOffered(); // A view asks the SDK for `startPointing` as it draws: once that changes, it draws again.
  const component = useQuery({
    queryKey: ["view-factory", entry.id, entry.bundle],
    // The stylesheets load beside the bundle, before the view mounts; a slow or failed sheet only delays it briefly.
    queryFn: async () => (await Promise.all([loadView(entry), viewStyles(entry.styles ?? [])]))[0],
    retry: false,
  });
  const styles = (entry.styles ?? []).join("\n");
  // A view whose factory was already known still gets its sheets; adding them twice is a no-op.
  React.useEffect(() => {
    if (styles) for (const href of styles.split("\n")) void addStylesheet(href);
  }, [styles]);
  const data = useQuery({
    queryKey: ["view-data", entry.id, entry.source?.path],
    enabled: Boolean(visible && entry.source && !entry.problem),
    queryFn: async ({ signal }): Promise<unknown> => {
      if (entry.source?.method !== "GET") throw new Error("A view source must be read-only");
      // The server builds the source call from its owning module; factories receive values, never bearer tokens.
      const url = new URL(`/api${entry.source.path}`, window.location.origin);
      for (const [name, value] of Object.entries(entry.source.query)) url.searchParams.set(name, String(value));
      // Which device asks: the weather is for where its person is (ADR 0251).
      const headers = { Authorization: `Bearer ${token() ?? ""}`, ...afresh(), ...deviceHeaders() };
      const response = await readInTurn(new Request(url, { headers, signal: readDeadline(signal) }));
      if (!response.ok) throw new ReadError(response.status, "View source is unavailable");
      return response.json();
    },
    refetchInterval: entry.refresh * 1000,
    retry: false,
  });
  const gesture = useGesture();
  const [saving, setSaving] = React.useState<Saving | null>(null);
  /** Ends the wait of whoever asked for a save that failed; set while the toast offers its Retry. */
  const giveUp = React.useRef<(() => void) | null>(null);
  const settleOpen = React.useCallback(() => {
    const end = giveUp.current;
    giveUp.current = null;
    end?.();
  }, []);
  const closeToast = React.useCallback(() => {
    settleOpen();
    setSaving(null);
  }, [settleOpen]);
  const here = React.useRef(true);
  React.useEffect(() => {
    here.current = true;
    return () => {
      here.current = false;
      settleOpen(); // the toast goes with the view, and with it the Retry
    };
  }, [settleOpen]);
  const visibleRef = React.useRef(visible);
  visibleRef.current = visible;
  /** What the toast says about `call`: which action it is, in the action's own words, and what was pressed for it. */
  const told = (call: SchemaOperationCall) => ({
    label: oneLine(call.confirm ?? call.summary, SUMMARY_LENGTH),
    words: {
      saving: call.saving && oneLine(call.saving, TOAST_LENGTH),
      saved: call.saved && oneLine(call.saved, TOAST_LENGTH),
      notSaved: call.not_saved && oneLine(call.not_saved, TOAST_LENGTH),
    },
    by: gesture.control.current,
  });
  /**
   * "Not saved" with a Retry that tries `again`. The view that asked goes on waiting: it hears how the retry ends, or
   * `error` once nothing offers one any more (the toast is closed, another save takes its place, the view goes).
   */
  const offerRetry = (about: ReturnType<typeof told>, error: unknown, again: () => Promise<unknown>) =>
    new Promise<unknown>((resolve, reject) => {
      if (!here.current) return reject(error);
      settleOpen();
      const end = () => reject(error);
      giveUp.current = end;
      setSaving({
        ...about,
        stage: "failed",
        error: error instanceof Error ? error.message : String(error),
        retry: () => {
          if (giveUp.current !== end) return; // pressed twice, or no longer the one on offer
          giveUp.current = null;
          again().then(resolve, reject);
        },
      });
    });
  /**
   * What the person just let save on click, until the server's own list says so: their next press may come sooner. The
   * press reads the ref, which is never behind; the state draws the view again, for what it says about a press.
   */
  const [chosen, setChosen] = React.useState<ReadonlySet<string>>(() => new Set());
  const chosenNow = React.useRef(chosen);
  const choose = (operation: string, saves: boolean) => {
    const next = new Set(chosenNow.current);
    if (saves) next.add(operation);
    else next.delete(operation);
    chosenNow.current = next;
    setChosen(next);
  };
  const { actions } = entry;
  const pressDoes = React.useCallback(
    (name: string): PressAnswer | undefined => {
      const effect = actions?.[name];
      if (effect?.kind !== "operation" || !effect.call || effect.call.read_only) return undefined;
      return savesOnPress(effect.call, chosen) ? "saves" : "asks";
    },
    [actions, chosen],
  );
  /**
   * Run a write without the dialog: the server allowed it and a real press in this view asked for it now. One click
   * save at a time across all views; Retry waits its turn too, and never runs while the dialog asks or runs a write.
   */
  const save = async (call: SchemaOperationCall, about = told(call)): Promise<unknown> => {
    const again = () => save(call, about);
    if (!holdClickSave()) return offerRetry(about, new Error(CLICK_SAVE_BUSY), again);
    settleOpen(); // the toast is this save's now
    setSaving({ ...about, stage: "saving" });
    let failure: unknown;
    try {
      const result = await runOnClick(call);
      setSaving({ ...about, stage: "saved" });
      void queries.invalidateQueries({ queryKey: keys["view-data"].of(entry.id) });
      void queries.invalidateQueries({ queryKey: keys.ui.waiting }); // the save may have settled something waiting
      return result;
    } catch (error) {
      failure = error;
    } finally {
      releaseClickSave();
    }
    return offerRetry(about, failure, again);
  };
  /**
   * Save on the click when the server allows it and one press asked for this one write; else ask in the dialog. Only
   * an action that may save on click (the server names it) gets the plain dialog with the command folded; every other
   * write asks as it always did. Once the person keeps "Save on click from now on", that action saves on click. While
   * the dialog asks or runs another write, a click action says so in the toast: the dialog can't take it either.
   */
  const start = async (call: SchemaOperationCall, pressed: boolean): Promise<unknown> => {
    const saves = savesOnPress(call, chosenNow.current);
    if (saves && pressed && clickSaveFree()) return save(call);
    if (saves && writeRunning()) return offerRetry(told(call), new Error(CLICK_SAVE_BUSY), () => start(call, pressed));
    if (!call.consent_operation) return confirmOperation(call);
    // A copy: the mark and the person's choice belong to this question, not to the call the server listed.
    const shown = plainCall({ ...call });
    const result = await confirmOperation(shown);
    if (shown.consent === "offer" && saveOnClickChosen(shown) && shown.consent_plugin && shown.consent_operation) {
      const operation = shown.consent_operation;
      choose(operation, true);
      void unwrap(
        api.POST("/system/ui/save-on-click", { body: { plugin: shown.consent_plugin, state: "on", operation } }),
      )
        .then(() => queries.invalidateQueries({ queryKey: keys.ui.all }))
        .catch(() => undefined) // not kept: the next press asks again
        // After the new list has reached the view, or its words would turn to asking and back in between.
        .finally(() => notifyManager.schedule(() => choose(operation, false)));
    }
    return result;
  };
  const ask = async (call: SchemaOperationCall): Promise<unknown> => {
    const result = await start(call, gesture.take(visibleRef.current));
    if (isSetup(entry) && !call.read_only) {
      await Promise.all([
        queries.invalidateQueries({ queryKey: keys.system.config.show }),
        queries.invalidateQueries({ queryKey: keys.suggest.ready }),
      ]);
    }
    return result;
  };
  const Component = component.data;
  // One failed refresh never takes the page away: it stays with its last data, says since when, and asks again at the
  // next refresh. Only a view that never had any data shows its fallback, or one whose sign-in is refused.
  const { shown, since } = standing(data);
  // A background view draws nothing, so neither its loading nor its failure may take room beside the page.
  const drawsNothing = entry.slot === "background";
  if (entry.problem || component.error || (data.error && !shown))
    return drawsNothing ? null : (
      <ViewPlaceholder
        failed
        message={entry.problem ?? entry.fallback}
        onRetry={
          entry.problem
            ? undefined
            : () => {
                if (component.error) void component.refetch();
                if (data.error) void data.refetch();
              }
        }
      />
    );
  // The fallback says the view cannot be shown, so it is not said while the view is still loading.
  if (!Component)
    return drawsNothing ? null : <ViewPlaceholder title={entry.title} onRetry={() => void component.refetch()} />;
  return (
    <ViewBoundary key={entry.bundle} fallback={drawsNothing ? "" : entry.fallback}>
      {since !== null && ["page", "panel", "settings"].includes(entry.slot) && <NotFresh since={since} />}
      {/* Only the person's own press of a control in the view counts as asking for one write (ADR 0186). */}
      <div className="contents" {...gesture.handlers}>
        <Component
          data={data.data}
          loading={data.isLoading}
          visible={visible}
          onClose={onClose}
          flowing={flowing}
          compact={compact}
          run={(name, options) => {
            const effect = entry.actions?.[name];
            if (effect?.kind === "operation" && effect.call?.consent_operation)
              void ask(withSummary(effect.call, options)).catch(() => undefined);
            else if (effect?.kind === "operation" && effect.call) {
              // A write that asks as it always did still uses up the press: one press is one write.
              if (!effect.call.read_only) gesture.take(false);
              effects.run({ ...effect, call: withSummary(effect.call, options) });
            } else if (effect) effects.run(effect);
          }}
          submit={async (name, values, options) => {
            const result = await ask(formCall(entry.actions?.[name], values, options));
            void queries.invalidateQueries({ queryKey: ["view-data", entry.id] });
            return result;
          }}
          pressDoes={pressDoes}
        />
      </div>
      {/* A sidebar entry is a line or two: a mark over it would cover it, so its line stands below. */}
      {since !== null && entry.slot === "sidebar" && !compact && (
        <p role="status" className="px-2.5 text-xs text-muted-foreground">
          {t("view.notFresh", { time: clock(since, null) })}
        </p>
      )}
      {effects.dialog}
      <SaveToast saving={saving} onClose={closeToast} />
    </ViewBoundary>
  );
}

/** A connector's own setup form is shown before its diagnostics. */
const isSetup = (entry: ViewEntry) =>
  entry.slot === "settings" &&
  !!entry.section &&
  entry.section === entry.module &&
  entry.id === `${entry.section}:setup`;

/** Built-in and external modules request the same slots. */
export function ViewSlot({
  slot,
  section,
  setup,
  compact = false,
}: {
  slot: ViewEntry["slot"];
  section?: string;
  setup?: boolean;
  compact?: boolean;
}) {
  const views = useViews();
  return (
    <>
      {(views.data ?? [])
        .filter((entry) => entry.slot === slot && (!section || entry.section === section))
        .filter((entry) => setup === undefined || isSetup(entry) === setup)
        .map((entry) => (
          <InstalledView key={entry.id} entry={entry} compact={compact} onClose={() => undefined} />
        ))}
    </>
  );
}

/** Routes come from active declarations; absent providers never leave an executable page. */
export function InstalledPage() {
  const views = useViews();
  const location = useLocation();
  const entry = views.data?.find((view) => view.slot === "page" && view.route === location.pathname);
  if (!entry) return views.isLoading ? <ViewPlaceholder onRetry={() => void views.refetch()} /> : <NotFound />;
  return <InstalledView entry={entry} onClose={() => window.history.back()} flowing />;
}
