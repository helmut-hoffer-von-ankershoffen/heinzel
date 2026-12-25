// One short notice when the suggestion is in the tracker: its key, and a way to it when the tracker names a web address.
import { Check, ExternalLink, ListChecks, X } from "lucide-react";
import { useEffect, useState } from "react";
import { createPortal } from "react-dom";
import { PaneAction, PaneActions } from "@/components/PaneActions";
import { t } from "@/i18n";
import { useTopLayer } from "./layer";
import { shownOnTop } from "./onTop";
import { type Sent as SentIssue, setPoint } from "./store";
import { wayTo } from "./way";

const SHOWN_MS = 12_000;

export function Sent({ issue }: Readonly<{ issue: SentIssue }>) {
  const [held, setHeld] = useState(false);
  const layer = useTopLayer();
  useEffect(() => {
    if (held) return;
    const timer = window.setTimeout(() => setPoint({ sent: null }), SHOWN_MS);
    return () => window.clearTimeout(timer);
  }, [held]);
  const way = wayTo(issue.url);
  return createPortal(
    // biome-ignore lint/a11y/noStaticElementInteractions: reading it only stops its clock; there is nothing to press here
    <div
      ref={shownOnTop}
      data-point="sent"
      onPointerEnter={() => setHeld(true)}
      onPointerLeave={() => setHeld(false)}
      onFocus={() => setHeld(true)}
      onBlur={() => setHeld(false)}
      className="fixed top-auto right-auto bottom-[calc(4.75rem+var(--hz-viewport-safe-bottom,0px))] left-1/2 z-(--layer-popover) m-0 flex w-max max-w-[calc(var(--hz-viewport-width,100vw)-2rem)] -translate-x-1/2 flex-wrap items-center gap-2 rounded-xl border border-border bg-popover p-1.5 pl-3 text-sm text-foreground shadow-xl"
    >
      <Check aria-hidden className="size-4 shrink-0 text-ok" />
      <span role="status" className="min-w-0 flex-1 basis-56 break-words">
        {issue.picture === "missing"
          ? t("point.sent.bare", { key: issue.key, problem: issue.problem ?? "" })
          : t(issue.followed ? "point.sent" : "point.sent.unfollowed", { key: issue.key })}
      </span>
      <PaneActions words="all" align="end" className="mt-0 ml-auto shrink-0 border-t-0 p-0">
        {way && (
          <PaneAction key="open" icon={ExternalLink} {...way}>
            {t("point.sent.open")}
          </PaneAction>
        )}
        {issue.followed && (
          <PaneAction key="list" icon={ListChecks} to="?panel=suggestions" onClick={() => setPoint({ sent: null })}>
            {t("point.list")}
          </PaneAction>
        )}
      </PaneActions>
      <PaneAction icon={X} ghost className="shrink-0 pointer-coarse:size-11" onClick={() => setPoint({ sent: null })}>
        {t("point.dismiss")}
      </PaneAction>
    </div>,
    layer,
  );
}
