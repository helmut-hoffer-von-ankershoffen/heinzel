// The APNs sender: an ES256 provider token signed with the APNs auth key the Worker holds as a secret
// (APNS_KEY, APNS_KEY_ID, APNS_TEAM_ID), reused for 50 minutes as Apple asks (at most one new token every 20 minutes,
// each valid for an hour), and one HTTP request per push to the host of the route's environment. The relay accepts
// production routes only (relay.js); the sandbox host stays for a sandbox key added later.
import { b64url } from "./relay.js";

const HOSTS = { production: "https://api.push.apple.com", sandbox: "https://api.sandbox.push.apple.com" };
const REUSE_SECONDS = 50 * 60;
const encoder = new TextEncoder();

function pkcs8(pem) {
  // The .p8 file as Apple gives it (PEM armour around base64 PKCS #8), or the base64 alone.
  const base64 = pem.replace(/-----[A-Z ]+-----/g, "").replace(/\s+/g, "");
  return Uint8Array.from(atob(base64), (char) => char.charCodeAt(0));
}

/** `apns(request)` → `{status, reason}`; `fetcher` and `clock` (seconds) are the platform's, replaced in tests. */
export function createApns(env, fetcher = fetch, clock = () => Math.floor(Date.now() / 1000)) {
  let cached = null;
  async function token(now) {
    if (cached && now - cached.at < REUSE_SECONDS) return cached.jwt;
    const key = await crypto.subtle.importKey("pkcs8", pkcs8(env.APNS_KEY), { name: "ECDSA", namedCurve: "P-256" }, false, [
      "sign",
    ]);
    const header = b64url(encoder.encode(JSON.stringify({ alg: "ES256", kid: env.APNS_KEY_ID })));
    const claims = b64url(encoder.encode(JSON.stringify({ iss: env.APNS_TEAM_ID, iat: now })));
    const signature = await crypto.subtle.sign({ name: "ECDSA", hash: "SHA-256" }, key, encoder.encode(`${header}.${claims}`));
    cached = { at: now, jwt: `${header}.${claims}.${b64url(signature)}` };
    return cached.jwt;
  }
  return async function apns(request) {
    if (!env.APNS_KEY || !env.APNS_KEY_ID || !env.APNS_TEAM_ID) return { status: 503, reason: "NotConfigured" };
    const host = HOSTS[request.environment];
    if (!host) return { status: 400, reason: "BadEnvironment" };
    let response;
    try {
      response = await fetcher(`${host}/3/device/${request.token}`, {
        method: "POST",
        headers: { ...request.headers, authorization: `bearer ${await token(clock())}`, "content-type": "application/json" },
        body: JSON.stringify(request.payload),
      });
    } catch {
      return { status: 502, reason: "Transport" }; // a reset, GOAWAY or timeout: never thrown to the relay
    }
    let reason;
    if (response.status !== 200) {
      try {
        reason = String((await response.json()).reason ?? "") || undefined;
      } catch {
        reason = undefined;
      }
    }
    if (reason === "ExpiredProviderToken" || reason === "InvalidProviderToken") cached = null; // sign anew next time
    return { status: response.status, reason };
  };
}
