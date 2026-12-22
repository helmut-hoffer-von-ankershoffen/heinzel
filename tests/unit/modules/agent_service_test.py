import pytest

from heinzel import HeinzelError, Progress
from heinzel.modules.system.agent import AgentService, AgentSettings
from heinzel.modules.system.agent import _service as service_module
from heinzel.modules.system.agent._service import parse_frontmatter

pytestmark = pytest.mark.unit

SKILL = "---\nname: demo\ndescription: Do the demo thing. Use when asked.\n---\n\n# Demo\n"


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        (SKILL, {"name": "demo", "description": "Do the demo thing. Use when asked."}),
        ("no frontmatter", {}),
        ("---\nname: unterminated\n", {}),
        ("---\nname: x\n  nested: ignored\nurl: https://a:b\n---\n", {"name": "x", "url": "https://a:b"}),
    ],
)
def test_parse_frontmatter(text, expected):
    assert parse_frontmatter(text) == expected


@pytest.fixture
def skills_dir(tmp_path):
    root = tmp_path / "skills"
    (root / "demo").mkdir(parents=True)
    (root / "demo" / "SKILL.md").write_text(SKILL, encoding="utf-8")
    (root / "demo" / "references").mkdir()
    (root / "demo" / "references" / "notes.md").write_text("notes", encoding="utf-8")
    return root


def test_lists_skills(skills_dir):
    [skill] = AgentService(AgentSettings(), Progress(), skills_dir=skills_dir).skills()
    assert (skill.name, skill.path) == ("demo", skills_dir / "demo")


def test_install_copies_skills_into_every_directory_and_replaces_the_copies_hz_made(skills_dir, tmp_path):
    targets = [tmp_path / "claude", tmp_path / "other"]
    service = AgentService(AgentSettings(skill_dirs=targets), Progress(), skills_dir=skills_dir)
    service.install()
    stale = targets[0] / "demo" / "stale.md"
    stale.write_text("old", encoding="utf-8")

    installed = service.install()

    assert [i.target for i in installed] == [targets[0] / "demo", targets[1] / "demo"]
    assert (targets[1] / "demo" / "references" / "notes.md").is_file()
    assert not stale.exists()


def _own_folder(target):
    own = target / "demo"
    own.mkdir(parents=True)
    (own / "SKILL.md").write_text("my own notes\n", encoding="utf-8")
    (own / "work.md").write_text("an afternoon of work\n", encoding="utf-8")
    return own


def test_install_refuses_a_folder_hz_did_not_make_and_changes_nothing(skills_dir, tmp_path):
    target = tmp_path / "claude"
    own = _own_folder(target)
    other = tmp_path / "other"
    service = AgentService(AgentSettings(skill_dirs=[target, other]), Progress(), skills_dir=skills_dir)
    with pytest.raises(HeinzelError, match=r"not made by hz; nothing was changed.*--replace"):
        service.install()
    assert (own / "work.md").read_text(encoding="utf-8") == "an afternoon of work\n"
    assert not other.exists()


def test_install_replaces_a_folder_hz_did_not_make_only_when_told_to(skills_dir, tmp_path):
    target = tmp_path / "claude"
    own = _own_folder(target)
    AgentService(AgentSettings(skill_dirs=[target]), Progress(), skills_dir=skills_dir).install(replace=True)
    assert not (own / "work.md").exists()
    assert (own / "references" / "notes.md").is_file()


def test_an_unchanged_copy_from_an_older_install_is_hzs_and_is_replaced(skills_dir, tmp_path):
    import shutil

    target = tmp_path / "claude"
    shutil.copytree(skills_dir / "demo", target / "demo")  # what an install before the mark left
    [done] = AgentService(AgentSettings(skill_dirs=[target]), Progress(), skills_dir=skills_dir).install()
    assert (done.target / ".heinzel-skill").is_file()


def test_uninstall_leaves_a_folder_hz_did_not_make(skills_dir, tmp_path):
    target = tmp_path / "claude"
    own = _own_folder(target)
    service = AgentService(AgentSettings(skill_dirs=[target]), Progress(), skills_dir=skills_dir)
    assert service.uninstall() == []
    assert (own / "work.md").is_file()


def test_default_skill_dir_is_claude_code():
    assert [str(p) for p in AgentSettings().skill_dirs] == ["~/.claude/skills"]


def test_missing_bundle_is_a_heinzel_error(monkeypatch, tmp_path):
    monkeypatch.setattr(service_module, "files", lambda _: tmp_path)
    monkeypatch.setattr(service_module, "__file__", str(tmp_path / "a" / "b" / "c" / "d" / "e.py"))
    with pytest.raises(HeinzelError, match="not packaged"):
        service_module.bundled_skills_dir()


def test_uninstall_removes_only_heinzel_skills(skills_dir, tmp_path):
    target = tmp_path / "claude"
    service = AgentService(AgentSettings(skill_dirs=[target]), Progress(), skills_dir=skills_dir)
    service.install()
    (target / "someone-else").mkdir()

    assert [skill.name for skill in service.uninstall()] == ["demo"]
    assert sorted(p.name for p in target.iterdir()) == ["someone-else"]
    assert service.uninstall() == []


def test_a_copy_of_an_earlier_published_version_is_hzs_even_when_the_skill_changed_since(
    skills_dir, tmp_path, monkeypatch
):
    # What an older hz left: no mark, content that is not today's. Its digest is in the list of published versions.
    old = tmp_path / "agents" / "demo"
    old.mkdir(parents=True)
    (old / "SKILL.md").write_text(SKILL + "an older line\n", encoding="utf-8")
    (old / ".DS_Store").write_bytes(b"opened in Finder")
    digest = service_module.skill_digest(old)
    monkeypatch.setitem(service_module.EARLIER, "demo", frozenset({digest}))
    service = AgentService(AgentSettings(skill_dirs=[tmp_path / "agents"]), Progress(), skills_dir=skills_dir)
    [installed] = service.install()
    assert (installed.target / "SKILL.md").read_text(encoding="utf-8") == SKILL
    assert not (installed.target / ".DS_Store").exists()


def test_a_finder_file_does_not_make_an_unchanged_copy_foreign(skills_dir, tmp_path):
    copy = tmp_path / "agents" / "demo"
    (tmp_path / "agents").mkdir()
    import shutil

    shutil.copytree(skills_dir / "demo", copy)
    (copy / ".DS_Store").write_bytes(b"x")
    service = AgentService(AgentSettings(skill_dirs=[tmp_path / "agents"]), Progress(), skills_dir=skills_dir)
    assert [s.name for s in service.install()] == ["demo"]


def test_every_published_version_of_the_shipped_skills_is_recognised():
    from pathlib import Path

    root = Path(service_module.__file__).resolve().parents[5] / "agent-skills" / "skills"
    if not root.is_dir():
        pytest.skip("not a checkout")
    for folder in root.iterdir():
        assert service_module.skill_digest(folder) is not None
        assert service_module.EARLIER.get(folder.name), folder.name
