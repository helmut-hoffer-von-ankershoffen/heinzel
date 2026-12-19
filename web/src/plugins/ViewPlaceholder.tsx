import * as React from "react";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { t } from "@/i18n";

/** After this long a view that is still opening says so and offers Retry. */
export const STILL_OPENING_MS = 8000;

function useCalm(): boolean {
  const query = "(prefers-reduced-motion: reduce)";
  const [calm, setCalm] = React.useState(() => window.matchMedia?.(query).matches ?? false);
  React.useEffect(() => {
    const media = window.matchMedia?.(query);
    if (!media) return;
    const update = () => setCalm(media.matches);
    update();
    media.addEventListener?.("change", update);
    return () => media.removeEventListener?.("change", update);
  }, []);
  return calm;
}

/**
 * One placeholder for a plugin view that is not there yet: a padded, container-wide thin progress bar with
 * "Opening <title>…", a still-opening line with Retry after a while, and a friendly card with Retry on failure.
 */
export function ViewPlaceholder({
  title,
  failed = false,
  message,
  onRetry,
}: {
  /** The name shown in "Opening …"; omitted for the page that waits for the list of views. */
  title?: string;
  failed?: boolean;
  /** What the failure card says; defaults to the generic sentence. */
  message?: string;
  onRetry?: () => void;
}) {
  const calm = useCalm();
  const [slow, setSlow] = React.useState(false);
  React.useEffect(() => {
    if (failed) return;
    setSlow(false);
    const timer = window.setTimeout(() => setSlow(true), STILL_OPENING_MS);
    return () => window.clearTimeout(timer);
  }, [failed]);
  const retry = onRetry && (
    <Button type="button" variant="outline" size="sm" onClick={onRetry}>
      {t("view.retry")}
    </Button>
  );
  if (failed)
    return (
      <div className="mx-auto w-full max-w-3xl p-4 sm:p-6" data-testid="view-placeholder">
        <Card role="alert" className="flex flex-col items-start gap-3 text-sm">
          <p className="font-medium text-foreground">{t("view.failed.title")}</p>
          <p className="text-muted-foreground">{message || t("view.failed.body")}</p>
          {retry}
        </Card>
      </div>
    );
  return (
    <div
      role="status"
      data-testid="view-placeholder"
      data-motion={calm ? "still" : "moving"}
      className="mx-auto flex w-full max-w-3xl flex-col gap-3 p-4 text-sm text-muted-foreground sm:p-6"
    >
      <p>{title ? t("view.opening", { title }) : t("view.openingPage")}</p>
      <div className="h-1 w-full overflow-hidden rounded-full bg-muted" aria-hidden="true">
        <div
          data-testid="view-progress"
          className={
            calm ? "h-full w-1/3 rounded-full bg-primary" : "hz-view-progress h-full w-1/3 rounded-full bg-primary"
          }
        />
      </div>
      {slow && (
        <div className="flex flex-wrap items-center gap-3">
          <p>{t("view.stillOpening")}</p>
          {retry}
        </div>
      )}
    </div>
  );
}
