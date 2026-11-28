// The relay as a small Node service (ADR 0176), for when a Cloudflare Worker can't reach APNs: Cloudflare documents
// Worker subrequests over HTTP/1.1, and APNs takes HTTP/2 only. The same `handle` and `createApns` run here; only
// the platform differs: a private JSON file for routing and limits, and node:http2 for APNs.
import { mkdirSync, readFileSync, renameSync, writeFileSync } from "node:fs";
import { createServer } from "node:http";
import { connect } from "node:http2";
import { dirname, join } from "node:path";
import { createApns } from "./apns.js";
import { handle, MAX_BODY } from "./relay.js";

/** A KV-shaped store in one 0600 JSON file, written atomically; expired entries are dropped when read. */
export class FileStore {
  constructor(path, clock = () => Math.floor(Date.now() / 1000)) {
    this.path = path;
    this.clock = clock;
    mkdirSync(dirname(path), { recursive: true, mode: 0o700 });
    try {
      this.values = JSON.parse(readFileSync(path, "utf8"));
    } catch {
      this.values = {};
    }
  }
  #save() {
    const partial = join(dirname(this.path), `.${process.pid}.relay.json`);
    writeFileSync(partial, JSON.stringify(this.values), { mode: 0o600 });
    renameSync(partial, this.path);
  }
  async get(key) {
    const entry = this.values[key];
    if (!entry) return null;
    if (entry.expires && entry.expires <= this.clock()) {
      delete this.values[key];
      this.#save();
      return null;
    }
    return entry.value;
  }
  async put(key, value, options = {}) {
    this.values[key] = { value, expires: options.expirationTtl ? this.clock() + options.expirationTtl : undefined };
    this.#save();
  }
  async delete(key) {
    delete this.values[key];
    this.#save();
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

/** The HTTP server: each request becomes a Web Request for `handle`. Behind a proxy, set TRUST_PROXY=1. */
export function relayServer({ store, apns, now = () => Math.floor(Date.now() / 1000), topic, trustProxy = false }) {
  return createServer(async (incoming, outgoing) => {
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
    for (const [name, value] of Object.entries(incoming.headers)) if (typeof value === "string") headers.set(name, value);
    const forwarded = trustProxy ? String(incoming.headers["x-forwarded-for"] ?? "").split(",")[0].trim() : "";
    const request = new Request(`https://relay.invalid${incoming.url}`, {
      method: incoming.method,
      headers,
      body: ["GET", "HEAD"].includes(incoming.method) ? undefined : Buffer.concat(chunks),
    });
    const answer = await handle(request, {
      store,
      now,
      apns,
      topic,
      client: forwarded || incoming.socket.remoteAddress,
    });
    outgoing.writeHead(answer.status, Object.fromEntries(answer.headers));
    outgoing.end(Buffer.from(await answer.arrayBuffer()));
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
