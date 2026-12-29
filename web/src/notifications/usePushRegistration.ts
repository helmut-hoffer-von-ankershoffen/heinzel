// While the Heinzel app shows this workspace with push on (ADR 0176), its page registers this device again on every
// load and whenever the app says APNs gave a new token, so a rotated token or a lapsed relay route heals by itself.
// Without push, a paired page asks the app for its action key alone (`key`) and registers that, so the countdown's
// buttons are signed whenever the meeting countdown is on (`hz.attention_countdown`, on unless switched off), and the
// widgets' presses while `native_widgets` is; nothing is pushed to such a device. The same key tells when the
// person comes to a place they named (`hz.home_and_work`): the page registers again with the first one and the switch.
// The registration travels in the JSON body over this page's own connection (an action key only paired); the app never calls hz itself.
import { useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef } from "react";
import { keys } from "@/api/keys";
import { deviceToken } from "@/api/token";
import { appPlace, tellTheApp } from "@/place/device";
import { useNamedPlaces } from "@/place/named";
import {
  askPush,
  isKeyRegistration,
  isRegistration,
  nativePush,
  registerPush,
  tellShares,
  WIDGET_SCOPES,
  wantsPlaces,
} from "./PushSettings";

export const PUSH_REFRESH = "heinzel-push-refresh";

export function usePushRegistration() {
  const client = useQueryClient();
  const named = useNamedPlaces(Boolean(nativePush() && deviceToken() && appPlace()?.may)).data;
  const stands = named?.on && named.places.length > 0;
  const stood = useRef(stands);
  useEffect(() => {
    if (stood.current !== undefined && stood.current !== stands) window.dispatchEvent(new Event(PUSH_REFRESH));
    stood.current = stands;
  }, [stands]);
  useEffect(() => {
    const bridge = nativePush();
    if (!bridge) return;
    let active = true;
    let places: boolean | undefined;
    const refresh = async () => {
      try {
        places = await wantsPlaces();
        const answer = await askPush(bridge, "status");
        if (!active) return;
        if (!isRegistration(answer)) {
          // No push here: a paired page still gets the action key the countdown's buttons are signed with (ADR 0181).
          // hz refuses it once the meeting countdown is switched off, which the catch below leaves alone.
          if (deviceToken()) {
            const key = await bridge({ action: "key", paired: true, widgets: WIDGET_SCOPES });
            if (active && isKeyRegistration(key)) await registerPush(key);
          }
          return;
        }
        const status = await registerPush(answer);
        await tellShares(bridge, status.share === true);
        if (active) client.setQueryData(keys.system.notify.push, status);
      } catch {
        // The feature is off, the relay is down or the page is going: the next load tries again.
      } finally {
        if (active && places && deviceToken()) tellTheApp(); // it asks hz at once whether there is something to watch
      }
    };
    // The person may just have said that this workspace is their own.
    const onTold = async () => {
      if (places === false && (await wantsPlaces()) && active) await refresh();
    };
    void refresh();
    const onRefresh = () => void refresh();
    window.addEventListener(PUSH_REFRESH, onRefresh);
    window.addEventListener("hz:place-told", onTold);
    return () => {
      active = false;
      window.removeEventListener(PUSH_REFRESH, onRefresh);
      window.removeEventListener("hz:place-told", onTold);
    };
  }, [client]);
}
