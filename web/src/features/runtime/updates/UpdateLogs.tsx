// The Logs action of a failed automatic update: the newest lines of the server's update log, read on demand
// (zeqvc). The server keeps the file in its state folder; the page only ever reads its tail.
import { useQuery } from "@tanstack/react-query";
import { ScrollText, X } from "lucide-react";
import { useRef, useState } from "react";
import { createPortal } from "react-dom";
import { keys } from "@/api/keys";
import { token } from "@/api/token";
import { PaneAction, PaneActions } from "@/components/PaneActions";
import { t } from "@/i18n";
import { useOverlayTarget } from "@/lib/overlayTarget";
import { usePaneFocus } from "@/lib/paneFocus";

async function readLog(signal?: AbortSignal): Promise<string> {
  const response = await fetch(
    new Request(new URL("/api/auto-update/log", window.location.origin), {
      cache: "no-store",
      signal,
      headers: { Authorization: `Bearer ${token() ?? ""}` },
    }),
  );
  if (!response.ok) throw new Error(t("updates.logsUnread"));
  return response.text();
}

function LogDialog({ onClose }: Readonly<{ onClose: () => void }>) {
  const overlayTarget = useOverlayTarget();
  const box = useRef<HTMLDivElement>(null);
  usePaneFocus({ open: true, pane: box, onClose });
  const log = useQuery({
    queryKey: keys.web.autoUpdateLog,
    queryFn: ({ signal }) => readLog(signal),
    gcTime: 0,
    retry: false,
  });
  return createPortal(
    <div
      ref={box}
      role="dialog"
      aria-modal="true"
      aria-labelledby="update-log-title"
      className="confirmation-dialog fixed z-(--layer-modal) max-h-[calc(var(--hz-viewport-height,100dvh)-2rem)] w-[min(40rem,calc(var(--hz-viewport-width,100vw)-2rem))] overflow-y-auto rounded-xl border border-border bg-popover p-4 text-sm shadow-xl"
    >
      <p id="update-log-title" className="font-medium">
        {t("updates.logsTitle")}
      </p>
      {log.isPending && <p role="status">{t("updates.logsLoading")}</p>}
      {log.isError && (
        <p role="alert" className="mt-1 text-bad">
          {t("updates.logsUnread")}
        </p>
      )}
      {log.isSuccess &&
        (log.data.trim() ? (
          <pre className="mt-2 max-h-[60vh] overflow-auto whitespace-pre-wrap break-all rounded-md bg-muted p-2 text-xs">
            {log.data}
          </pre>
        ) : (
          <p className="mt-1 text-muted-foreground">{t("updates.logsEmpty")}</p>
        ))}
      <PaneActions align="end" words="all">
        <PaneAction key="close" icon={X} autoFocus onClick={onClose}>
          {t("op.close")}
        </PaneAction>
      </PaneActions>
    </div>,
    overlayTarget(),
  );
}

export function UpdateLogs() {
  const [open, setOpen] = useState(false);
  return (
    // A list row's own action (design/README.md, "Actions"): it belongs to the failure line it sits under.
    <div className="mt-1" data-row-actions="">
      <PaneAction icon={ScrollText} onClick={() => setOpen(true)}>
        {t("updates.logs")}
      </PaneAction>
      {open && <LogDialog onClose={() => setOpen(false)} />}
    </div>
  );
}
