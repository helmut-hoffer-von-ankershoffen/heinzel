// The Mac app's side of one AI key on all of the person's Macs (ADR 0212). The page never gets a key from it: only
// from which Mac, when, and which Macs hold a copy. Every act needs a press the app itself saw.
import { type MessageKey, t } from "@/i18n";
import { dayHeading } from "@/lib/dayTime";

export type SharedKeyFacts = {
  /** The key the Macs may take now. `used` here, or `newer` than what this Mac has. */
  offer?: { from: string; at: string; mine: boolean; used: boolean; newer: boolean };
  copies: { name: string; here: boolean; state: "uses" | "older" | "waits" | "gone" | "own"; at: string }[];
  /** Whether hz keeps keys in this Mac's login keychain; else none is shared from here or taken. */
  readable: boolean;
  here: boolean;
};
export type SharedKeyAct = "share" | "take" | "back" | "everywhere";
type Request = {
  action: "facts" | "press" | SharedKeyAct;
  option: string;
  act?: SharedKeyAct;
  press?: string;
  key?: string;
};
type Bridge = { keys?: (request: Request) => Promise<string> };

const WORDS: Record<string, MessageKey> = {
  build: "sharedKey.no.build",
  cloud: "sharedKey.no.cloud",
  refused: "sharedKey.no.refused",
  keychain: "sharedKey.no.keychain",
  type: "sharedKey.no.type",
  elsewhere: "sharedKey.no.elsewhere",
  arriving: "sharedKey.no.arriving",
  ended: "sharedKey.no.ended",
  hz: "sharedKey.no.hz",
  press: "sharedKey.no.press",
};

/** Why the app didn't do it, in words; `problem` is its own word for it. */
export class SharedKeyError extends Error {
  constructor(readonly problem: string) {
    super(t(WORDS[problem] ?? "sharedKey.no.cloud"));
  }
}

const bridge = () => (window as Window & { heinzelDesktop?: Bridge }).heinzelDesktop?.keys;

/** Whether this page runs in a Mac app that can use iCloud Keychain, at this Mac's own hz. */
export const sharesKeys = () => typeof bridge() === "function";

async function ask(request: Request): Promise<string> {
  const keys = bridge();
  if (!keys) throw new SharedKeyError("build");
  try {
    return await keys(request);
  } catch (error) {
    throw new SharedKeyError(error instanceof Error ? error.message : String(error));
  }
}

export const sharedKeyFacts = async (option: string) =>
  JSON.parse(await ask({ action: "facts", option })) as SharedKeyFacts;

/** The person's press, asked for first thing in its handler: the app counts it for a second, and `act` for a minute. */
export const pressSharedKey = (act: SharedKeyAct, option: string) => ask({ action: "press", act, option });

export const actOnSharedKey = async (act: SharedKeyAct, option: string, press: string, key?: string) =>
  JSON.parse(await ask({ action: act, option, press, ...(key === undefined ? {} : { key }) })) as SharedKeyFacts;

/** "today", "yesterday", "Thursday 13 November", inside a sentence. */
export function onDay(at: string): string {
  const day = dayHeading(at);
  return /\d/.test(day) ? day : day.toLowerCase();
}
