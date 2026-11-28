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
one per line. Limits are in `src/relay.js`; a refused request answers 429 with `Retry-After`.

The APNs key is Production-only and topic-specific (`APNS_TOPIC`, `team.heinzel.apple`): the relay accepts only
`production` routes of that topic. TestFlight and App Store builds receive pushes; Debug and development builds use
the APNs sandbox and can't, until a separate sandbox key is added.

## Test

```sh
node --test test/*.test.js
```

No dependencies: the Worker uses only Web APIs (WebCrypto Ed25519 and ECDSA P-256, `fetch`).

## Deploy (the owner, once)

1. The APNs auth key (Production, topic `team.heinzel.apple`) exists on the Mini, outside this repository; never
   commit it.
2. In Cloudflare, create a KV namespace and put its id into `wrangler.toml`.
3. `wrangler secret put APNS_KEY` (the `.p8` file's contents), `APNS_KEY_ID`, `APNS_TEAM_ID`.
4. `wrangler deploy`, which serves `push.heinzel.team`.
5. Send one push to a TestFlight build and check that APNs accepts the Worker's HTTP/2 request. If it
   does not, run the same code in a small container instead.
