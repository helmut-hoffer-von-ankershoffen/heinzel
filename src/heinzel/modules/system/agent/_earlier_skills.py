"""Digests of the skill folders of every published hz version, made by scripts/skill_digests.py."""

EARLIER: dict[str, frozenset[str]] = {
    "hz": frozenset(
        {
            "39996d02fc013c213556195480bfffee0948e6c35c30787e8fbab822cd2ee766",
            "76534bc6ed00a58f50250fd6100c01b43595a0554e7e54e8b7d4f30b773c4490",
            "7c8dffb2f6842104257051afdd1fafce2457cb36a6c7717dd8758b013a0db16b",
            "990bc9024bede2d0d85c086ef77f486eaea4fcddf05d338d7bf7e767a80f0b6e",
            "cf06aff708d24bea8e3bf010ea9100cb6aa32a9bf703cb07ccead6774ad7c85f",
            "f18f34345ad1065f6aaf41d2b94fec6b0d20f0e0cea798bca1cf27d269c3137b",
            "f49cb084502c589ec9f28aa5a5b9b84062dcb0f0cdcea6b2e6dbf3373a88e784",
        }
    ),
    "hz-init": frozenset(
        {
            "2d14644fef02db9651493937a5f9720ba61a7f57b2ef18c76e8636151a6605fc",
            "4fa882e5adb3671a85cdd905140a48a18a8c4d3d59fe96c67eb1880c356c734f",
            "614dbfa44dbe76591a9fd365e9c3c72f53210b085038bec4eda2ffff4960741a",
            "7453c36d0483a5f9a6859544d449956dc70f74a537f3d4cd9de56668e026ef34",
            "a17f84b233926ea93a5de165733dbfabf9c58cee85568857d86a79abfe8f1f08",
            "a53a5f7d9f5b656d63481d4f98e7a937685fed5d56e5e039ef6744378015597c",
        }
    ),
    "hz-uninstall": frozenset(
        {
            "b6f649764c28b48d11e1a64b68890b0ffed6c85ca6479333a32038bf6d435137",
            "e828486f7facf67ae31a3b49cacd8243c147aeedf78c647330c6b40925017b9a",
            "fd52398357000889869ed83e3e1d1b2033c76253a627314dd8c3172dd1e3f593",
        }
    ),
}
