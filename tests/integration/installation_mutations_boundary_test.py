"""Physical dangling gate admission without installation or process actions."""

from pathlib import Path

import pytest

from heinzel.kernel.install import _installation_mutations

pytestmark = pytest.mark.integration


def test_dangling_gate_blocks_admission(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    gate = tmp_path / "pending"
    gate.symlink_to(tmp_path / "absent")
    monkeypatch.setattr(_installation_mutations, "installation_mutation_paths", lambda prefix, state: (gate,))
    assert _installation_mutations.installation_mutation_pending(tmp_path, tmp_path)
    gate.unlink()
    assert not _installation_mutations.installation_mutation_pending(tmp_path, tmp_path)
