// The Cloudflare Worker entry of the push relay (ADR 0176): KV for routing and limits, the APNs key as secrets.
import { createApns } from "./apns.js";
import { handle } from "./relay.js";

let apns = null;

export default {
  async fetch(request, env) {
    apns ??= createApns(env);
    return handle(request, {
      store: env.RELAY,
      now: () => Math.floor(Date.now() / 1000),
      apns,
      client: request.headers.get("cf-connecting-ip") ?? undefined,
      topic: env.APNS_TOPIC,
    });
  },
};
