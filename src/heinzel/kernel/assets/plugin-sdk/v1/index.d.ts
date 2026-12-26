import type * as React from "react";
import type * as ReactDOM from "react-dom";
import type * as Router from "react-router";

/** Host data is the validated result of the declaration's read-only source operation. */
export interface ViewProps<T = unknown> {
  data: T | undefined;
  loading: boolean;
  visible: boolean;
  compact: boolean;
  flowing: boolean;
  onClose(): void;
  /**
   * Runs only an action declared by this view, through the host's ordinary confirmation gate. A write its operation
   * declares `consent="click"` saves on the person's own click instead, when the host allows it (`save-on-click`).
   */
  run(name: string, options?: RunOptions): void;
  /**
   * Sends what the person typed or chose to a declared action's inputs. The host asks first, or, for a write declared
   * `consent="click"`, saves on the person's click with a toast; settles with the result, rejects when cancelled or
   * failed. Older hosts: check `"confirm-summary"` before passing `options`.
   */
  submit(name: string, values: Record<string, FormValue>, options?: RunOptions): Promise<unknown>;
  /**
   * What the person's press does now for a write this view declares, with `run` or `submit` alike, so the view can word
   * its button: `saves` at once, or `asks` in the confirmation first. Undefined for any other name. Call it while you
   * draw: the host draws the view again when the answer changes. It is no consent: the host decides anew at the press.
   * Absent on older hosts (`press-answer`): `pressDoes?.("save") === "asks"`.
   */
  pressDoes?(name: string): PressAnswer | undefined;
}
export type PressAnswer = "saves" | "asks";
export type FormValue = string | number | boolean;
/** `summary`: one plain line under the confirmation's headline, e.g. "Save 10 verdicts: 7 approved, 3 rejected". */
export interface RunOptions {
  summary?: string;
}
/**
 * What this host's SDK can do beyond the first ABI 1 release; check before relying on it, e.g.
 * `sdk.features?.includes("save-on-click")`. Known: `form-long-values`, `settings-diagnostics`, `open-link`,
 * `confirm-summary`, `save-on-click` (a write declared `consent="click"` saves on a genuine click, ADR 0186),
 * `save-retry` (`submit` settles as the toast's Retry ends), `key-press` (the key a button names in
 * `aria-keyshortcuts` counts as its press), `press-answer` (`pressDoes` says whether a press saves or asks),
 * `about-numbers` (`AboutNumbers`, the small (i) that says where the numbers of a chart or table come from).
 */
export type Feature =
  | "form-long-values"
  | "settings-diagnostics"
  | "open-link"
  | "confirm-summary"
  | "save-on-click"
  | "save-retry"
  | "key-press"
  | "press-answer"
  | "about-numbers";
/**
 * Where numbers come from, for `AboutNumbers`: at least one line, each one short sentence (100 characters) of plain
 * text that is understood alone. `read_at` is an ISO time with its offset.
 */
export interface About {
  where?: string | null;
  what?: string | null;
  how?: string | null;
  missing?: string | null;
  read_at?: string | null;
}
export interface PluginSDK {
  abi: 1;
  /** Absent on the oldest hosts: treat a missing list as empty. */
  features?: readonly (Feature | (string & {}))[];
  /** Opens an http(s) link in the app's built-in browser, else a new tab (`open-link`). */
  openLink?: (url: string) => void;
  /**
   * Lets the person point at something in Heinzel and suggest a change, as the footer's button does. Call it in a click;
   * at any other time it does nothing. Undefined while that is not offered, and on older hosts: hide your button then.
   */
  readonly startPointing?: () => void;
  React: typeof React;
  ReactDOM: typeof ReactDOM;
  router: typeof Router;
  Button: React.ComponentType<React.ButtonHTMLAttributes<HTMLButtonElement> & {
    variant?: "default" | "secondary" | "ghost" | "outline" | "destructive" | "link";
    size?: "default" | "sm" | "lg" | "icon" | "icon-sm";
  }>;
  SettingsShortcut: React.ComponentType<{
    section: string; label: string; onClick?: () => void; className?: string;
  }>;
  /** The one action row under a divider: the first action shows its words, the rest are icons (design: "Actions"). */
  PaneActions: React.ComponentType<{
    children?: React.ReactNode; className?: string; align?: "start" | "end"; words?: "lead" | "all";
  }>;
  /** One action: `icon` is required, `children` are its words (shown on the lead, else its name and tooltip). */
  PaneAction: React.ComponentType<Omit<React.ButtonHTMLAttributes<HTMLButtonElement>, "children"> & {
    icon: React.ComponentType<{ "aria-hidden"?: boolean | "true"; className?: string }>;
    children: string; primary?: boolean; destructive?: boolean; ghost?: boolean; to?: string; href?: string;
  }>;
  /** A title row with at most three ghost `PaneAction`s acting on the container itself. */
  PaneTitle: React.ComponentType<{ children: React.ReactNode; chrome?: React.ReactNode }>;
  /**
   * The small (i) for a chart or table a view draws itself (`about-numbers`): put it right after its title, at the end
   * of the line, e.g. as the `chrome` of `PaneTitle`. It draws nothing without a line. Undefined on older hosts.
   */
  AboutNumbers?: React.ComponentType<{ about: About | null | undefined; className?: string }>;
}
export type ViewFactory<T = unknown> = (sdk: PluginSDK) => React.ComponentType<ViewProps<T>>;
