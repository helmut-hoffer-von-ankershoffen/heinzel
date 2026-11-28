/**
 * The desktop's end of the person's Chrome cookie import (ADR 0173): hz hands over cookies it decrypted for the sites
 * the person chose, and this writes them into the built-in browser's website partition, never the product's session.
 *
 * Bridge commands (browser-bridge.js), for the agent `{id: "person:cookie-import", kind: "person"}` only:
 *   cookies_set     {cookies: [{url, name, value, path, secure, httpOnly, sameSite, domain?, expirationDate?}]}
 *                   -> {set, failed: [index]}
 *   cookies_remove  {cookies: [{url, name}]}               -> {removed}
 *   cookies_probe   {}                                     -> {}
 * A person command for a tab and a cookie command for an agent are both refused. Values are never logged, kept or
 * answered; an answer holds counts and indexes only.
 */
import { BridgeError } from "./browser-agent.js";
import { hasExactKeys } from "./mini-browser-policy.js";

export const COOKIE_COMMANDS = Object.freeze(["cookies_set", "cookies_remove", "cookies_probe"]);
export const COOKIE_AGENT = "person:cookie-import";
const MAX_COOKIES = 500;
const MAX_TEXT = 4096;
const URL_PATTERN = /^https?:\/\/([a-z0-9.-]{1,253})(\/[^\s]{0,1023})$/;
const DOMAIN_PATTERN = /^\.[a-z0-9.-]{1,253}$/;
const SAME_SITE = new Set(["unspecified", "no_restriction", "lax", "strict"]);
const REQUIRED = ["httpOnly", "name", "path", "sameSite", "secure", "url", "value"];
const OPTIONAL = ["domain", "expirationDate"];
const COOKIES = new Set(COOKIE_COMMANDS);

const text = (value) => typeof value === "string" && value.length <= MAX_TEXT && !/[\u0000-\u001f\u007f]/.test(value);

/** The `cookies.set` details of one handed-over cookie, or null when it is not one. */
export function cookieDetails(cookie) {
  if (!cookie || typeof cookie !== "object" || Array.isArray(cookie)) return null;
  const extra = OPTIONAL.filter((key) => key in cookie);
  if (!hasExactKeys(cookie, [...REQUIRED, ...extra].sort())) return null;
  const match = typeof cookie.url === "string" ? URL_PATTERN.exec(cookie.url) : null;
  if (!match || !text(cookie.name) || !cookie.name || !text(cookie.value) || typeof cookie.path !== "string" ||
      !cookie.path.startsWith("/") || cookie.path.length > 1024 || typeof cookie.secure !== "boolean" ||
      typeof cookie.httpOnly !== "boolean" || !SAME_SITE.has(cookie.sameSite)) return null;
  if (cookie.secure !== cookie.url.startsWith("https://")) return null;
  const details = { url: cookie.url, name: cookie.name, value: cookie.value, path: cookie.path, secure: cookie.secure,
    httpOnly: cookie.httpOnly, sameSite: cookie.sameSite };
  if ("domain" in cookie) {
    // A domain cookie covers its host: the url's host must be the domain or below it.
    const host = match[1];
    if (typeof cookie.domain !== "string" || !DOMAIN_PATTERN.test(cookie.domain) ||
        !(host === cookie.domain.slice(1) || host.endsWith(cookie.domain))) return null;
    details.domain = cookie.domain;
  }
  if ("expirationDate" in cookie) {
    if (typeof cookie.expirationDate !== "number" || !Number.isFinite(cookie.expirationDate) || cookie.expirationDate <= 0) return null;
    details.expirationDate = cookie.expirationDate;
  }
  return details;
}

/** `cookies()` is the website partition's cookie store (`session.fromPartition(BROWSER_PARTITION).cookies`). */
export function createCookieImport({ cookies }) {
  const list = (args) => {
    if (!hasExactKeys(args, ["cookies"]) || !Array.isArray(args.cookies) || !args.cookies.length || args.cookies.length > MAX_COOKIES) {
      throw new BridgeError("invalid", "Invalid cookie hand-over.");
    }
    return args.cookies;
  };
  return {
    async handle({ command, args }) {
      if (command === "cookies_probe") {
        if (!hasExactKeys(args, [])) throw new BridgeError("invalid", "Invalid cookie hand-over.");
        return {};
      }
      const store = cookies();
      if (command === "cookies_set") {
        const failed = [];
        let set = 0;
        for (const [index, cookie] of list(args).entries()) {
          const details = cookieDetails(cookie);
          try {
            if (!details) throw new Error("refused");
            await store.set(details);
            set += 1;
          } catch {
            failed.push(index);
          }
        }
        return { set, failed };
      }
      let removed = 0;
      for (const cookie of list(args)) {
        if (!hasExactKeys(cookie, ["name", "url"]) || !text(cookie.name) || typeof cookie.url !== "string" || !URL_PATTERN.test(cookie.url)) {
          throw new BridgeError("invalid", "Invalid cookie removal.");
        }
        try { await store.remove(cookie.url, cookie.name); removed += 1; } catch { /* already gone */ }
      }
      return { removed };
    },
  };
}

/** One engine for the bridge: cookie commands for the person, every other command for agents, never crossed. */
export function withCookieImport(agents, cookieImport) {
  return {
    handle(call) {
      const person = call.agent?.kind === "person";
      if (COOKIES.has(call.command)) {
        if (!person || call.agent.id !== COOKIE_AGENT) throw new BridgeError("invalid", "Only the person imports cookies.");
        return cookieImport.handle(call);
      }
      if (person) throw new BridgeError("invalid", "Not a command for the person's import.");
      return agents.handle(call);
    },
  };
}
