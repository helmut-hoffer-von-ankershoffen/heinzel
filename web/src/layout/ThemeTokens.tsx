// Applies the selected theme (ADR 0044) as CSS custom properties on <html>, for light or dark as the page shows.
// The default theme sets nothing: index.css is its source, so the app looks right before the list arrives. Any other is
// drawn from what this browser kept of it (keptTheme.ts) until hz has answered; what the answer changes fades in.
// Its variant (ADR 0060) follows the signals; a change of variant fades over 1.5 s (`.theme-shift` in index.css), never
// on the first paint or a switch of mode, and not at all with reduced motion.
import { useEffect, useMemo, useRef, useState } from "react";
import type { SchemaThemeView } from "@/api/client";
import { useThemeSignals, useThemes } from "@/api/queries";
import { remember, themeSnapshot } from "@/splash/snapshot";
import { splash, unreachableError } from "@/splash/store";
import { keepTheme, readKeptTheme } from "./keptTheme";
import { backdropCss, coloursOf, type Signals, variantOf } from "./variants";

const DEFAULT = "default";

/** Whether the page shows dark mode now (`.dark` on <html>), following every switch. */
export function useDark(): boolean {
  const [dark, setDark] = useState(() => document.documentElement.classList.contains("dark"));
  useEffect(() => {
    const observer = new MutationObserver(() => setDark(document.documentElement.classList.contains("dark")));
    observer.observe(document.documentElement, { attributes: true, attributeFilter: ["class"] });
    return () => observer.disconnect();
  }, []);
  return dark;
}

/** `muted_foreground` → `--color-muted-foreground`, plus the fonts. */
export function tokens(theme: SchemaThemeView, dark: boolean, signals: Signals = {}): Record<string, string> {
  // An optional colour the theme leaves out (`main_tint`) keeps the app's default; the backdrop is no colour.
  const effective = coloursOf(theme, dark, signals);
  const colours = Object.entries(effective)
    .filter(([key, value]) => key !== "backdrop" && typeof value === "string")
    .map(([key, value]) => [`--color-${key.replaceAll("_", "-")}`, String(value)]);
  colours.push(["--theme-backdrop", backdropCss(effective.backdrop)]);
  // Type scale, density and corners (ADR 0044); a field the server doesn't send keeps the app's default.
  const extra = theme as unknown as Record<string, unknown>;
  const scale: [string, string][] = [
    ["font_size", "--text-ui"],
    ["font_size_small", "--text-ui-sm"],
    ["icon_size", "--icon"],
    ["row_height", "--row"],
    ["radius_control", "--radius-lg"],
    ["radius", "--radius-xl"],
    ["heading_weight", "--font-weight-medium"],
    ["heading_tracking", "--heading-tracking"],
    ["spacing", "--spacing"],
  ];
  const sized = scale.flatMap(([field, name]) =>
    typeof extra[field] === "string" || typeof extra[field] === "number" ? [[name, String(extra[field])]] : [],
  );
  return Object.fromEntries([...colours, ...sized, ["--font-sans", theme.font_sans], ["--font-mono", theme.font_mono]]);
}

/** The theme in effect: the one kept from the last start until the list arrived, and that very one if it is unchanged. */
export function useSelectedTheme(): SchemaThemeView | undefined {
  const { data } = useThemes();
  const [kept] = useState(readKeptTheme);
  return useMemo(() => {
    if (!data) return kept?.theme;
    const selected = data.themes.find((theme) => theme.name === data.selected);
    // The same object, so nothing is taken off and put on again: a font would blink.
    return kept && JSON.stringify(selected) === JSON.stringify(kept.theme) ? kept.theme : selected;
  }, [data, kept]);
}

/** The signals now, as the variants read them; the ones kept from the last start until hz has told them. */
export function useSignals(): Signals {
  const { data } = useThemeSignals();
  const [kept] = useState(readKeptTheme);
  return data ? { daypart: data.daypart, weather: data.weather } : (kept?.signals ?? {});
}

const SHIFT = "theme-shift";
const SHIFT_MS = 2000;

export function ThemeTokens() {
  const themes = useThemes();
  const dark = useDark();
  const signals = useSignals();
  const [kept] = useState(readKeptTheme);
  const known = useThemeSignals().data !== undefined || kept !== null;
  const selected = useSelectedTheme();
  const answered = themes.data !== undefined;
  // Until the signals first arrive there is no variant to fade from: the first one applies at once.
  const variant = selected && known ? `${selected.name}:${variantOf(selected, signals)}` : "";
  const shown = useRef({ selected, variant, answered });
  // A new variant of the same theme fades in, and so does what hz answers differently from the theme kept for this
  // start: somebody may be reading by then. A theme or mode the person picks switches at once.
  useEffect(() => {
    const before = shown.current;
    shown.current = { selected, variant, answered };
    const corrected = before.selected !== undefined && before.selected !== selected && !before.answered && answered;
    const shifted = before.variant !== variant && before.variant.split(":")[0] === variant.split(":")[0];
    if (!corrected && !(before.variant && shifted)) return;
    const html = document.documentElement;
    html.classList.add(SHIFT);
    const timer = window.setTimeout(() => html.classList.remove(SHIFT), SHIFT_MS);
    return () => {
      window.clearTimeout(timer);
      html.classList.remove(SHIFT);
    };
  }, [selected, variant, answered]);
  const { daypart, weather } = signals;
  useEffect(() => {
    const root = document.documentElement;
    if (!selected || selected.name === DEFAULT) return;
    const applied = tokens(selected, dark, { daypart, weather });
    root.toggleAttribute("data-paper-theme", selected.name === "paper" && selected.module === null);
    for (const [name, value] of Object.entries(applied)) root.style.setProperty(name, value);
    // Fonts the theme ships, served by hz from the plugin (same origin, as the CSP wants).
    const fonts = (
      (selected as unknown as { fonts?: { family: string; url: string; weight?: string; style?: string }[] }).fonts ??
      []
    ).map(
      (font) =>
        new FontFace(font.family, `url(${font.url})`, { weight: font.weight ?? "400", style: font.style ?? "normal" }),
    );
    for (const font of fonts) {
      document.fonts.add(font);
      void font.load().catch(() => undefined);
    }
    return () => {
      root.removeAttribute("data-paper-theme");
      for (const name of Object.keys(applied)) root.style.removeProperty(name);
      for (const font of fonts) document.fonts.delete(font);
    };
  }, [selected, dark, daypart, weather]);
  // Applied (or nothing to apply): the splash may go, and the next start paints this theme before React loads.
  // A list hz couldn't be reached for isn't settled: the splash waits for hz, then for the list read again.
  // The theme kept from the last start is on the page already, whatever hz will answer.
  const settled = kept !== null || themes.isSuccess || (themes.isError && !unreachableError(themes.error));
  useEffect(() => {
    if (themes.isSuccess) {
      remember(themeSnapshot(selected));
      keepTheme(selected && { theme: selected, signals: { daypart, weather } });
    }
    if (settled) splash.send({ type: "themed" });
  }, [settled, themes.isSuccess, selected, daypart, weather]);
  return null;
}
