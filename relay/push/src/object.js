// The relay's Durable Object (ADR 0176): the one instance, named "relay", that runs `handle` against its own SQLite
// database (store.js). All state is in one place and every request sees every earlier one, so the replay check and the
// rate limits are exact. It signs and sends to APNs from here; the APNs key is a set of Worker secrets.
import { createApns } from "./apns.js";
import { handle, internalError } from "./relay.js";
import { SqlStore } from "./store.js";

/** The caller's address, set by the Worker from `cf-connecting-ip`; whatever a client sends under it is replaced. */
export const CLIENT_HEADER = "heinzel-relay-client";
const PRUNE_SECONDS = 3600;
const seconds = () => Math.floor(Date.now() / 1000);

export class Relay {
  constructor(ctx, env, now = seconds) {
    this.ctx = ctx;
    this.env = env;
    this.now = now;
    this.store = new SqlStore(ctx.storage.sql, now);
    this.apns = createApns(env);
    this.pruning = false;
  }

  async fetch(request) {
    try {
      const client = request.headers.get(CLIENT_HEADER) || undefined;
      const headers = new Headers(request.headers);
      headers.delete(CLIENT_HEADER);
      const body = ["GET", "HEAD"].includes(request.method) ? undefined : await request.arrayBuffer();
      const answer = await handle(
        new Request(request.url, { method: request.method, headers, body }),
        {
          store: this.store,
          now: this.now,
          apns: this.apns,
          client,
          topic: this.env.APNS_TOPIC,
          widgets: this.env.WIDGET_PUSHES === "1",
        },
      );
      await this.#schedulePrune();
      return answer;
    } catch {
      return internalError();
    }
  }

  async #schedulePrune() {
    if (this.pruning) return;
    if ((await this.ctx.storage.getAlarm()) === null) await this.ctx.storage.setAlarm(Date.now() + PRUNE_SECONDS * 1000);
    this.pruning = true;
  }

  async alarm() {
    this.pruning = false;
    if (this.store.prune() > 0) {
      await this.ctx.storage.setAlarm(Date.now() + PRUNE_SECONDS * 1000);
      this.pruning = true;
    }
  }
}
