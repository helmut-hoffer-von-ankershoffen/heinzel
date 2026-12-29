// While the app is open: follow the notice stream, one for all windows of this browser (`oneStream.ts`), tell the app's
// notification center, and pop up due notices when allowed (ADR 0043). Every notice that arrives is dispatched as a
// window event `hz:notice` (its JSON as `detail`), and a change of the list as `hz:notices`, so any screen can refresh
// without its own stream; what changed of the Heinzels comes as `hz:heinzels` (`followHeinzels`), with null when this
// window has missed some of it.
// The Apple shell posts a system notification. The browser uses its service worker or Notification API. Clicking
// opens the associated route, and acknowledging a notice that was posted prevents duplicate daemon delivery.
import { useEffect, useSyncExternalStore } from "react";
import { type NavigateFunction, useNavigate } from "react-router";
import { api, type SchemaNotice } from "@/api/client";
import { subscribeAuthority, token } from "@/api/token";
import { updateLine } from "@/features/runtime/updates/updateLine";
import { newsNumber } from "@/heinzel/news";
import { workerRegistration } from "@/pwa/register";
import { appRoute, nativeNotices, useDesktopState } from "./desktop";
import { followTogether } from "./oneStream";
import { dingForStreamEvent, unlockNotificationSound } from "./sound";
import type { StreamEvent } from "./stream";

/** What `hz:heinzels` says; null when something was missed, and hz has to be asked for it. */
export type HeinzelsHeard = Omit<Extract<StreamEvent, { event: "heinzels" }>, "event"> | null;
const tell = (detail: HeinzelsHeard) => window.dispatchEvent(new CustomEvent("hz:heinzels", { detail }));

/** The notice's screen with its id, so the app opens on it (`?event=<id>`). */
export function noticePath(notice: Pick<SchemaNotice, "id" | "route">): string {
  const route = appRoute(notice.route);
  return `${route}${route.includes("?") ? "&" : "?"}event=${encodeURIComponent(notice.id)}`;
}

/**
 * Pop up a notification through the service worker, else from the page; whether it was shown. `sound`: the Apple app
 * makes the sound its person asked for, as the page could not (`dingForNotice`).
 */
export async function popUp(
  notice: Pick<SchemaNotice, "id" | "title" | "body" | "route" | "expires">,
  navigate: NavigateFunction,
  registration: () => Promise<ServiceWorkerRegistration | null> = workerRegistration,
  sound = false,
): Promise<boolean> {
  const path = noticePath(notice);
  const options = {
    body: notice.body,
    tag: notice.id,
    icon: "/icons/icon-192.png",
    badge: "/icons/icon-192.png",
    data: { path },
  };
  try {
    const native = nativeNotices();
    if (native) {
      const expires = notice.expires ? Date.parse(notice.expires) : null;
      if (expires !== null && !(Date.now() < expires)) return false;
      const { id, title, body } = notice;
      return (await native({ action: "show", id, title, body, path, expires, ...(sound && { sound }) })) === true;
    }
    const worker = await registration();
    // A suspended tab or delayed service worker must not present a meeting after its boundary.
    if (notice.expires && !(Date.now() < Date.parse(notice.expires))) return false;
    if (worker) {
      await worker.showNotification(notice.title, options); // its click is the worker's (public/sw.js)
      return true;
    }
    const shown = new Notification(notice.title, options);
    shown.onclick = () => {
      window.focus();
      navigate(path);
      shown.close();
    };
    return true;
  } catch {
    return false; // not allowed after all: the daemon shows it then
  }
}

export function useNoticeStream() {
  const navigate = useNavigate();
  const desktop = useDesktopState();
  useEffect(() => {
    const native = nativeNotices();
    if (native) {
      let active = true;
      const opened = () => {
        void native({ action: "take" })
          .then((path) => {
            if (active && typeof path === "string") navigate(appRoute(path));
          })
          .catch(() => undefined);
      };
      window.addEventListener("hz:native-notice", opened);
      queueMicrotask(() => {
        if (active) opened();
      });
      return () => {
        active = false;
        window.removeEventListener("hz:native-notice", opened);
      };
    }
    // A click on a notification the worker showed, while this window is open: go to the notice here.
    const worker = navigator.serviceWorker;
    const onMessage = (event: MessageEvent) => {
      const data = event.data as { type?: string; path?: string } | null;
      if (data?.type === "hz:navigate" && typeof data.path === "string") navigate(appRoute(data.path));
    };
    worker?.addEventListener("message", onMessage);
    return () => worker?.removeEventListener("message", onMessage);
  }, [navigate]);
  useEffect(() => {
    // Under browser autoplay policy the first user gesture unlocks Web Audio: for a saved preference, which survives
    // reloads, and for a notice somebody asked a sound for.
    const prime = () => {
      void unlockNotificationSound().then((ready) => {
        if (ready) {
          window.removeEventListener("pointerdown", prime);
          window.removeEventListener("keydown", prime);
        }
      });
    };
    window.addEventListener("pointerdown", prime);
    window.addEventListener("keydown", prime);
    return () => {
      window.removeEventListener("pointerdown", prime);
      window.removeEventListener("keydown", prime);
    };
  }, []);
  // Follow as who this page is now: a stream opened with the sign-in link would end with whoever else used the link.
  const authority = useSyncExternalStore(subscribeAuthority, token);
  useEffect(() => {
    void authority;
    const controller = new AbortController();
    void followTogether(
      {
        event: (event, mine) => {
          if (event.event === "again") return;
          if (event.event === "update") return updateLine.told();
          if (event.event === "heinzels") return void tell({ news: event.news, since: event.since });
          // Only the window that pops it up can have the app make the sound; any other one makes it itself or none.
          const native = mine && nativeNotices() !== undefined;
          const ding = dingForStreamEvent(event, native);
          if (event.event === "changed") {
            window.dispatchEvent(new CustomEvent("hz:notices", { detail: { latest: event.latest } }));
            return;
          }
          window.dispatchEvent(new CustomEvent("hz:notice", { detail: event.notice }));
          if (!mine) return; // one window pops it up
          // Only in the app the notice waits for the page's sound, for the app makes the one the page could not.
          const show = (by: boolean | "app") => popUp(event.notice, navigate, workerRegistration, by === "app");
          void (native && event.notice.with_sound ? ding.then(show) : show(false)).then((shown) => {
            if (shown) void api.POST("/system/notify/ack", { params: { query: { ids: event.notice.id } } });
          });
        },
        heard: updateLine.heard,
        lost: updateLine.lost,
        number: newsNumber,
        missed: () => tell(null),
      },
      { popups: desktop === "on", signal: controller.signal },
    );
    return () => controller.abort();
  }, [authority, desktop, navigate]);
}
