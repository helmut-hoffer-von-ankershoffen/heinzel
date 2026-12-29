// The small models on this Mac, in Settings, AI access (ADR 0235): which one works now and why, how to switch Apple's
// on, and the small open one with its size and one press to download, try again or remove it. Every sentence about how
// it stands is the server's; nothing is ever downloaded without that press.
import { Download, ExternalLink, RotateCcw, Trash2, X } from "lucide-react";
import { useState } from "react";
import type { SchemaLocalModelNow } from "@/api/client";
import { useFetchModel, useOnThisMac, useRemoveModel } from "@/api/queries";
import { PaneAction, PaneActions } from "@/components/PaneActions";
import { Progress } from "@/components/Progress";
import { t } from "@/i18n";

/** Bytes as Finder says them: 2.1 GB, 310 MB. */
export const sizeOf = (bytes: number) =>
  bytes >= 1e9 ? `${(bytes / 1e9).toFixed(1)} GB` : `${Math.round(bytes / 1e6)} MB`;

/** About how long, never to the second: it is a guess. */
export function leftOf(seconds: number) {
  if (seconds < 60) return t("onThisMac.leftSoon");
  const minutes = Math.round(seconds / 60);
  return minutes === 1 ? t("onThisMac.leftMinute") : t("onThisMac.leftMinutes", { minutes });
}

function OpenModel({ model, on }: Readonly<{ model: SchemaLocalModelNow; on: boolean }>) {
  const [asks, setAsks] = useState<"metered" | "remove" | null>(null);
  const fetch = useFetchModel();
  const remove = useRemoveModel();
  const busy = fetch.isPending || remove.isPending;
  const { stage } = model;
  const underWay = stage === "fetching" || stage === "waiting" || stage === "checking";
  const far = t("onThisMac.far", { got: sizeOf(model.got), size: sizeOf(model.size) });
  const left = stage === "fetching" && model.seconds_left != null ? leftOf(model.seconds_left) : "";
  const failed = fetch.error ?? remove.error;
  const get = (metered: boolean) => {
    if (model.metered && !metered) return setAsks("metered");
    setAsks(null);
    fetch.mutate(metered);
  };
  return (
    <section aria-label={model.title} className="mt-3 space-y-2 rounded-xl border border-border bg-card p-3 text-sm">
      <h4 className="font-medium">{model.title}</h4>
      <p>{model.good_for}</p>
      <p className="text-ui-sm text-muted-foreground">
        {model.model}
        {" · "}
        {sizeOf(model.size)}
        {" · "}
        {model.licence}
      </p>
      {underWay && (
        <>
          <Progress label={t("onThisMac.progress")} value={model.got} max={model.size} valueText={far} />
          <p role="status">{stage === "checking" ? t("onThisMac.checking") : [far, left].filter(Boolean).join(", ")}</p>
        </>
      )}
      {stage === "ready" && <p role="status">{t(on ? "onThisMac.ready" : "onThisMac.off")}</p>}
      {model.problem && (
        <p role={stage === "failed" ? "alert" : "status"} className={stage === "failed" ? "text-bad" : undefined}>
          {model.problem}
        </p>
      )}
      {failed && (
        <p role="alert" className="text-bad">
          {failed.message}
        </p>
      )}
      {asks && (
        <p role="alert">
          {t(asks === "metered" ? "onThisMac.asksMetered" : "onThisMac.asksRemove", {
            size: sizeOf(model.size - (asks === "metered" ? model.got : 0)),
          })}
        </p>
      )}
      {stage !== "unfit" && (
        <PaneActions align="end" words="all">
          {!asks && (
            <PaneAction key="page" icon={ExternalLink} href={model.page}>
              {t("onThisMac.page")}
            </PaneAction>
          )}
          {asks && (
            <PaneAction key="cancel" icon={X} type="button" onClick={() => setAsks(null)}>
              {t("onThisMac.cancel")}
            </PaneAction>
          )}
          {(stage === "absent" || stage === "failed" || (stage === "waiting" && model.metered)) &&
            asks !== "remove" && (
              <PaneAction
                key="get"
                icon={stage === "failed" ? RotateCcw : Download}
                primary
                type="button"
                disabled={busy}
                onClick={() => get(asks === "metered")}
              >
                {t(
                  asks === "metered" ? "onThisMac.getAnyway" : stage === "failed" ? "onThisMac.again" : "onThisMac.get",
                )}
              </PaneAction>
            )}
          {(underWay || stage === "ready" || (stage === "failed" && model.got > 0)) && asks !== "metered" && (
            <PaneAction
              key="remove"
              icon={Trash2}
              destructive
              type="button"
              disabled={busy}
              onClick={() => {
                if (stage === "ready" && asks !== "remove") return setAsks("remove");
                setAsks(null);
                remove.mutate();
              }}
            >
              {t(underWay ? "onThisMac.stop" : "onThisMac.remove")}
            </PaneAction>
          )}
        </PaneActions>
      )}
    </section>
  );
}

/** The setup's step: the small model to download, with its size and one press; nothing without one to get. */
export function OnThisMacOffer() {
  const now = useOnThisMac(true);
  return now.data?.open ? <OpenModel model={now.data.open} on={now.data.on} /> : null;
}

/** `on`: the switch as the settings show it; a change asks again. */
export function OnThisMac({ on }: Readonly<{ on: boolean }>) {
  const now = useOnThisMac(on);
  if (!now.data) return null;
  const { says, apple, open } = now.data;
  return (
    <>
      <p role="status" className="mt-1 text-sm">
        {says}
      </p>
      {apple?.says && <p className="mt-1 text-sm text-muted-foreground">{apple.says}</p>}
      {open && <OpenModel model={open} on={now.data.on} />}
    </>
  );
}
