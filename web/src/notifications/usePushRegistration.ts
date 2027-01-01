// While push is on for a workspace (ADR 0176), its page registers again on load and on a new APNs token. It retries
// unfinished registrations when the app returns to the foreground or the connection comes back.
// Without push, a paired page asks the app for its action key alone (`key`) and registers that, so the countdown's
// buttons are signed whenever the meeting countdown is on (`hz.attention_countdown`, on unless switched off), and the
// widgets' presses while `native_widgets` is; nothing is pushed to such a device. The same key tells when the
// person comes to a place they named (`hz.home_and_work`): the page registers again with the first one and the switch.
// The registration travels in the JSON body over this page's own connection (an action key only paired); the app never calls hz itself.
import { useQueryClient } from "@tanstack/react-query";
import { useEffect, useRef } from "react";
import type { SchemaPushStatus } from "@/api/client";
import { keys } from "@/api/keys";
import { deviceToken, subscribeAuthority } from "@/api/token";
import { appPlace, tellTheApp } from "@/place/device";
import { useNamedPlaces } from "@/place/named";
import {
  askPush,
  automaticPush,
  changePush,
  isKeyRegistration,
  isRegistration,
  nativePush,
  pendingPushRemoval,
  pushDevice,
  pushPairing,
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
    let needsRetry = true;
    let resumePending = false;
    const refresh = (withKey: boolean) =>
      changePush(async () => {
        if (!active || pendingPushRemoval()) return;
        try {
          if (withKey) places = await wantsPlaces();
          if (!active) return;
          const pairing = pushPairing();
          const current = () => active && pushPairing() === pairing;
          let answer = await askPush(bridge, "status");
          if (current() && !answer && pairing) {
            // An unavailable status check leaves the existing countdown/widget key registration independent.
            answer = await automaticPush(bridge, pairing, current).catch(() => null);
          }
          if (!current()) return;
          client.setQueryData(keys.system.notify.thisDevice, pushDevice(answer));
          const cached = client.getQueryData<SchemaPushStatus>(keys.system.notify.push);
          const removed = (id: string) => cached?.removed?.some(({ device }) => device === id);
          if (!isRegistration(answer)) {
            needsRetry = true;
            // On load and explicit app refresh, a paired page still registers its action key (ADR 0181).
            if (withKey && deviceToken()) {
              const key = await bridge({ action: "key", paired: true, widgets: WIDGET_SCOPES });
              if (current() && isKeyRegistration(key) && !removed(key.device)) await registerPush(key, current);
            }
            return;
          }
          if (removed(answer.device)) return;
          if (!withKey && !needsRetry && cached?.devices.some(({ device }) => device === answer.device)) return;
          const status = await registerPush(answer, current);
          needsRetry = !status.devices.some(({ device }) => device === answer.device);
          if (!current()) return;
          client.setQueryData(keys.system.notify.push, status);
          await tellShares(bridge, status.share === true);
        } catch {
          needsRetry = true;
        } finally {
          // It asks hz at once whether there is something to watch.
          if (active && withKey && places && deviceToken()) tellTheApp();
        }
      });
    // The person may just have said that this workspace is their own.
    const onTold = async () => {
      if (places === false && (await wantsPlaces()) && active) await refresh(true);
    };
    const onRefresh = () => void refresh(true);
    const onResume = () => {
      if (resumePending) return;
      resumePending = true;
      void refresh(false).finally(() => {
        resumePending = false;
      });
    };
    const onVisible = () => {
      if (document.visibilityState === "visible") onResume();
    };
    let pairing = pushPairing();
    const unsubscribe = subscribeAuthority(() => {
      const next = pushPairing();
      if (next !== pairing) {
        pairing = next;
        onRefresh();
      }
    });
    onRefresh();
    window.addEventListener(PUSH_REFRESH, onRefresh);
    window.addEventListener("hz:place-told", onTold);
    window.addEventListener("online", onResume);
    window.addEventListener("hz:workspace-restored", onResume);
    document.addEventListener("visibilitychange", onVisible);
    return () => {
      active = false;
      unsubscribe();
      window.removeEventListener(PUSH_REFRESH, onRefresh);
      window.removeEventListener("hz:place-told", onTold);
      window.removeEventListener("online", onResume);
      window.removeEventListener("hz:workspace-restored", onResume);
      document.removeEventListener("visibilitychange", onVisible);
    };
  }, [client]);
}
