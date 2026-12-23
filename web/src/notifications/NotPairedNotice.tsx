// One line at the top of the workspace when the host would not pair this page (100 devices, or its list can't be
// saved): the page works, but its sign-in ends after an hour. Without it the sign-in page would come unannounced.
import { usePairingRefused } from "@/api/device";
import { t } from "@/i18n";

export function NotPairedNotice() {
  const reason = usePairingRefused();
  if (reason === null) return null;
  return (
    <p role="status" className="shrink-0 border-b border-border bg-card px-3 py-2 text-sm break-words">
      {reason ? t("device.notPairedWhy", { reason }) : t("device.notPaired")}
    </p>
  );
}
