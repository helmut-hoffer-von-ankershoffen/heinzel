# Heinzel push relay

The only holder of the APNs auth key for the Heinzel apps ([ADR 0176](../../docs/adr/0176-push-notices-through-a-heinzel-relay-end-to-end-encrypted.md)).
Each hz install enrols an Ed25519 key, registers its devices' APNs tokens under random route ids, and sends only
HPKE ciphertext. The relay stores route → install, token, environment and topic, and nothing else; it keeps no logs.

| Request | What it does |
| --- | --- |
| `POST /v1/installs` `{public_key}` | Enrols an install, signed by that key; the id is a digest of the key |
| `PUT /v1/routes/{route}` `{token, environment, topic}` | Registers or rotates a device's APNs token |
| `DELETE /v1/routes/{route}` | Unregisters it |
| `POST /v1/push` `{route, ciphertext, collapse, kind}` | `alert` (placeholder text, `mutable-content`) or `background` |
| `POST /v1/widget-pushes` `{route}` | Makes a device's widgets look again; not with `WIDGET_PUSHES = "0"` |

Every request is signed: headers `Heinzel-Install`, `Heinzel-Timestamp` (Unix seconds, within five minutes) and
`Heinzel-Signature`, Ed25519 over `heinzel-push-v1`, the method, the path, the timestamp and the body's hex SHA-256,
one per line, in canonical base64url, each signature accepted once (hz puts a fresh nonce in every body). Limits are in `src/relay.js`: at
most 20 routes per install, route writes and pushes rate-limited (429 with `Retry-After`), routes expiring after 60
days and install keys after 90 unless registered again. The relay never throws; anything unexpected answers 500.

The APNs key is Production-only and topic-specific (`APNS_TOPIC`, `team.heinzel.apple`): the relay accepts only
`production` routes of that topic. TestFlight and App Store builds receive pushes; Debug and development builds use
the APNs sandbox and can't, until a separate sandbox key is added.

### Widgets

On in `wrangler.toml`. With `WIDGET_PUSHES = "0"` the relay refuses a widget's route and doesn't know the path. A device may
have a second route, with the token Apple gives its widgets and the topic `APNS_TOPIC.push-type.widgets`. The push to it
is always `{"aps": {"content-changed": true}}`: no ciphertext, no card, no count, no name. The relay and Apple learn
only when something changed on a device. At most one a minute and 100 a day go to a device, 500 a day from an install
and 2,000 a day from all of them, counted apart from the notices, which keep all of theirs. An install none of whose
widget pushes Apple took yet gets five a day, and all of these together 200, so made-up tokens never use up what real
devices need; the relay keeps one mark that an install is past that. A route keeps its topic. The APNs key must serve that
topic before Apple takes such a push; no app registers a widget's route yet.

## Test

```sh
node --test test/*.test.js
```

No dependencies: Web APIs (WebCrypto Ed25519 and ECDSA P-256, `fetch`) and, in the container, Node's own modules.

## Where it runs

**Worker** (supported; `wrangler.toml`, `src/worker.js`, `src/object.js`, `src/store.js`) at `push.heinzel.team`. A
throwaway Worker deployed on 2026-12-05 reached APNs: 4 of 4 requests answered `403 InvalidProviderToken`, APNs' own
answer to a test token, so a Worker's `fetch` gets through to APNs despite Cloudflare documenting subrequests over
HTTP/1.1. The Worker only caps the body (read as a stream, cancelled past 4 KB) and passes the request, with the
caller's `cf-connecting-ip`, to one SQLite-backed Durable Object named `relay`. That object runs `handle` against its
own SQLite table: all state in one place, each storage call synchronous, so the replay check and the rate limits are
exact. Enrolments are counted per IPv4 address or per IPv6 /64. An hourly alarm deletes expired rows. Only the custom
domain serves it (`workers_dev` and preview URLs off); observability, logs, Logpush and Issues are off, and the
sources contain no `console`.

It fits the Workers Free plan, which offers only SQLite-backed Durable Objects
([pricing](https://developers.cloudflare.com/durable-objects/platform/pricing/): 100,000 Durable Object requests,
100,000 rows written and 5 million rows read a day, 5 GB stored). One push writes five rows (request count, seen
signature, three push counters) and deletes them later, about ten billed row writes, so the free plan carries
roughly 10,000 pushes a day.

**Container** (`Dockerfile`, `src/node.js`), the fallback: the same `handle` and `createApns`, with `node:http2` for
APNs and a private JSON file for routing (`RELAY_STATE`, default `/data/relay.json`, on a volume), counters in memory.
Put TLS in front of it; set `TRUST_PROXY=1` only when that proxy sets `X-Forwarded-For`.

## Deploy (the owner, once)

1. The APNs auth key (Production, topic `team.heinzel.apple`) stays in `~/.appstoreconnect/apns` on the Mini, next to
   `apns.env`; never commit it.
2. `push.heinzel.team` must have no DNS record of its own: a Custom Domain can't be created over a CNAME. Delete any
   record and any Redirect Rule or Page Rule for that host in the `heinzel.team` zone first.
3. `npx wrangler@4 login`, then `./deploy.sh`: runs the tests, `wrangler deploy` (creates the Worker, the Durable
   Object class through its migration, and the Custom Domain with its DNS record and certificate), then sets
   `APNS_KEY`, `APNS_KEY_ID` and `APNS_TEAM_ID` from `~/.appstoreconnect/apns`, piped on stdin, never printed.
   `./deploy.sh deploy` and `./deploy.sh secrets` run one half.
4. Send one push to a TestFlight build and check it arrives.

### How the Worker was deployed

Not with `deploy.sh`: with the signed-in `cf` CLI (`cf deploy`), from a `cloudflare.config.ts` converted by hand from
`wrangler.toml` in a scratch directory. That file is not in this repository: `wrangler.toml` stays the one config of
record, so convert it again after changing it. `deploy.sh` uses wrangler, which has its own sign-in; it does not use
`cf`'s. With `cf`, the three secrets are set by `cf workers secrets bulk --worker heinzel-push-relay --secrets @FILE`.
