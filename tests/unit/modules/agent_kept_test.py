"""S5: an edited skill folder is moved aside and named, never deleted; an untouched one is simply replaced."""

import pytest

from heinzel import Progress
from heinzel.modules.system.agent._models import AgentSettings
from heinzel.modules.system.agent._service import AgentService

pytestmark = pytest.mark.unit


@pytest.fixture
def world(tmp_path):
    shipped = tmp_path / "shipped"
    (shipped / "demo").mkdir(parents=True)
    (shipped / "demo/SKILL.md").write_text("---\nname: demo\ndescription: d\n---\nv1\n")
    return (
        shipped,
        tmp_path / "agents",
        lambda: AgentService(AgentSettings(skill_dirs=[tmp_path / "agents"]), Progress(), skills_dir=shipped),
    )


def test_an_edited_folder_is_kept_and_named(world):
    _, base, service = world
    service().install()
    (base / "demo/SKILL.md").write_text("mine\n")
    (base / "demo/notes.md").write_text("notes\n")
    [one] = service().install()
    assert one.kept is not None
    assert one.kept.parent == base.with_name("agents-kept")
    assert (one.kept / "notes.md").read_text() == "notes\n"
    assert "v1" in (base / "demo/SKILL.md").read_text()
    assert [p.name for p in base.iterdir()] == ["demo"]  # no coding agent sees a second skill


def test_an_untouched_copy_is_replaced_without_a_copy_also_after_the_skill_changed(world):
    shipped, base, service = world
    service().install()
    (base / "demo/.DS_Store").write_bytes(b"x")
    (shipped / "demo/SKILL.md").write_text("---\nname: demo\ndescription: d\n---\nv2\n")
    [one] = service().install()
    assert one.kept is None
    assert not base.with_name("agents-kept").exists()
    assert "v2" in (base / "demo/SKILL.md").read_text()


def test_replace_and_uninstall_keep_what_hz_did_not_make(world):
    _, base, service = world
    (base / "demo").mkdir(parents=True)
    (base / "demo/SKILL.md").write_text("mine\n")
    [one] = service().install(replace=True)
    assert (one.kept / "SKILL.md").read_text() == "mine\n"
    (base / "demo/SKILL.md").write_text("mine again\n")
    [gone] = service().uninstall()
    assert (gone.kept / "SKILL.md").read_text() == "mine again\n"
    assert not (base / "demo").exists()
