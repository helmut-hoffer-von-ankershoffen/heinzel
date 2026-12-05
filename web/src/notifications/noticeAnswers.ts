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

/** What goes to hz: switched off, without the notice scopes, and without the key when no other scope is left. */
export function chosenScopes<T extends { action_key?: string; action_scopes?: string[] }>(body: T): T {
  if (!body.action_key || answersFromNotifications()) return body;
  const { action_key, action_scopes, ...rest } = body;
  const kept = (action_scopes ?? []).filter((scope) => !isNoticeScope(scope));
  return (kept.length ? { ...rest, action_key, action_scopes: kept } : rest) as T;
}
