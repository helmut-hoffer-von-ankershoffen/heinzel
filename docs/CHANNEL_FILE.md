# The channel file

**Not switched on yet:** hz ships no key for it (`_channel_keys.py` is empty), so it never asks for this file and finds
releases through GitHub and PyPI. The steps to switch it on are at the end of this page.

With a key, hz learns of a new release from one small signed file, before it asks PyPI or GitHub
([ADR 0114](adr/0114-green-main-releases-to-dev-and-acceptance-promotes-to-stable.md)). The release side writes it; this
page is the contract between the two. Beta and Dev need it; Stable only learns faster from it. The reader is `src/heinzel/modules/system/_channel_file.py`.

## Two addresses

1. `https://updates.heinzel.team/channels.json`, our own. hz follows no redirect there.
2. `https://github.com/helmut-hoffer-von-ankershoffen/heinzel/releases/download/channels/channels.json`

Both serve the same bytes, and neither is trusted: only the signature counts. hz asks the second when the first gives no
usable file, or one issued more than 24 hours ago, and takes the higher serial. If that one is older than 24 hours too,
hz also asks GitHub and PyPI as without the file and takes what is newer, so a file nobody renews hides nothing. Reading
one address takes at most 10 seconds in all. A problem at one address is not reported
while the other gives a usable file.

The second is the asset `channels.json` of a GitHub release with the tag `channels`, flagged as a pre-release and never Latest.
The tag is no version, so no lookup mistakes it for a release. Downloads of assets do not count toward the 60 requests an
hour GitHub's API allows an address.

## Envelope

```json
{
  "payload": "<base64 of the payload's exact bytes>",
  "signatures": [{ "key": "<16 hex digits>", "signature": "<base64 of the 64-byte Ed25519 signature>" }]
}
```

Base64 is the standard alphabet with padding, without line breaks. The signed bytes are the text `heinzel-channels-v1`,
one line feed (`0x0A`), then the payload's bytes. `key` is the first 16 hex digits of the SHA-256 of the raw 32-byte
public key. One valid signature by a key hz knows is enough. The whole file is at most 256 KiB.

## Payload

UTF-8 JSON:

```json
{
  "format": 1,
  "project": "heinzel",
  "serial": 1797940800,
  "issued_at": "2026-12-22T12:00:00Z",
  "expires_at": "2026-12-29T12:00:00Z",
  "channels": {
    "stable": null,
    "beta": {
      "version": "X.Y.Z",
      "published_at": "2026-12-22T11:58:00Z",
      "sha256": "<64 lowercase hex digits>",
      "mac": {
        "commit": "<40 lowercase hex digits>",
        "source_ref": "refs/tags/vX.Y.Z",
        "run_id": 1,
        "attempt": 1,
        "archives": {
          "native": { "name": "heinzel-desktop-swift-X.Y.Z-darwin-arm64.tar.gz", "sha256": "<64 hex>", "size": 5192598 },
          "electron": { "name": "heinzel-desktop-X.Y.Z-darwin-arm64.tar.gz", "sha256": "<64 hex>", "size": 118743913 }
        }
      },
      "plugins": { "heinzel-clock": { "version": "X.Y.Z", "sha256": "<64 hex>" } }
    },
    "dev": null
  },
  "earlier": [{ "version": "X.Y.ZrcN", "published_at": "2026-12-22T05:12:00Z", "sha256": "<64 lowercase hex digits>" }],
  "withdrawn": ["X.Y.Z.devN"]
}
```

| Field | Rule |
| --- | --- |
| `format`, `project` | exactly `1` and `heinzel` |
| `serial` | a whole number, higher in every file: the larger of the Unix time in seconds and the last serial plus 1 |
| `issued_at`, `expires_at` | with a time zone; at most 14 days apart. Use 7 days and write a new file every day |
| `channels.stable` | the accepted release that is GitHub's Latest, or `null`; may be left out |
| `channels.beta` | the newest accepted `X.Y.Z` that is not Stable yet, or `null` |
| `channels.dev` | the newest accepted release before Stable: a build `X.Y.Z.devN`, `X.Y.ZrcN` or candidate; or `null` |
| `version` | in the file form: `X.Y.Z.devN`, never `X.Y.Z-dev.N` |
| `published_at` | when GitHub published it, with a time zone |
| `sha256` | of the release's wheel `heinzel-<version>-py3-none-any.whl` |
| `mac` | the Mac app, once the release side proved these bytes; may be left out, and is never used for a `.devN` |
| `mac.source_ref` | `refs/heads/main` or `refs/tags/v<version>` |
| `mac.archives` | each with exactly the name shown, its digest and a size from 1 byte to 256 MiB; `electron` only for a release that still had a Mac Electron app |
| `plugins` | our own plugins only: the newest final version that works with this release, and its wheel on PyPI |
| `earlier` | accepted releases before those of the channels and above Stable, for who set a minimum age; may be left out |
| `withdrawn` | versions nobody may get any more; none of them may be offered in the same file |

A draft alone is no withdrawal: a candidate that was put aside for newer ones is not in the file while it is a draft, and
may be in it again once it is published again. It is withdrawn when its tag is gone or its wheel on PyPI is yanked.

Withdrawn versions are also listed on `main` in `scripts/withdrawn_versions.json`; the workflow warns when one is missing
there. `withdrawn` may be left out. A field that breaks its rule makes the whole file unusable. There is no address in the file: hz builds it from its own fixed repository and the release's
tag `v<version>`. hz ignores fields it does not know, so later files can say more.

**The Mac app.** With `mac`, the installer checks the signature and the digest of what it downloaded; it asks neither
GitHub's API nor the GitHub CLI. Without it, or without a usable file, it proves the release itself. A download that
differs from the signed digest is refused; no other way is tried.

**Plugins.** hz takes the map of the newest release its channel offers, so a channel with `null` takes Stable's. While
the named version is installed, PyPI is not asked. For a newer one it is, and must have the named wheel. A plugin that is
not named is asked for on PyPI as before; it never means that the plugin is gone.

## Signing step

1. Run after a release is public and accepted, after a withdrawal, and once a day. Run one at a time.
2. Read the present file and verify it: the new `serial` is the larger of the Unix time and its serial plus 1. Stop if
   it is there and does not verify. A serial more than 10 minutes ahead of the clock is refused by hz.
3. Take each digest from the uploaded asset, and compare it with the release's `acceptance.json` (`wheel_sha256`).
4. Serialize the payload once, sign those bytes, and put the same bytes into the envelope. In Python this is:

   ```python
   payload = json.dumps(content).encode()
   signature = key.sign(b"heinzel-channels-v1\n" + payload)
   envelope = {
       "payload": base64.b64encode(payload).decode(),
       "signatures": [{"key": key_name, "signature": base64.b64encode(signature).decode()}],
   }
   ```

5. Upload it as `channels.json`, replacing the old asset, then download it again and verify it.

The private key is a PKCS #8 PEM file (`openssl genpkey -algorithm ed25519`). It lives only in the secret
`HEINZEL_CHANNEL_KEY` of the environment `release-channel`, which admits the branch `main` alone.

### Two keys

hz ships two public keys from the start, and a signature by either counts: the one in use, and a spare whose private half
is kept offline. Each public key (32 raw bytes in base64) goes into `src/heinzel/modules/system/_channel_keys.py` under
its 16 digits. Two secrets, two places: losing one never stops updates and never needs a hurried release.

A change of keys touches three places together: the secret, the repository variable `CHANNEL_PUBLIC_KEYS` (the public keys
in base64, separated by a blank; the release tail and the promotion verify the file with them) and `_channel_keys.py`.

Start in this order:

1. Make both keys, and store the first as the secret above and the second offline.
2. Put a valid file online, signed with the first key, and let the daily run renew it.
3. Ship the release that contains both public keys.

Until step 3 hz never asks for the file. From then on Beta and Dev depend on it, so a daily run that fails needs an
alarm: an expired file stops their updates.

When the key in use is lost or stolen: make the spare the secret, remove the old `channels.json` (the signer stops at a
file it can't verify), sign the next one with the spare alone, and ship a release without the old key and with a new spare. Until that release is installed, the stolen key still counts there. It can
name only genuine, accepted releases, and hold back new files with a serial number of at most 10 minutes ahead.

## What hz refuses

| Attack or fault | What stops it |
| --- | --- |
| Changed content, an unknown signer | the signature |
| An older file served again | a serial number lower than the highest seen, or the same one with other content |
| A serial number that would lock out later files | more than 10 minutes ahead of the clock is refused |
| New files kept away | the expiry |
| Another wheel under a genuine version | the file, `acceptance.json` and the downloaded bytes must name the same digest |
| Missing, malformed or expired | nothing is taken from it |

hz then stays on its version and says why. It never falls back to a way that checks less. With a valid file it takes the
newer of what the file names and Stable, which GitHub's Latest and PyPI vouch for. Someone can always go to Stable, which
does not read the file.

The highest serial number is kept in the cache folder, one for all keys: a file with one signature cut out is still the
same old file. Whoever empties the folder can be shown an older file again, but only until that one expires. While the
number can't be read, or is damaged, no file is used and `hz system doctor` says so. Only a person ends that: after damage
`hz system update` says it, keeps the old note beside the new one and starts again from today's file; a note that can't be
read may be fine, so it is never put aside, and the message names the file.

**What this does not stop:** a leaked key alone cannot bring in another wheel or Mac app, and neither can write access to
the releases alone. Someone who has both can bring in another wheel; hz does not check the wheel's build attestation.

The Mac app has a third lock, whatever vouched for the download: hz installs only an app signed with this project's
Developer ID and notarized by Apple. It needs no network for that. In return it does not check GitHub's attestation of an
app the file names.

Both sides test against the same files in `tests/fixtures/channel_file/`; change them on both sides or not at all.
