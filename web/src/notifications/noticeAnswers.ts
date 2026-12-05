// Whether this device may answer from its notifications (ADR 0181): the person's switch, kept by this page on this
// device, and applied to the scopes the app asks for at every registration. On until switched off.
const KEY = "hz.push.answer";

export const isNoticeScope = (scope: string) => scope === "notice.reply" || scope === "notice.decide";

export function answersFromNotifications(): boolean {
  try {
    return localStorage.getItem(KEY) !== "off";
  } catch {
    return false;
  }
}

export function setAnswersFromNotifications(on: boolean) {
  if (on) localStorage.removeItem(KEY);
  else localStorage.setItem(KEY, "off");
}

// Whether this device may send to a Heinzel from the share sheet (ADR 0183): the same kind of switch.
const SHARE_KEY = "hz.push.share";

export function sharesFromDevice(): boolean {
  try {
    return localStorage.getItem(SHARE_KEY) !== "off";
  } catch {
    return false;
  }
}

export function setSharesFromDevice(on: boolean) {
  if (on) localStorage.removeItem(SHARE_KEY);
  else localStorage.setItem(SHARE_KEY, "off");
}

/** What goes to hz: without the scopes switched off here, and without the key when no scope is left. */
export function chosenScopes<T extends { action_key?: string; action_scopes?: string[] }>(body: T): T {
  const off = (scope: string) =>
    (isNoticeScope(scope) && !answersFromNotifications()) || (scope === "share.send" && !sharesFromDevice());
  if (!body.action_key || !(body.action_scopes ?? []).some(off)) return body;
  const { action_key, action_scopes, ...rest } = body;
  const kept = (action_scopes ?? []).filter((scope) => !off(scope));
  return (kept.length ? { ...rest, action_key, action_scopes: kept } : rest) as T;
}
