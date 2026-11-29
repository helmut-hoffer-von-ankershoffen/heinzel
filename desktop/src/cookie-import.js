/**
 * The desktop's end of the person's Chrome cookie import (ADR 0173): hz hands over cookies it decrypted for the sites
 * the person chose, and this writes them into the built-in browser's website partition, never the product's session.
 *
 * Who decides is the person, here, in this app's own native dialog: hz's terminal question and the web app's dialog
 * can both be answered by a script, so neither completes anything. Any local process that reaches hz's relay socket
 * can send these commands; the grant is what refuses it.
 *
 * Bridge commands (browser-bridge.js), for the agent `{id: "person:cookie-import", kind: "person"}` only:
 *   cookies_consent {purpose: "import"|"remove", profile?, sites: [{site, cookies, kind}], seconds}
 *                   -> {allowed: false} or {allowed: true, grant}; the main process shows a native dialog first
 *   cookies_set     {grant, cookies: [{url, name, value, path, secure, httpOnly, sameSite, domain?, expirationDate?}]}
 *                   -> {set, failed: [index]}
 *   cookies_remove  {grant, cookies: [{url, name}]}        -> {removed}
 *   cookies_end     {grant}                                -> {}
 *   cookies_probe   {}                                     -> {}
 * A grant is one-time: one live grant at a time, for one purpose and the sites the dialog showed, ended by
 * `cookies_end`, by the next consent or after five minutes. A set or removal without it, of the other purpose, or
 * with a cookie outside its sites is refused whole. A person command for a tab and a cookie command for an agent are
 * both refused. Values are never logged, kept or answered; an answer holds counts and indexes only.
 */
import { randomBytes, timingSafeEqual } from "node:crypto";
import { BridgeError } from "./browser-agent.js";
import { BROWSER_PARTITION } from "./mini-browser.js";
import { hasExactKeys } from "./mini-browser-policy.js";

const byCodeUnit = (a, b) => (a < b ? -1 : a > b ? 1 : 0); // a bare sort, spelled out: never locale order

export const COOKIE_COMMANDS = Object.freeze(["cookies_consent", "cookies_set", "cookies_remove", "cookies_end", "cookies_probe"]);
export const GRANT_MS = 5 * 60 * 1000;
export const MAX_CONSENT_SECONDS = 100;
export const AGENTS_ACT = "Heinzels and other agents that use the built-in browser can then act as you on these sites.";
export const ALWAYS_ALLOW = "When macOS asks for Chrome's key, choose \u201cAllow\u201d, not \u201cAlways Allow\u201d: " +
  "\u201cAlways Allow\u201d lets the program macOS names read Chrome's key again without asking you, for any of " +
  "Chrome's cookies, also outside hz.";
const KINDS = { email: "email", money: "bank or payments", "sign-in": "sign-in provider" };
const SITE_PATTERN = /^[a-z0-9.-]{1,253}$/;
const PROFILE_PATTERN = /^(Default|Profile [1-9][0-9]{0,2})$/;
const GRANT_PATTERN = /^[A-Za-z0-9_-]{43}$/;
export const DIALOG_SITES = 25;
export const COOLDOWN_MS = 10 * 1000;
// Two-label names whose first label is a generic second level are public suffixes (co.uk, com.au, gov.gh), never a
// site. hz's end checks every site against the whole Public Suffix List; this keeps the desktop from taking the
// widest ones on its own.
const GENERIC_SECOND = new Set(["ac", "co", "com", "edu", "go", "gob", "gov", "govt", "ltd", "me", "mil", "ne", "net",
  "nic", "or", "org", "plc", "sch"]);

/** Whether `site` can be a site of its own: not a top-level domain (`com`) and not a generic second level. */
export function siteName(site) {
  if (typeof site !== "string" || !SITE_PATTERN.test(site) || site.split(".").some((label) => !label)) return false;
  const labels = site.split(".");
  if (labels.length === 1) return site === "localhost";
  if (labels.length === 2 && GENERIC_SECOND.has(labels[0]) && !/^\d+$/.test(labels[1])) return false;
  return true;
}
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
  if (!hasExactKeys(cookie, [...REQUIRED, ...extra].sort(byCodeUnit))) return null;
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

/** The website partition's cookie store: the built-in browser's, never the product window's session. */
export const websiteCookies = (session) => session.fromPartition(BROWSER_PARTITION).cookies;

/** Whether a cookie host lies in one of the granted sites (the site itself or below it). */
export function inSites(host, sites) {
  const bare = String(host).replace(/^\./, "").toLowerCase();
  for (const site of sites) if (bare === site || bare.endsWith(`.${site}`)) return true;
  return false;
}

/** The checked consent request, or null. */
export function consentRequest(args) {
  if (!args || typeof args !== "object" || Array.isArray(args)) return null;
  const keys = ["purpose", "seconds", "sites", ...("profile" in args ? ["profile"] : [])].sort(byCodeUnit);
  if (!hasExactKeys(args, keys) || !["import", "remove"].includes(args.purpose)) return null;
  if ("profile" in args && (typeof args.profile !== "string" || !PROFILE_PATTERN.test(args.profile))) return null;
  if (!Number.isInteger(args.seconds) || args.seconds < 1 || args.seconds > MAX_CONSENT_SECONDS) return null;
  if (!Array.isArray(args.sites) || !args.sites.length || args.sites.length > DIALOG_SITES) return null;
  const sites = [];
  for (const item of args.sites) {
    if (!item || typeof item !== "object" || Array.isArray(item) || !hasExactKeys(item, ["cookies", "kind", "site"])) return null;
    if (!siteName(item.site) || sites.some((seen) => seen.site === item.site) || !Number.isInteger(item.cookies) || item.cookies < 0 ||
        !(item.kind === null || item.kind in KINDS)) return null;
    sites.push({ site: item.site, cookies: item.cookies, kind: item.kind });
  }
  sites.sort((a, b) => Number(!a.kind) - Number(!b.kind) || (a.site < b.site ? -1 : a.site > b.site ? 1 : 0));
  return { purpose: args.purpose, profile: args.profile ?? null, seconds: args.seconds, sites };
}

/** The native dialog's options for one consent: the sites, their counts and kinds, and what it means. */
export function consentDialog({ purpose, profile, sites }) {
  const line = ({ site, cookies, kind }) =>
    `${site}: ${cookies === 1 ? "1 cookie" : `${cookies} cookies`}${kind ? ` (${KINDS[kind]})` : ""}`;
  // Every site the grant covers is listed; a request names at most DIALOG_SITES of them (consentRequest).
  const shown = sites.map(line);
  const sensitive = sites.filter((item) => item.kind).length;
  const importing = purpose === "import";
  const detail = importing
    ? [
      `From Chrome${profile ? ` (profile ${profile})` : ""} into the built-in browser only:`,
      ...shown,
      "",
      `You are then signed in there as in Chrome. ${AGENTS_ACT}`,
      ...(sensitive ? [`${sensitive === 1 ? "1 site reaches" : `${sensitive} sites reach`} email, money or other accounts.`] : []),
      ALWAYS_ALLOW,
      "Only allow this if you just started this import yourself.",
    ]
    : ["From the built-in browser:", ...shown, "", "You are signed out of these sites there.",
      "Only allow this if you just asked for it yourself."];
  return {
    type: "warning",
    title: importing ? "Import sign-ins from Chrome" : "Remove imported sign-ins",
    message: importing
      ? `Import Chrome sign-ins for ${sites.length === 1 ? "1 site" : `${sites.length} sites`}?`
      : `Remove the imported sign-ins of ${sites.length === 1 ? "1 site" : `${sites.length} sites`}?`,
    detail: detail.join("\n"),
    buttons: ["Cancel", importing ? "Import" : "Remove"],
    defaultId: 0,
    cancelId: 0,
    noLink: true,
  };
}

/**
 * Show the consent as a native message box of the main process, in front, and close it unanswered after `seconds`.
 * Resolves true only for the second button ("Import" or "Remove").
 */
export async function askConsent({ app, dialog, window, options, seconds }) {
  const abort = new AbortController();
  const timer = setTimeout(() => abort.abort(), seconds * 1000);
  try {
    app.focus?.({ steal: true });
    const shown = { ...options, signal: abort.signal };
    const { response } = await (window && !window.isDestroyed() ? dialog.showMessageBox(window, shown) : dialog.showMessageBox(shown));
    return !abort.signal.aborted && response === 1;
  } catch {
    return false;
  } finally {
    clearTimeout(timer);
  }
}

/**
 * `cookies()` is the website partition's cookie store (`websiteCookies(session)`); `ask(options, seconds)` shows the
 * native dialog in the main process and resolves true only when the person clicked the second button in time.
 */
export function createCookieImport({ cookies, ask, now = Date.now, token = () => randomBytes(32).toString("base64url") }) {
  let grant = null;
  let asking = false;
  let quietUntil = 0;
  const list = (args) => {
    if (!hasExactKeys(args, ["cookies", "grant"]) || !Array.isArray(args.cookies) || !args.cookies.length || args.cookies.length > MAX_COOKIES) {
      throw new BridgeError("invalid", "Invalid cookie hand-over.");
    }
    return args.cookies;
  };
  const live = (given, purpose) => {
    if (grant && grant.until <= now()) grant = null;
    if (!grant || typeof given !== "string" || !GRANT_PATTERN.test(given) || grant.purpose !== purpose ||
        !timingSafeEqual(Buffer.from(given), Buffer.from(grant.token))) {
      throw new BridgeError("invalid", "This cookie hand-over has no grant from the dialog.");
    }
    return grant;
  };
  const covered = (current, hosts) => {
    if (!hosts.every((host) => inSites(host, current.sites))) {
      throw new BridgeError("invalid", "This cookie hand-over has a site outside the grant.");
    }
  };
  return {
    async handle({ command, args }) {
      if (command === "cookies_probe") {
        if (!hasExactKeys(args, [])) throw new BridgeError("invalid", "Invalid cookie hand-over.");
        return {};
      }
      if (command === "cookies_consent") {
        const request = consentRequest(args);
        if (!request) throw new BridgeError("invalid", "Invalid cookie consent.");
        if (asking) throw new BridgeError("rate", "The app is already asking about cookies.");
        if (now() < quietUntil) throw new BridgeError("rate", "The app asks about cookies again in a few seconds.");
        asking = true;
        grant = null; // a new question ends any earlier grant
        try {
          if (!(await ask(consentDialog(request), request.seconds))) {
            quietUntil = now() + COOLDOWN_MS; // no loop of questions after a Cancel or an unanswered dialog
            return { allowed: false };
          }
        } finally {
          asking = false;
        }
        grant = { token: token(), purpose: request.purpose, sites: request.sites.map((item) => item.site), until: now() + GRANT_MS };
        return { allowed: true, grant: grant.token };
      }
      if (command === "cookies_end") {
        if (!hasExactKeys(args, ["grant"]) || typeof args.grant !== "string") throw new BridgeError("invalid", "Invalid cookie hand-over.");
        if (grant && GRANT_PATTERN.test(args.grant) && args.grant.length === grant.token.length &&
            timingSafeEqual(Buffer.from(args.grant), Buffer.from(grant.token))) grant = null;
        return {};
      }
      const store = cookies();
      if (command === "cookies_set") {
        const items = list(args);
        const current = live(args.grant, "import");
        const details = items.map(cookieDetails);
        covered(current, details.flatMap((item) => (item ? [new URL(item.url).hostname, ...(item.domain ? [item.domain] : [])] : [])));
        const failed = [];
        let set = 0;
        for (const [index, item] of details.entries()) {
          try {
            if (!item) throw new Error("refused");
            await store.set(item);
            set += 1;
          } catch {
            failed.push(index);
          }
        }
        return { set, failed };
      }
      const items = list(args);
      const current = live(args.grant, "remove");
      for (const cookie of items) {
        if (!hasExactKeys(cookie, ["name", "url"]) || !text(cookie.name) || typeof cookie.url !== "string" || !URL_PATTERN.test(cookie.url)) {
          throw new BridgeError("invalid", "Invalid cookie removal.");
        }
      }
      covered(current, items.map((cookie) => URL_PATTERN.exec(cookie.url)[1]));
      let removed = 0;
      for (const cookie of items) {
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
