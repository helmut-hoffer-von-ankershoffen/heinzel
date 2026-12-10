// The Cloudflare Worker of the push relay (ADR 0176), at push.heinzel.team. It only caps the body while streaming and
// hands the request, with the caller's address, to the one Durable Object (object.js) that runs the relay. No logs, no
// traces (wrangler.toml). The main module exports only handlers and classes, as the runtime requires.
import { CLIENT_HEADER } from "./object.js";
import { internalError, readBody, tooLarge } from "./relay.js";

export { Relay } from "./object.js";

export default {
  async fetch(request, env) {
    try {
      const body = await readBody(request);
      if (body === null) return tooLarge();
      const headers = new Headers(request.headers);
      headers.set(CLIENT_HEADER, request.headers.get("cf-connecting-ip") ?? "");
      headers.delete("content-length");
      const relay = env.RELAY.get(env.RELAY.idFromName("relay"));
      return await relay.fetch(
        new Request(request.url, {
          method: request.method,
          headers,
          body: ["GET", "HEAD"].includes(request.method) ? undefined : body,
        }),
      );
    } catch {
      return internalError(); // never a stack trace, never the request
    }
  },
};
