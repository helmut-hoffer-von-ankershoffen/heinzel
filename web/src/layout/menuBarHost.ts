// The menu bar window's host: the Mac app's `heinzelMenuBar` message handler or the Electron preload. Shared by the
// menu bar pages and the meeting cards (their links open in the default browser through the host); null in a browser.

export type NeedItem = {
  id: string;
  kind: "schedule";
  session: string;
  name: string;
  title: string;
  detail: string;
  rev: string;
};
export type HostMessage =
  | { type: "ready" }
  | { type: "failed"; message: string }
  | { type: "height"; value: number }
  | { type: "open-calendar" }
  | { type: "open-chat"; session: string }
  | { type: "open"; path: string }
  | { type: "open-url"; url: string }
  | { type: "sections"; items: { id: string; title: string; plugin: string | null; size: string; order: number }[] }
  | { type: "needs"; items: NeedItem[] }
  | { type: "needs-result"; id: string; ok: boolean; message: string }
  | { type: "meetings"; first: unknown; then: unknown }
  | { type: "close" };
type MessageHandler = { postMessage: (message: HostMessage) => void };
type HostWindow = Window & {
  webkit?: { messageHandlers?: { heinzelMenuBar?: MessageHandler } };
  heinzelDesktop?: { menuBar?: { post?: (message: HostMessage) => void } };
};

/** The panel's host: the Mac app's message handler or the Electron preload; null in a plain browser. */
export function host(): MessageHandler | null {
  const view = window as HostWindow;
  const handler = view.webkit?.messageHandlers?.heinzelMenuBar;
  if (handler && typeof handler.postMessage === "function") return handler;
  const post = view.heinzelDesktop?.menuBar?.post;
  return typeof post === "function" ? { postMessage: post } : null;
}

export const postToHost = (message: HostMessage) => {
  try {
    host()?.postMessage(message);
  } catch {
    // The panel closed while the page still ran; nothing listens any more.
  }
};
