// Settings, MCP, the app's own MCP server (ADR 0175): the Heinzel app's native controller is its one owner. This page
// names only start, check or stop; Start and Stop are confirmed first. A receipt never claims processes the server
// started itself were stopped.
import { Play, RefreshCw, Square, X } from "lucide-react";
import { useRef, useState } from "react";
import { createPortal } from "react-dom";
import { type OwnedAnswer, useAskOwnedMcp, useOwnedMcp } from "@/api/mcp";
import { PaneAction, PaneActions } from "@/components/PaneActions";
import { t } from "@/i18n";
import { useOverlayTarget } from "@/lib/overlayTarget";
import { usePaneFocus } from "@/lib/paneFocus";

type Confirmed = "start" | "stop";

const REASONS = {
  failed: "mcp.ownedFailed",
  busy: "mcp.ownedBusy",
  "not-running": "mcp.ownedNotRunning",
  invalid: "mcp.ownedFailed",
} as const;

function said(answer: OwnedAnswer): string {
  const receipt = answer.receipt;
  if (receipt && receipt.state === "ready")
    return t("mcp.ownedReady", { endpoint: receipt.endpoint, tools: receipt.tools });
  if (receipt && receipt.state === "stopped") return t("mcp.ownedStopped");
  if (answer.state === "unavailable") return t("mcp.ownedUnavailable");
  if (answer.state === "refused" && answer.reason) return t(REASONS[answer.reason]);
  return t("mcp.ownedUnverified");
}

function ConfirmDialog({
  action,
  busy,
  onCancel,
  onConfirm,
}: Readonly<{ action: Confirmed; busy: boolean; onCancel: () => void; onConfirm: () => void }>) {
  const overlayTarget = useOverlayTarget();
  const box = useRef<HTMLDivElement>(null);
  usePaneFocus({ open: true, pane: box, onClose: onCancel });
  const start = action === "start";
  return createPortal(
    <div
      ref={box}
      role="alertdialog"
      aria-modal="true"
      aria-labelledby="owned-mcp-confirm"
      className="confirmation-dialog fixed z-(--layer-modal) max-h-[calc(var(--hz-viewport-height,100dvh)-2rem)] w-[min(32rem,calc(var(--hz-viewport-width,100vw)-2rem))] overflow-y-auto rounded-xl border border-border bg-popover p-4 text-sm shadow-xl"
    >
      <p id="owned-mcp-confirm" className="font-medium">
        {t(start ? "mcp.ownedConfirmStart" : "mcp.ownedConfirmStop")}
      </p>
      <p className="mt-1 text-muted-foreground">
        {t(start ? "mcp.ownedConfirmStartHint" : "mcp.ownedConfirmStopHint")}
      </p>
      <PaneActions align="end" words="all">
        <PaneAction key="cancel" icon={X} autoFocus onClick={onCancel}>
          {t("mcp.cancel")}
        </PaneAction>
        <PaneAction key="go" icon={start ? Play : Square} primary disabled={busy} onClick={onConfirm}>
          {t(start ? "mcp.ownedStart" : "mcp.ownedStop")}
        </PaneAction>
      </PaneActions>
    </div>,
    overlayTarget(),
  );
}

export function McpOwned() {
  const owned = useOwnedMcp();
  const ask = useAskOwnedMcp();
  const [confirming, setConfirming] = useState<Confirmed | null>(null);
  const answer = owned.data;
  if (!answer) return null;
  const busy = ask.isPending || owned.isFetching;
  const unverifiedDescendants = answer.receipt?.descendants === "unverified";
  return (
    <section aria-labelledby="mcp-owned" className="space-y-2">
      <h4 id="mcp-owned" className="font-medium">
        {t("mcp.owned")}
      </h4>
      <p className="text-muted-foreground">{t("mcp.ownedHint")}</p>
      <p aria-live="polite">{said(answer)}</p>
      {unverifiedDescendants && <p className="text-muted-foreground">{t("mcp.ownedDescendants")}</p>}
      {ask.error && (
        <p role="alert" className="text-warn">
          {ask.error.message}
        </p>
      )}
      <PaneActions words="all">
        <PaneAction key="start" icon={Play} disabled={busy} onClick={() => setConfirming("start")}>
          {t("mcp.ownedStart")}
        </PaneAction>
        <PaneAction key="check" icon={RefreshCw} disabled={busy} onClick={() => ask.mutate("check")}>
          {t("mcp.ownedCheck")}
        </PaneAction>
        <PaneAction key="stop" icon={Square} disabled={busy} onClick={() => setConfirming("stop")}>
          {t("mcp.ownedStop")}
        </PaneAction>
      </PaneActions>
      {confirming && (
        <ConfirmDialog
          action={confirming}
          busy={ask.isPending}
          onCancel={() => setConfirming(null)}
          onConfirm={() => {
            ask.mutate(confirming, { onSettled: () => setConfirming(null) });
          }}
        />
      )}
    </section>
  );
}
