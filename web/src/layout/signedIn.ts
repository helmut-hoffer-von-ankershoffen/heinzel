// A sign-in that worked, said for a moment where its card stood: the card itself is gone as soon as the calendar and the
// checks were read again, so without this line nobody would hear that it worked.
import { useEffect, useState, useSyncExternalStore } from "react";
import { t } from "@/i18n";

const SAID_FOR = 30_000;

type Done = { title: string; account: string; at: number };
let last: Done | null = null;
const told = new Set<string>();
const listeners = new Set<() => void>();

/** `title`'s sign-in `flow` worked: said once, however many cards watched it. False for all but the first. */
export function announceSignedIn(flow: string, title: string, account = ""): boolean {
  if (told.has(flow)) return false;
  told.add(flow);
  last = { title, account, at: Date.now() };
  for (const listener of listeners) listener();
  return true;
}

/** As if nobody had signed in yet: for the next test. */
export function resetSignedIn(): void {
  last = null;
  told.clear();
}

const subscribe = (listener: () => void) => {
  listeners.add(listener);
  return () => void listeners.delete(listener);
};

function useLast(saidFor: number): Done | null {
  const done = useSyncExternalStore(subscribe, () => last);
  const [now, setNow] = useState(() => Date.now());
  const left = done ? done.at + saidFor - now : 0;
  useEffect(() => {
    if (!done) return;
    setNow(Date.now());
    const id = window.setTimeout(() => setNow(Date.now()), Math.max(0, done.at + saidFor - Date.now()) + 50);
    return () => window.clearTimeout(id);
  }, [done, saidFor]);
  return done && left > 0 ? done : null;
}

/** Only the name for people of what somebody signed in to a moment ago; else null. */
export const useSignedInTo = (saidFor = SAID_FOR): string | null => useLast(saidFor)?.title ?? null;

/** That somebody signed in within the last half minute, to which vendor and as whom, as a sentence; else null. */
export function useSignedIn(): string | null {
  const done = useLast(SAID_FOR);
  if (!done) return null;
  const { title, account } = done;
  return account ? t("signIn.doneAs", { title, account }) : t("signIn.done", { title });
}
