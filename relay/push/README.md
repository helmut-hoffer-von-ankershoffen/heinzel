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

Every request is signed: headers `Heinzel-Install`, `Heinzel-Timestamp` (Unix seconds, within five minutes) and
`Heinzel-Signature`, Ed25519 over `heinzel-push-v1`, the method, the path, the timestamp and the body's hex SHA-256,
one per line, in canonical base64url, each signature accepted once (hz puts a fresh nonce in every body). Limits are in `src/relay.js`: at
most 20 routes per install, route writes and pushes rate-limited (429 with `Retry-After`), routes expiring after 60
days and install keys after 90 unless registered again. The relay never throws; anything unexpected answers 500.

The APNs key is Production-only and topic-specific (`APNS_TOPIC`, `team.heinzel.apple`): the relay accepts only
`production` routes of that topic. TestFlight and App Store builds receive pushes; Debug and development builds use
the APNs sandbox and can't, until a separate sandbox key is added.

## Test

```sh
node --test test/*.test.js
```

No dependencies: Web APIs (WebCrypto Ed25519 and ECDSA P-256, `fetch`) and, in the container, Node's own modules.

## Where it runs

APNs accepts HTTP/2 only. Cloudflare documents Worker subrequests to an origin over HTTP/1.1
([Workers changelog, 2019-09-19](https://developers.cloudflare.com/workers/platform/changelog/historical-changelog/)),
and its "HTTP/2 to Origin" setting covers proxied zones' origins, not a Worker's `fetch` to a third-party host. Until
a test push from a deployed Worker shows APNs accepting it, plan on the container:

- **Container** (`Dockerfile`, `src/node.js`): the same `handle` and `createApns`, with `node:http2` for APNs and a
  private JSON file for routing and limits (`RELAY_STATE`, default `/data/relay.json`, on a volume). Put TLS in front
  of it for `push.heinzel.team`; set `TRUST_PROXY=1` only when that proxy sets `X-Forwarded-For`.
- **Worker** (`wrangler.toml`, `src/worker.js`): not supported. Besides the HTTP/2 question, KV is eventually
  consistent, so its rate limits and replay check are approximate. The container is the supported deployment.

## Deploy (the owner, once)

1. The APNs auth key (Production, topic `team.heinzel.apple`) exists on the Mini, outside this repository; never
   commit it.
2. Container: build the image, run it with the secrets `APNS_KEY` (the `.p8` contents), `APNS_KEY_ID`,
   `APNS_TEAM_ID`, `APNS_TOPIC=team.heinzel.apple` and a volume at `/data`, behind TLS at `push.heinzel.team`.
   Worker instead: create a KV namespace, put its id into `wrangler.toml`, `wrangler secret put` the three secrets,
   `wrangler deploy`.
3. Send one push to a TestFlight build and check it arrives.
