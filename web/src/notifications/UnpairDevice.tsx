// Unpairing this browser removes everything of it on the host: its session, what it has open, its push notices and the
// access tokens for agents made on it. So it asks first, and the question names those tokens.
import { Unlink, X } from "lucide-react";
import { useId, useRef, useState } from "react";
import { type DeviceHoldings, deviceHoldings, forgetDevice, NotUnpaired } from "@/api/device";
import { PaneAction, PaneActions } from "@/components/PaneActions";
import { Button } from "@/components/ui/button";
import { t } from "@/i18n";
import { usePaneFocus } from "@/lib/paneFocus";

const list = new Intl.ListFormat("en");
const names = (tokens: DeviceHoldings["tokens"]) =>
  list.format(tokens.map((token) => `${token.actor} (${token.scope})`));

export function UnpairDevice({ onUnpaired }: Readonly<{ onUnpaired: () => void }>) {
  const [asking, setAsking] = useState<{ holds: DeviceHoldings | null }>();
  const [busy, setBusy] = useState(false);
  const [failed, setFailed] = useState<string>();
  const titleId = useId();
  const ask = async () => {
    setBusy(true);
    setAsking({ holds: await deviceHoldings() });
    setBusy(false);
  };
  const unpair = async () => {
    setBusy(true);
    setFailed(undefined);
    try {
      await forgetDevice();
      onUnpaired();
    } catch (cause) {
      setFailed((cause instanceof NotUnpaired && cause.message) || t("device.askFailed"));
    } finally {
      setBusy(false);
    }
  };
  const question = useRef<HTMLDivElement>(null);
  usePaneFocus({ open: asking !== undefined, pane: question, onClose: () => !busy && setAsking(undefined) });
  if (!asking) {
    return (
      <div className="flex flex-wrap items-center gap-2 text-xs text-muted-foreground">
        <span>{t("device.paired")}</span>
        <Button variant="ghost" size="sm" disabled={busy} onClick={() => void ask()} title={t("device.forgetHint")}>
          {t("device.forget")}
        </Button>
      </div>
    );
  }
  const { holds } = asking;
  const made = holds?.tokens ?? [];
  const unknown = holds?.unknown ?? [];
  return (
    <div
      ref={question}
      role="alertdialog"
      aria-modal="false"
      aria-labelledby={titleId}
      className="flex flex-col gap-2 rounded-md border border-border p-3 text-sm"
    >
      <p id={titleId} className="font-medium">
        {t("device.ask")}
      </p>
      <p className="text-muted-foreground">{t("device.askBody")}</p>
      {holds?.shared && <p>{t("device.askShared")}</p>}
      {made.length > 0 && (
        <p>
          {t(made.length === 1 ? "device.askToken" : "device.askTokens", { count: made.length, names: names(made) })}
        </p>
      )}
      {unknown.length > 0 && (
        <p>
          {t(unknown.length === 1 ? "device.askUnknown" : "device.askUnknowns", {
            count: unknown.length,
            names: names(unknown),
          })}
        </p>
      )}
      {holds === null && <p>{t("device.askUnsure")}</p>}
      {failed && (
        <p role="alert" className="text-destructive">
          {failed}
        </p>
      )}
      <PaneActions align="end" words="all">
        <PaneAction key="keep" icon={X} disabled={busy} autoFocus onClick={() => setAsking(undefined)}>
          {t("device.askKeep")}
        </PaneAction>
        <PaneAction key="unpair" icon={Unlink} primary destructive disabled={busy} onClick={() => void unpair()}>
          {t("device.forget")}
        </PaneAction>
      </PaneActions>
    </div>
  );
}
