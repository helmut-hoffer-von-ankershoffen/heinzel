"""The public keys that may sign the channel file (`docs/CHANNEL_FILE.md`).

Each is a raw Ed25519 key in base64 under its name, the first 16 hex digits of the SHA-256 of those 32 bytes.
Only public keys belong here. Without one, the file is never asked for, and Beta and Dev are found as before.
With one, they depend on it: a valid file must be online before the release that ships the first key. To
replace a key, ship the new one beside the old, sign with both until every supported version knows the new one, then
remove the old one.
"""

KEYS: dict[str, str] = {}
