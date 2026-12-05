// While the Heinzel app shows this workspace with push on (ADR 0176), its page registers this device again on every
// load and whenever the app says APNs gave a new token, so a rotated token or a lapsed relay route heals by itself.
// The registration travels in the JSON body over this page's own connection (an action key only paired); the app never calls hz itself.
import { useQueryClient } from "@tanstack/react-query";
import { useEffect } from "react";
import { keys } from "@/api/keys";
import { askPush, isRegistration, nativePush, registerPush, tellShares } from "./PushSettings";

export const PUSH_REFRESH = "heinzel-push-refresh";

export function usePushRegistration() {
  const client = useQueryClient();
  useEffect(() => {
    const bridge = nativePush();
    if (!bridge) return;
    let active = true;
    const refresh = async () => {
      try {
        const answer = await askPush(bridge, "status");
        if (!active || !isRegistration(answer)) return;
        const status = await registerPush(answer);
        await tellShares(bridge, status.share === true);
        if (active) client.setQueryData(keys.system.notify.push, status);
      } catch {
        // The feature is off, the relay is down or the page is going: the next load tries again.
      }
    };
    void refresh();
    const onRefresh = () => void refresh();
    window.addEventListener(PUSH_REFRESH, onRefresh);
    return () => {
      active = false;
      window.removeEventListener(PUSH_REFRESH, onRefresh);
    };
  }, [client]);
}
