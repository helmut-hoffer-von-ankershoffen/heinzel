// Whether this device says where it is, and the presses that begin and end it (ADR 0251): the same behind the plus of
// a chat and in Settings, so that both always show and do the same.
import { useState } from "react";
import type { SchemaPlacesView } from "@/api/client";
import { useChangePlaces } from "@/api/queries";
import { t } from "@/i18n";
import { appPlace, inAnApp, switchedOff } from "./device";
import { tellWhere, type Word } from "./where";

/** What stands there once the system or the address said no; nothing while all is well. */
function refusal(word: Word | null): string | null {
  if (word === "denied") return t(inAnApp() ? "places.deniedApp" : "places.deniedBrowser");
  if (word === "insecure") return t("places.insecure");
  return word === "unknown" ? t("places.unknown") : null;
}

export function useSharing(view: SchemaPlacesView) {
  const change = useChangePlaces();
  const [asking, setAsking] = useState(false);
  const [said, setSaid] = useState<Word | null>(null);
  const own = view.devices.find((device) => device.this);
  const know = own?.know ?? !switchedOff.get();
  /** The person's press: the system takes its question only at once, so nothing is waited for before it. */
  const use = async (): Promise<Word | null> => {
    setAsking(true);
    switchedOff.set(false);
    const on = own && !know ? change.mutateAsync({ what: "switch", know: true }).catch(() => undefined) : undefined;
    const word = await tellWhere(on ? { ask: true, after: on } : { ask: true });
    setSaid(word);
    setAsking(false);
    return word;
  };
  const stop = (done?: () => void) => {
    switchedOff.set(true);
    if (done) change.mutate({ what: "switch", know: false }, { onSuccess: done });
    else change.mutate({ what: "switch", know: false });
  };
  return {
    change,
    own,
    know,
    said,
    use,
    stop,
    asking,
    busy: change.isPending || asking,
    no: refusal(said),
    /** An app from before this has no way to say where it is. */
    tooOld: inAnApp() && !appPlace()?.now,
    /** The system's settings, where a no can be taken back. */
    allow: said === "denied" && appPlace()?.settings ? () => void appPlace()?.settings?.() : null,
  };
}
