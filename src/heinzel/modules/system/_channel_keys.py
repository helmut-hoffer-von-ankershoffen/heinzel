"""The public keys that may sign the channel file (`docs/CHANNEL_FILE.md`).

Each is a raw Ed25519 key in base64 under its name, the first 16 hex digits of the SHA-256 of those 32 bytes.
Only public keys belong here: from the first release with keys on, the one in use and a spare whose private half is kept
offline. A signature by either counts. Without any, the file is never asked for, and Beta and Dev are found as before.
With them, they depend on it: a valid file must be online before the release that ships the first keys.

To replace a key, ship a release without it and with a new spare. Until it is installed, the old key still counts.
"""

KEYS: dict[str, str] = {}
