// The one line that says that what a calendar surface shows is not fresh, and since when (`@/api/standing`).
import { TriangleAlert } from "lucide-react";
import { t } from "@/i18n";
import { clock } from "@/layout/agendaModel";
import { cn } from "@/lib/utils";

/** "Offline · as of 11:20"; nothing while it is fresh. */
export function AsOf({ since, zone, className }: { since: number | null; zone: string | null; className?: string }) {
  if (since === null) return null;
  return (
    <p role="status" className={cn("flex items-center gap-2 text-sm text-warn", className)}>
      <TriangleAlert className="size-4 shrink-0" aria-hidden="true" />
      {t("calendar.offline.asOf", { time: clock(since, zone) })}
    </p>
  );
}
