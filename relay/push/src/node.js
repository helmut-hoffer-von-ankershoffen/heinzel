// The relay as a small Node service (ADR 0176), for when a Cloudflare Worker can't reach APNs: Cloudflare documents
// Worker subrequests over HTTP/1.1, and APNs takes HTTP/2 only. The same `handle` and `createApns` run here; only
// the platform differs: a private JSON file for routing and limits, and node:http2 for APNs.
import { mkdirSync, readFileSync, renameSync, writeFileSync } from "node:fs";
import { createServer } from "node:http";
import { connect } from "node:http2";
import { dirname, join } from "node:path";
import { createApns } from "./apns.js";
import { handle, internalError, MAX_BODY } from "./relay.js";

/** Keys counted or remembered only for minutes: kept in memory, never written (limits and seen signatures). */
const EPHEMERAL = /^(limit|seen):/;

/**
 * A KV-shaped store: routes and install keys in one 0600 JSON file, written atomically when they change; counters in
 * memory. Bounded by the relay's own limits (routes per install, enrolments per address, expiry), and every write
 * drops what expired, so the file holds only live routing.
 */
export class FileStore {
  constructor(path, clock = () => Math.floor(Date.now() / 1000)) {
    this.path = path;
    this.clock = clock;
    this.memory = new Map();
    // Memory entries by the minute they expire in: whole minutes are dropped at once, at most once a second, so a
    // write never walks the map (the relay's own limits bound how many entries a minute can hold).
    this.buckets = new Map();
    this.pruned = 0;
    mkdirSync(dirname(path), { recursive: true, mode: 0o700 });
    try {
      this.values = JSON.parse(readFileSync(path, "utf8"));
    } catch {
      this.values = {};
    }
  }
  #save() {
    const now = this.clock();
    for (const [key, entry] of Object.entries(this.values)) if (entry.expires && entry.expires <= now) delete this.values[key];
    const partial = join(dirname(this.path), `.${process.pid}.relay.json`);
    writeFileSync(partial, JSON.stringify(this.values), { mode: 0o600 });
    renameSync(partial, this.path);
  }
  #prune() {
    const now = this.clock();
    if (now === this.pruned) return;
    this.pruned = now;
    const minute = Math.floor(now / 60);
    for (const [bucket, keys] of this.buckets) {
      if (bucket >= minute) continue;
      for (const key of keys) {
        const entry = this.memory.get(key);
        if (entry && entry.expires <= now) this.memory.delete(key);
      }
      this.buckets.delete(bucket);
    }
  }
  #table(key) {
    return EPHEMERAL.test(key) ? this.memory : null;
  }
  async get(key) {
    const memory = this.#table(key);
    const entry = memory ? memory.get(key) : this.values[key];
    if (!entry) return null;
    if (entry.expires && entry.expires <= this.clock()) {
      if (memory) memory.delete(key);
      else delete this.values[key];
      return null;
    }
    return entry.value;
  }
  async put(key, value, options = {}) {
    const entry = { value, expires: options.expirationTtl ? this.clock() + options.expirationTtl : undefined };
    const memory = this.#table(key);
    if (memory) {
      this.#prune();
      memory.set(key, entry);
      const bucket = Math.floor((entry.expires ?? this.clock() + 60) / 60);
      let keys = this.buckets.get(bucket);
      if (!keys) this.buckets.set(bucket, (keys = new Set()));
      keys.add(key);
      return;
    }
    this.values[key] = entry;
    this.#save();
  }
  async delete(key) {
    const memory = this.#table(key);
    if (memory) memory.delete(key);
    else if (key in this.values) {
      delete this.values[key];
      this.#save();
    }
  }
}

/** A fetch over HTTP/2, which APNs requires; one connection per origin, reused. */
export function http2Fetcher() {
  const sessions = new Map();
  const session = (origin) => {
    let found = sessions.get(origin);
    if (!found || found.closed || found.destroyed) {
      found = connect(origin);
      found.on("error", () => sessions.delete(origin));
      found.on("close", () => sessions.delete(origin));
      sessions.set(origin, found);
    }
    return found;
  };
  const fetcher = (url, init) =>
    new Promise((resolve, reject) => {
      const target = new URL(url);
      const stream = session(target.origin).request({
        ":method": init.method,
        ":path": target.pathname,
        ...init.headers,
      });
      const chunks = [];
      let status = 0;
      stream.on("response", (headers) => {
        status = Number(headers[":status"]);
      });
      stream.on("data", (chunk) => chunks.push(chunk));
      stream.on("end", () => resolve(new Response(chunks.length ? Buffer.concat(chunks) : null, { status })));
      stream.on("error", reject);
      stream.setTimeout(10_000, () => stream.close());
      stream.end(init.body);
    });
  fetcher.close = () => {
    for (const found of sessions.values()) found.close();
    sessions.clear();
  };
  return fetcher;
}

/**
 * The caller's address for the enrolment limit: the socket's, or behind a trusted proxy the right-most
 * `X-Forwarded-For` entry, the one that proxy appended (entries to its left are the client's own claims).
 */
export function clientAddress(incoming, trustProxy) {
  const header = incoming.headers["x-forwarded-for"];
  if (trustProxy && typeof header === "string") {
    const last = header.split(",").at(-1)?.trim();
    if (last) return last;
  }
  return incoming.socket.remoteAddress;
}

/** The HTTP server: each request becomes a Web Request for `handle`; nothing it receives can end the process. */
export function relayServer({ store, apns, now = () => Math.floor(Date.now() / 1000), topic, trustProxy = false }) {
  const send = async (outgoing, answer) => {
    outgoing.writeHead(answer.status, Object.fromEntries(answer.headers));
    outgoing.end(Buffer.from(await answer.arrayBuffer()));
  };
  return createServer(async (incoming, outgoing) => {
    try {
      const chunks = [];
      let size = 0;
      for await (const chunk of incoming) {
        size += chunk.length;
        if (size > MAX_BODY) {
          outgoing.writeHead(413, { "content-type": "application/json" }).end('{"error":"body too large"}');
          return;
        }
        chunks.push(chunk);
      }
      const headers = new Headers();
      for (const [name, value] of Object.entries(incoming.headers))
        if (typeof value === "string") headers.set(name, value);
      const request = new Request(`https://relay.invalid${incoming.url}`, {
        method: incoming.method,
        headers,
        body: ["GET", "HEAD"].includes(incoming.method) ? undefined : Buffer.concat(chunks),
      });
      await send(outgoing, await handle(request, { store, now, apns, topic, client: clientAddress(incoming, trustProxy) }));
    } catch {
      if (!outgoing.headersSent) await send(outgoing, internalError()).catch(() => outgoing.destroy());
      else outgoing.destroy();
    }
  });
}

if (import.meta.url === `file://${process.argv[1]}`) {
  const env = process.env;
  const apns = createApns(
    { APNS_KEY: env.APNS_KEY, APNS_KEY_ID: env.APNS_KEY_ID, APNS_TEAM_ID: env.APNS_TEAM_ID },
    http2Fetcher(),
  );
  const store = new FileStore(env.RELAY_STATE ?? "/data/relay.json");
  relayServer({ store, apns, topic: env.APNS_TOPIC, trustProxy: env.TRUST_PROXY === "1" }).listen(
    Number(env.PORT ?? 8080),
  );
}
