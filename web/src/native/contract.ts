// Native actions and chat links, contract v1 (ADR 0170): what the Swift shell, Electron and links send the page, and
// what the page answers. Pure: the actions themselves are handlers the app gives it, so every answer is tested here.

/** Why an action did not run: a closed set, so a shell can say it in its own words. */
export const REASONS = [
  "unsupported-version",
  "unknown-action",
  "not-ready",
  "busy",
  "not-found",
  "refused",
  "invalid",
] as const;
export type Reason = (typeof REASONS)[number];
export type Ack = { id: string; ok: true } | { id: string; ok: false; reason: Reason };

/** The chat's own limit: a composer holds at most this many characters. */
export const MAX_TEXT = 4000;
/** How many delivery ids the page remembers, and for how long, to answer a re-delivery without running it again. */
const REMEMBERED = 64;
const REMEMBER_MS = 10 * 60 * 1000;
const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

export type ChatTarget = { heinzel: string; session?: string };
export type Handlers = {
  /** A v0 menu string, as the shells send today; true when the page took it. */
  menu: (action: string) => boolean;
  openChat: (target: ChatTarget) => Promise<true | Reason>;
  /** Open the Heinzel's chat and send `text` at once as the person's message (owner decision, ADR 0170). */
  compose: (target: ChatTarget & { text: string }) => Promise<true | Reason>;
};

const text = (value: unknown): value is string => typeof value === "string" && value.trim() !== "";

/** The page's side of the contract: `deliver` answers each envelope once per id. */
export function createContract(handlers: Handlers, now: () => number = Date.now) {
  const answered = new Map<string, { ack: Ack; at: number }>();
  const remember = (ack: Ack) => {
    answered.delete(ack.id);
    answered.set(ack.id, { ack, at: now() });
    while (answered.size > REMEMBERED) answered.delete(answered.keys().next().value as string);
    return ack;
  };
  const run = async (action: unknown, args: Record<string, unknown>): Promise<true | Reason> => {
    if (action !== "open-chat" && action !== "compose") return "unknown-action";
    const target = { heinzel: args.heinzel, session: args.session };
    if (!text(target.heinzel) || (target.session !== undefined && !text(target.session))) return "invalid";
    const chat = { heinzel: target.heinzel, session: target.session as string | undefined };
    if (action === "compose") {
      if (!text(args.text) || args.text.length > MAX_TEXT) return "invalid";
      return handlers.compose({ ...chat, text: args.text });
    }
    return handlers.openChat(chat);
  };
  async function deliver(raw: unknown): Promise<Ack | boolean> {
    if (typeof raw === "string") return handlers.menu(raw);
    const envelope = (raw && typeof raw === "object" ? raw : {}) as Record<string, unknown>;
    const id = typeof envelope.id === "string" ? envelope.id : "";
    if (!UUID.test(id)) return { id, ok: false, reason: "invalid" };
    const seen = answered.get(id);
    if (seen && now() - seen.at <= REMEMBER_MS) return seen.ack;
    if (envelope.v !== 1) return remember({ id, ok: false, reason: "unsupported-version" });
    const args = envelope.args && typeof envelope.args === "object" ? (envelope.args as Record<string, unknown>) : {};
    let outcome: true | Reason;
    try {
      outcome = await run(envelope.action, args);
    } catch {
      outcome = "not-ready";
    }
    // Not ready yet is the one answer a shell may retry with the same id: it isn't remembered.
    if (outcome === "not-ready") return { id, ok: false, reason: outcome };
    return remember(outcome === true ? { id, ok: true } : { id, ok: false, reason: outcome });
  }
  return { versions: [1] as const, deliver };
}

/** A Heinzel's name as a link names its chat: lower case, every run of other characters one `-`. */
export function chatSlug(name: string): string {
  return name
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-+|-+$/g, "");
}

/** The chat a link's fragment names (`#…chat=<slug>[/<session>][&text=…]`), or null when it names none. */
export function parseChatLink(hash: string): (ChatTarget & { text?: string }) | null {
  const params = new URLSearchParams(hash.replace(/^#/, ""));
  const chat = params.get("chat");
  if (!chat) return null;
  const [heinzel, session] = chat.split("/", 2);
  if (!heinzel) return null;
  return { heinzel, session: session || undefined, text: params.get("text") ?? undefined };
}
