// A widget with a script of its Heinzel, shut in (ADR 0238). It is drawn by `made-frame.html`, a page of another origin
// with no net and no storage; the script itself runs in a worker behind that. What comes out of it is a height and a
// word that it broke, each checked here; nothing else it says is heard.
import { Wrench } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import { prefillDurableDraft } from "@/chat/durableDraft";
import { PaneAction, PaneActions } from "@/components/PaneActions";
import { t } from "@/i18n";
import { useOpenChat } from "@/lib/chatIntent";
import { type Made, useMadeValue } from "./queries";

export const FRAME = "/made-frame.html";
const TALLEST = 2_000;
/** On Today a taller page scrolls in its card; in the chat it stands in full. */
const ON_TODAY = 600;
/** A frame that says nothing for so long never came up. */
const SILENT_MS = 10_000;
const WHY = { slow: "made.broke.slow", much: "made.broke.much", script: "made.broke.script" } as const;
type Why = keyof typeof WHY;

export type Said = { kind: "ready" } | { kind: "height"; value: number } | { kind: "broken"; why: Why };

/** What the frame says, if it is one of the three things it may say. */
export function heard(said: unknown): Said | null {
  if (typeof said !== "object" || said === null || (said as { made?: unknown }).made !== 1) return null;
  const { kind, value, why } = said as { kind?: unknown; value?: unknown; why?: unknown };
  if (kind === "ready") return { kind };
  if (kind === "height" && typeof value === "number" && Number.isFinite(value))
    return { kind, value: Math.min(TALLEST, Math.max(0, Math.ceil(value))) };
  if (kind === "broken")
    return { kind, why: typeof why === "string" && Object.hasOwn(WHY, why) ? (why as Why) : "script" };
  return null;
}

/** The names a page's kit has for what the theme says (web/src/made-kit/kit.css), and hz's own. */
const LOOK = {
  "--ink": "--color-foreground",
  "--quiet": "--color-muted-foreground",
  "--soft": "--color-accent",
  "--line": "--color-border",
  "--accent": "--color-primary",
  "--on-accent": "--color-primary-foreground",
  "--card": "--color-card",
  "--field": "--color-input",
  "--ok": "--color-ok",
  "--warn": "--color-warn",
  "--bad": "--color-bad",
  "--ring": "--color-ring",
  "--series-1": "--color-series-1",
  "--series-2": "--color-series-2",
  "--series-3": "--color-series-3",
  "--series-4": "--color-series-4",
  "--series-5": "--color-series-5",
  "--font": "--font-sans",
  "--mono": "--font-mono",
  "--text": "--text-ui",
  "--text-small": "--text-ui-sm",
  "--round": "--radius-lg",
  "--round-big": "--radius-xl",
} as const;

/** Whether the page has a field of its own to type in: hz says outside of it where the words stay, not the page. */
export const asksForWords = ({ html, script }: { html: string; script: string }): boolean =>
  `${html}${script}`
    .split(/<input/i)
    .slice(1)
    .some((one) => !/^[^>]{0,300}type=["']?(?:checkbox|radio|range|button)/i.test(one));

/** The theme the person has chosen, for the page to be of one piece with the app. */
export function look(): Record<string, string> {
  const style = getComputedStyle(document.documentElement);
  const of = (name: string) => style.getPropertyValue(name).trim();
  return {
    ...Object.fromEntries(Object.entries(LOOK).flatMap(([name, ours]) => (of(ours) ? [[name, of(ours)]] : []))),
    scheme: document.documentElement.classList.contains("dark") ? "dark" : "light",
  };
}

type Cells = { rows: Record<string, string | number | boolean | null>[] };

/** The values by name, as the kit in the frame reads them: a yes or no is a word there. */
function plain(data: Record<string, unknown> | undefined): Record<string, unknown> | undefined {
  if (!data) return undefined;
  const words = (rows: Cells["rows"]) =>
    rows.map((row) =>
      Object.fromEntries(
        Object.entries(row).map(([name, cell]) => [name, typeof cell === "boolean" ? String(cell) : cell]),
      ),
    );
  return Object.fromEntries(
    Object.entries(data).map(([name, held]) => [
      name,
      { ...(held as object), rows: words((held as Cells).rows ?? []) },
    ]),
  );
}

export function MadePage({ made, whole = false }: { made: Made; whole?: boolean }) {
  const { artifact, saved_at, session_id, name } = made;
  const frame = useRef<HTMLIFrameElement>(null);
  const [height, setHeight] = useState(48);
  const [broken, setBroken] = useState<Why | null>(null);
  const { data } = useMadeValue(made);
  const values = useMemo(() => plain(data?.data), [data?.data]);
  const page = useRef({ html: "", script: "" });
  page.current = { html: data?.html ?? "", script: data?.script ?? "" };
  // The frame's own line to hz, which came with its first word: what hz says on it, only that very page can hear.
  const line = useRef<MessagePort | null>(null);
  const latest = useRef(values);
  latest.current = values;
  const openChat = useOpenChat();
  const place = useRef<HTMLDivElement>(null);
  const [near, setNear] = useState(typeof IntersectionObserver === "undefined");

  // A page nobody sees doesn't run: in a long chat there may be many. It is made when it comes near.
  useEffect(() => {
    if (near || !place.current) return;
    const seen = new IntersectionObserver((entries) => entries.some((each) => each.isIntersecting) && setNear(true), {
      rootMargin: "200px",
    });
    seen.observe(place.current);
    return () => seen.disconnect();
  }, [near]);

  // One frame for each version: a repaired script begins anew. It starts once its data are there.
  // biome-ignore lint/correctness/useExhaustiveDependencies: a new version is a new frame (its key), so this begins anew too
  useEffect(() => {
    if (!values || !near) return;
    const tell = (message: object) => line.current?.postMessage({ made: 1, ...message });
    // The frame's ground is see-through only while both sides are light, or both dark.
    const worn = () => {
      const said = look();
      if (frame.current) frame.current.style.colorScheme = said.scheme ?? "";
      return said;
    };
    const listen = ({ source, data: raw, ports }: MessageEvent) => {
      if (!frame.current || source !== frame.current.contentWindow) return;
      const said = heard(raw);
      if (said?.kind === "ready") {
        line.current?.close();
        line.current = ports[0] ?? null;
        tell({ kind: "start", ...page.current, data: latest.current, look: worn() });
      } else if (said?.kind === "height") setHeight(said.value);
      else if (said?.kind === "broken") setBroken(said.why);
    };
    window.addEventListener("message", listen);
    const late = window.setTimeout(() => line.current || setBroken("slow"), SILENT_MS);
    const themed = new MutationObserver(() => tell({ kind: "look", look: worn() }));
    themed.observe(document.documentElement, { attributes: true, attributeFilter: ["class", "style"] });
    return () => {
      line.current?.close();
      line.current = null;
      window.removeEventListener("message", listen);
      window.clearTimeout(late);
      themed.disconnect();
    };
  }, [saved_at, !values, near]);
  useEffect(() => {
    if (values) line.current?.postMessage({ made: 1, kind: "data", data: values });
  }, [values]);

  if (broken)
    return (
      <>
        <p className="text-sm text-muted-foreground">{t(WHY[broken])}</p>
        <PaneActions>
          <PaneAction
            icon={Wrench}
            onClick={() => {
              prefillDurableDraft(session_id, t("made.repairWords", { title: artifact.title }));
              openChat(session_id);
            }}
          >
            {t("made.repair", { name })}
          </PaneAction>
        </PaneActions>
      </>
    );
  if (!near) return <div ref={place} style={{ height }} />;
  if (!values) return <p className="text-sm text-muted-foreground">{t("state.loading")}</p>;
  return (
    <>
      {/* The edge is hz's and closed all around: what the page draws ends here, and what stands below is hz's own. */}
      <div className="overflow-hidden rounded-md border border-border">
        <iframe
          key={saved_at}
          ref={frame}
          src={FRAME}
          title={artifact.title}
          sandbox="allow-scripts"
          referrerPolicy="no-referrer"
          style={{ height: whole ? height : Math.min(height, ON_TODAY) }}
          className="block w-full border-0 bg-transparent"
        />
      </div>
      {asksForWords(page.current) && <p className="mt-2 text-xs text-muted-foreground">{t("made.typedStays")}</p>}
    </>
  );
}
