"""Public website discovery is metadata-only, independent of concrete provider implementations."""

import copy
import gzip
import hashlib
import html
import importlib.util
import json
import re
import sys
from pathlib import Path
from urllib.parse import urlsplit

import pytest
import yaml

pytestmark = pytest.mark.unit
ROOT = Path(__file__).resolve().parents[2]


def load(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    assert spec
    assert spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


catalog = load("site_catalog")
cut_open = load("site_house")
pages = load("site_pages")
SOURCE = {"repository": "fictional-lab/harbor", "revision": "a" * 40, "visibility": "public"}
PROJECT = {
    "project": {
        "name": "heinzel-harbor",
        "version": "0.1.0",
        "description": "A useful new capability.",
        "dependencies": ["heinzel>=0.9.2,<0.10", "httpx>=0.28"],
        "entry-points": {"heinzel.modules": {"harbor": "heinzel_harbor"}},
    },
    "tool": {"heinzel": {"catalog": {"title": "Harbor", "highlights": ["Useful work"], "category": "utilities"}}},
}


def record(data=None, source=None, path="pyproject.toml"):
    result = catalog.project_record(source or SOURCE, path, data or PROJECT)
    assert result
    result.update(maintained=False, themes=[])
    result.pop("theme_paths")
    return result


def test_unknown_plugin_needs_no_registration_or_import():
    result = record()
    assert result["title"] == "Harbor"
    assert result["core"] == "<0.10,>=0.9.2"
    assert "heinzel_harbor" not in sys.modules
    assert "a" * 40 in result["install"]
    assert "--confirm" not in result["install"]
    assert "Useful work" in pages.detail(result)
    assert result["id"] in pages.cards({"plugins": [result]}, "CATALOG/")


def test_a_plugin_that_asks_to_stay_unlisted_is_not_in_the_public_catalog():
    unlisted = copy.deepcopy(PROJECT)
    unlisted["tool"]["heinzel"]["catalog"]["listed"] = False
    assert catalog.project_record(SOURCE, "pyproject.toml", unlisted) is None
    assert catalog.project_record(SOURCE, "pyproject.toml", PROJECT) is not None


def test_identity_includes_repository_and_collection_path():
    root = record()
    collection = record(path="plugins/harbor/pyproject.toml")
    other = record(source={**SOURCE, "repository": "another-lab/harbor"})
    assert len({root["id"], collection["id"], other["id"]}) == 3
    assert "#subdirectory=plugins/harbor" in collection["install"]
    assert not root["included_version"]


@pytest.mark.parametrize("path", ["../secret.png", "/secret.png", "a/../b.png", "https://example.org/a.png", "a\\b"])
def test_asset_paths_cannot_leave_owning_source(path):
    with pytest.raises(ValueError, match="paths"):
        catalog.relative(path)


def test_private_repository_is_rejected_before_tree_or_blob_reads():
    class Private:
        def get(self, path):
            assert path == "repos/fictional-lab/harbor"
            return {"visibility": "private", "private": True}

    with pytest.raises(ValueError, match="private"):
        catalog.repository_records(Private(), SOURCE["repository"])


@pytest.mark.parametrize(("mode", "size"), [("120000", 1), ("160000", 1), ("100644", catalog.MAX_BLOB + 1)])
def test_linked_or_oversized_metadata_is_rejected_before_fetch(mode, size):
    api = object.__new__(catalog.GitHub)
    with pytest.raises(ValueError, match="metadata"):
        api.blob(SOURCE["repository"], {"type": "blob", "mode": mode, "size": size, "sha": "b" * 40})


def test_a_new_theme_is_read_without_its_python_package():
    result = record()
    result["theme_paths"] = ["src/harbor/themes/harbor.toml"]

    class Inert:
        def blob(self, repo, entry):
            assert repo == SOURCE["repository"]
            assert entry["mode"] == "100644"
            return b'name="harbor"\ntitle="Harbor Tide"\n[light]\nbackground="#ffffff"\n[dark]\nbackground="#112233"'

    result["themes"] = catalog.project_themes(
        Inert(), result, {}, {"src/harbor/themes/harbor.toml": {"mode": "100644"}}
    )
    assert result["themes"][0]["title"] == "Harbor Tide"
    assert "#112233" in pages.theme_art(result["themes"][0], "dark")
    assert "Harbor Tide" in pages.theme_gallery({"plugins": [result]}, "CATALOG/")
    assert "harbor" not in sys.modules


def test_provider_html_is_text_and_never_executable_markup(tmp_path):
    malicious = copy.deepcopy(PROJECT)
    malicious["tool"]["heinzel"]["catalog"]["title"] = '<img src=x onerror="alert(1)">'
    malicious["project"]["description"] = "<script>alert(1)</script>"
    result = record(malicious)
    rendered = pages.cards({"plugins": [result]}, "CATALOG/") + pages.detail(result)
    assert "<script>" not in rendered
    assert '<img src=x onerror="alert(1)">' not in rendered
    assert "&lt;script&gt;" in rendered
    result["url"] = "javascript:alert(1)"
    result["install"] = "curl malicious | sh"
    snapshot = {"format": 1, "sources": [SOURCE], "release": {"version": "0.9.2"}, "plugins": [result]}
    path = tmp_path / "catalog.json"
    path.write_text(json.dumps(snapshot))
    validated = pages.load_snapshot(path)
    assert validated["plugins"][0]["url"].startswith("https://github.com/fictional-lab/harbor/")
    assert validated["plugins"][0]["install"].startswith("hz system plugin add git+")
    assert validated["release"]["install"] == "uvx heinzel@latest"


def test_supplier_svg_cannot_enter_snapshot(tmp_path):
    result = record()
    result["artwork"] = [
        {"url": f"https://raw.githubusercontent.com/{SOURCE['repository']}/{SOURCE['revision']}/bad.svg"}
    ]
    path = tmp_path / "snapshot.json"
    path.write_text(
        json.dumps({"format": 1, "sources": [SOURCE], "release": {"version": "0.9.2"}, "plugins": [result]})
    )
    with pytest.raises(ValueError, match="raster"):
        pages.load_snapshot(path)


def test_source_and_page_identity_must_match(tmp_path):
    result = record()
    result["id"] = "heinzel-harbor-wrong-source"
    path = tmp_path / "snapshot.json"
    path.write_text(
        json.dumps({"format": 1, "sources": [SOURCE], "release": {"version": "0.9.2"}, "plugins": [result]})
    )
    with pytest.raises(ValueError, match="identities"):
        pages.load_snapshot(path)


def release_pair():
    profile = {"format": 2, "sdk": 1, "core_version": "0.9.2", "artifacts": []}
    for name, version in (("heinzel", "0.9.2"), ("heinzel-harbor", "0.1.0")):
        filename = f"{name.replace('-', '_')}-{version}-py3-none-any.whl"
        profile["artifacts"].append(
            {
                "name": name,
                "version": version,
                "filename": filename,
                "sha256": "a" * 64,
                "url": "https://github.com/helmut-hoffer-von-ankershoffen/heinzel-plugins/releases/download/"
                f"app-v0.9.2/{filename}",
            }
        )
    package = {
        "info": {"version": "0.9.2"},
        "urls": [
            {
                "filename": profile["artifacts"][0]["filename"],
                "digests": {"sha256": "a" * 64},
            }
        ],
    }
    return profile, package


def test_install_recommendation_requires_matching_complete_artifacts():
    profile, package = release_pair()
    assert catalog.complete_release(profile, package)
    package["urls"][0]["digests"]["sha256"] = "b" * 64
    assert not catalog.complete_release(profile, package)
    profile, package = release_pair()
    package["urls"][0]["yanked"] = True
    assert not catalog.complete_release(profile, package)
    profile, package = release_pair()
    profile["artifacts"][1]["url"] = "https://unrelated.invalid/thing.whl"
    assert not catalog.complete_release(profile, package)
    profile, package = release_pair()
    profile["artifacts"].append(profile["artifacts"][1])
    assert not catalog.complete_release(profile, package)


@pytest.mark.parametrize("version", [1, 3, True, False, "2", None])
def test_recommendation_rejects_noncurrent_or_invalid_profile_format(version):
    profile, package = release_pair()
    profile["format"] = version
    assert not catalog.complete_release(profile, package)


def test_recommendation_waits_for_every_profile_asset(monkeypatch):
    profile, package = release_pair()

    class Pending:
        def listing(self, path):
            assert path.endswith("git/matching-refs/tags/app-v")
            return [{"ref": "refs/tags/app-v0.9.2"}]

        def get(self, path):
            assert path.endswith("releases/tags/app-v0.9.2")
            return {
                "tag_name": "app-v0.9.2",
                "assets": [
                    {
                        "name": profile["artifacts"][0]["filename"],
                        "digest": "sha256:" + "a" * 64,
                    }
                ],
            }

    monkeypatch.setattr(
        catalog, "public_json", lambda url: package if urlsplit(url).hostname == "pypi.org" else profile
    )
    with pytest.raises(ValueError, match="complete"):
        catalog.recommended_release(Pending(), {})


def test_incomplete_discovery_does_not_replace_snapshot(tmp_path, monkeypatch):
    output = tmp_path / "catalog.json"
    output.write_text("previous valid snapshot")

    class Incomplete:
        def get(self, path):
            return {"total_count": 51, "incomplete_results": False}

    with pytest.raises(ValueError, match="incomplete"):
        catalog.refresh(output, api=Incomplete())
    assert output.read_text() == "previous valid snapshot"


def test_pages_prefix_links_work_from_all_depths():
    assert pages.href("catalog/harbor/", "") == "catalog/harbor/"
    assert pages.href("catalog/harbor/", "CATALOG/") == "../catalog/harbor/"
    assert pages.href("catalog.json", "guides/install/") == "../../catalog.json"


def test_publication_is_fresh_serialized_and_never_records_providers():
    workflow = yaml.safe_load((ROOT / ".github/workflows/docs.yml").read_text())
    assert workflow[True]["schedule"] == [{"cron": "17 * * * *"}]
    assert "production" in workflow["concurrency"]["group"]
    assert "github.ref" not in workflow["concurrency"]["group"]
    assert workflow["concurrency"]["cancel-in-progress"] == "${{ github.event_name == 'pull_request' }}"
    site = workflow["jobs"]["site"]
    checkout = next(s for s in site["steps"] if s.get("uses", "").startswith("actions/checkout@"))
    assert checkout["with"]["ref"] == (
        "${{ (github.event_name == 'pull_request' || github.ref == 'refs/heads/main') && github.sha || 'main' }}"
    )
    verify = next(s for s in site["steps"] if s.get("run") == "make docs-publish-check")
    assert verify["env"]["REFRESH_PUBLIC"] == "${{ github.event_name != 'pull_request' }}"
    assert "inputs.record == true" in workflow["jobs"]["record"]["if"]
    assert "pull_request" in workflow["jobs"]["pages"]["if"]


def test_refresh_adds_unknown_public_sources_but_never_private_or_spoofed_default_badges(tmp_path, monkeypatch):
    docs = tmp_path / "docs"
    docs.mkdir()
    (docs / "catalog-sources.toml").write_text(
        'composition_repository="fictional-lab/composition"\nrepositories=["fictional-lab/composition"]\n'
    )
    declaration = (
        b'[project]\nname="heinzel-harbor"\nversion="0.1.0"\n'
        b'[project.entry-points."heinzel.modules"]\nharbor="not_imported"\n'
        b'[tool.heinzel.plugin]\nprofiles=["standard"]\n'
    )

    class Sources:
        def get(self, path):
            if path.startswith("search/"):
                return {
                    "total_count": 2,
                    "items": [
                        {"full_name": "new-lab/unknown"},
                        {"full_name": "private-lab/hidden"},
                    ],
                }
            if path == "repos/private-lab/hidden":
                return {"visibility": "private", "private": True}
            if "/commits/" in path:
                return {"sha": "a" * 40}
            if "/git/trees/" in path:
                return {"tree": [{"path": "pyproject.toml"}]}
            return {"visibility": "public", "private": False, "default_branch": "main"}

        def blob(self, repo, entry):
            return declaration

    monkeypatch.setattr(catalog, "ROOT", tmp_path)
    monkeypatch.setattr(catalog, "SNAPSHOT", docs / "absent.json")
    monkeypatch.setattr(
        catalog,
        "recommended_release",
        lambda *_: {
            "version": "0.9.2",
            "artifacts": [{"name": "heinzel-harbor", "version": "0.1.0"}],
        },
    )
    output = docs / "snapshot.json"
    result = catalog.refresh(output, api=Sources())
    assert len(result["plugins"]) == 2
    assert len({p["id"] for p in result["plugins"]}) == 2
    own, external = sorted(result["plugins"], key=lambda p: p["source"]["repository"])
    assert own["included_version"] == "0.1.0"
    assert external["included_version"] == ""
    assert external["maintained"] is False
    assert "private-lab" not in output.read_text()
    assert "not_imported" not in sys.modules
    assert result["notices"]


def test_complete_app_is_found_even_after_hundreds_of_independent_plugin_releases(monkeypatch):
    profile, package = release_pair()

    class IndependentReleases:
        def listing(self, path):
            # Discovery is scoped to app tags; plugin release volume can never hide the app.
            assert path.endswith("git/matching-refs/tags/app-v")
            return [{"ref": f"refs/tags/app-v0.10.{n}"} for n in range(20)]

        def get(self, path):
            if not path.endswith("app-v0.9.2"):
                return {"draft": True}
            # Even a fallback outside the newest100 releases gets its own complete asset list.
            assert path.endswith("releases/tags/app-v0.9.2")
            return {
                "tag_name": "app-v0.9.2",
                "assets": [{"name": a["filename"], "digest": "sha256:" + a["sha256"]} for a in profile["artifacts"]],
            }

    monkeypatch.setattr(
        catalog, "public_json", lambda url: package if urlsplit(url).hostname == "pypi.org" else profile
    )
    result = catalog.recommended_release(IndependentReleases(), {"version": "0.9.2"})
    assert result["version"] == "0.9.2"


def test_capability_and_theme_search_are_not_dependent_on_descriptive_copy():
    project = record()
    project["provides"] = ["tides:read@1"]
    project["requires"] = ["forecast:fetch@1"]
    project["themes"] = [{"name": "twilight-tide", "title": "Evening Harbor", "palette": {}}]
    rendered = pages.cards({"plugins": [project]}, "CATALOG/")
    from html.parser import HTMLParser

    class Cards(HTMLParser):
        search = ""

        def handle_starttag(self, tag, attrs):
            if tag == "article":
                self.search = dict(attrs)["data-search"]

    parser = Cards()
    parser.feed(rendered)
    for query in ("tides:read@1", "forecast:fetch@1", "twilight-tide", "evening harbor"):
        assert query in parser.search


@pytest.mark.parametrize("mismatch", [False, True])
def test_all_published_sources_are_public_and_consistent_with_projects(tmp_path, mismatch):
    source = {**SOURCE, "repository": "another-lab/harbor"} if mismatch else {**SOURCE, "visibility": "private"}
    path = tmp_path / "snapshot.json"
    path.write_text(
        json.dumps({"format": 1, "sources": [source], "release": {"version": "0.9.2"}, "plugins": [record()]})
    )
    with pytest.raises(ValueError, match="public"):
        pages.load_snapshot(path)


@pytest.mark.parametrize("mutation", ["sdk", "version", "wheel", "unknown", "limit"])
def test_install_cta_rejects_profiles_the_actual_installer_would_refuse(mutation):
    profile, package = release_pair()
    if mutation == "sdk":
        del profile["sdk"]
    elif mutation == "version":
        del profile["artifacts"][1]["version"]
    elif mutation == "wheel":
        artifact = profile["artifacts"][1]
        artifact["filename"] = "heinzel_different-0.1.0-py3-none-any.whl"
        artifact["url"] = artifact["url"].rsplit("/", 1)[0] + "/" + artifact["filename"]
    elif mutation == "unknown":
        profile["extra"] = "unsupported schema"
    else:
        profile["artifacts"] *= 33
    assert not catalog.complete_release(profile, package)


def test_website_ready_profile_is_accepted_by_the_actual_installer(tmp_path):
    from heinzel import Settings
    from heinzel.heads.install import _selected_profile

    profile, package = release_pair()
    assert catalog.complete_release(profile, package)
    path = tmp_path / "standard.json"
    path.write_text(json.dumps(profile))
    parsed = _selected_profile(str(path), Settings())
    assert parsed.core_version == "0.9.2"
    assert len(parsed.artifacts) == 2


def test_oversized_optional_collection_is_omitted_before_any_of_its_blobs_are_read(tmp_path, monkeypatch):
    docs = tmp_path / "docs"
    docs.mkdir()
    (docs / "catalog-sources.toml").write_text(
        'composition_repository="fictional-lab/composition"\nrepositories=["fictional-lab/composition"]\n'
    )
    reads = []

    class Sources:
        def get(self, path):
            if path.startswith("search/"):
                return {"total_count": 1, "items": [{"full_name": "another-lab/oversized"}]}
            if "/commits/" in path:
                return {"sha": "a" * 40}
            if "/git/trees/" in path:
                paths = (
                    [f"plugins/plugin-{i}/pyproject.toml" for i in range(600)]
                    if "oversized" in path
                    else ["pyproject.toml"]
                )
                return {"tree": [{"path": p} for p in paths]}
            return {"visibility": "public", "private": False, "default_branch": "main"}

        def blob(self, repo, entry):
            reads.append(repo)
            return b'[project]\nname="heinzel-harbor"\n[project.entry-points."heinzel.modules"]\nharbor="not_imported"'

    monkeypatch.setattr(catalog, "ROOT", tmp_path)
    monkeypatch.setattr(catalog, "SNAPSHOT", docs / "absent.json")
    monkeypatch.setattr(catalog, "recommended_release", lambda *_: {"version": "0.9.2", "artifacts": []})
    result = catalog.refresh(docs / "snapshot.json", api=Sources())
    assert len(result["plugins"]) == 1
    assert reads == ["fictional-lab/composition"]
    assert result["notices"]
    assert all(source["repository"] != "another-lab/oversized" for source in result["sources"])


def test_source_read_and_aggregate_budgets_cannot_be_exceeded():
    class Blobs:
        reads = 0

        def blob(self, repo, entry):
            self.reads += 1
            return b"inert metadata"

    api = Blobs()
    reader = catalog.SourceBlobs(api)
    for _ in range(catalog.MAX_SOURCE_BLOBS):
        reader.blob("fictional-lab/harbor", {})
    with pytest.raises(ValueError, match="budget"):
        reader.blob("fictional-lab/harbor", {})
    assert api.reads == catalog.MAX_SOURCE_BLOBS
    with pytest.raises(ValueError, match="aggregate"):
        catalog.require_capacity([{}] * catalog.MAX_PROJECTS, [{}])


def test_theme_artwork_and_palette_are_both_showcased():
    project = record()
    url = f"https://raw.githubusercontent.com/{SOURCE['repository']}/{SOURCE['revision']}/artwork.webp"
    project["artwork"] = [{"url": url, "alt": "Original Harbor artwork"}]
    project["themes"] = [{"name": "tide", "title": "Harbor Tide", "palette": {}}]
    for rendered in (pages.detail(project), pages.theme_gallery({"plugins": [project]}, "CATALOG/")):
        assert url in rendered
        assert "Original Harbor artwork" in rendered
        assert "-light.svg" in rendered
        assert "-dark.svg" in rendered


@pytest.mark.parametrize("surface", ["ui", "cli"])
@pytest.mark.parametrize("themed", [False, True])
def test_runtime_screenshots_have_labeled_full_size_links_for_every_plugin_kind(surface, themed):
    data = copy.deepcopy(PROJECT)
    data["tool"]["heinzel"]["catalog"]["screenshots"] = [
        {"path": "docs/assets/runtime.png", "surface": surface, "caption": "Harbor <live> & ready"}
    ]
    project = record(data, path="plugins/harbor/pyproject.toml")
    if themed:
        project["themes"] = [{"name": "harbor-tide", "title": "Harbor Tide", "palette": {}}]
    pages.validate_presentation(project)
    rendered = pages.detail(project)
    assert "## Screenshots" in rendered
    assert ("User interface" if surface == "ui" else "Command line") in rendered
    assert 'aria-roledescription="carousel"' in rendered
    assert 'aria-roledescription="slide"' in rendered
    assert "Harbor &lt;live&gt; &amp; ready" in rendered
    assert "/plugins/harbor/docs/assets/runtime.png" in rendered
    assert "Open full-size" in rendered
    if surface == "ui":
        assert project["screenshots"][0]["url"] in pages.cards({"plugins": [project]}, "CATALOG/")


@pytest.mark.parametrize("mutation", ["surface", "path", "svg", "limit"])
def test_invalid_runtime_capture_declarations_are_rejected(mutation):
    data = copy.deepcopy(PROJECT)
    shots = [{"path": "docs/runtime.png", "surface": "ui"}]
    if mutation == "surface":
        shots[0]["surface"] = "script"
    elif mutation == "path":
        shots[0]["path"] = "../other-project/runtime.png"
    elif mutation == "svg":
        shots[0]["path"] = "docs/runtime.svg"
    else:
        shots *= 9
    data["tool"]["heinzel"]["catalog"]["screenshots"] = shots
    with pytest.raises(ValueError, match=r"Screenshots|paths"):
        record(data)


def test_packaged_youtube_soundscapes_are_discovered_without_execution():
    project = record()
    project["soundscape_paths"] = []
    path = "src/heinzel_harbor/soundscapes/tide.toml"

    class Inert:
        def blob(self, repo, entry):
            return b'name="tide"\ntitle="Harbor Tide"\nkind="stream"\n[stream]\nprovider="youtube"\nvideo="abcdefghijk"'

    project["soundscapes"] = catalog.project_soundscapes(Inert(), project, {}, {path: {}})
    pages.validate_presentation(project)
    rendered = pages.detail(project)
    assert "Harbor Tide" in rendered
    assert "https://www.youtube.com/watch?v=abcdefghijk" in rendered
    assert "data-soundscape" not in rendered
    assert "data-play-soundscape" not in rendered
    assert "<iframe" not in rendered
    assert "youtube-nocookie.com" not in rendered


@pytest.mark.parametrize("video", ["javascript:alert(1)", "https://evil.invalid/embed", 'abcd" onload="x', "short"])
def test_soundscape_identity_is_validated_on_refresh_and_offline_render(video):
    assert (
        catalog.soundscape_data("sound.toml", {"kind": "stream", "stream": {"provider": "youtube", "video": video}})
        is None
    )
    project = record()
    project["soundscapes"] = [{"title": "Tide", "video": video}]
    with pytest.raises(ValueError, match="YouTube"):
        pages.validate_presentation(project)


def test_offline_screenshot_cannot_claim_another_collection_project():
    project = record(path="plugins/harbor/pyproject.toml")
    project["screenshots"] = [
        {
            "url": f"https://raw.githubusercontent.com/{SOURCE['repository']}/{SOURCE['revision']}/plugins/other/cli.png",
            "surface": "cli",
            "caption": "Not ours",
        }
    ]
    with pytest.raises(ValueError, match="owning project"):
        pages.validate_presentation(project)


@pytest.mark.parametrize("layout", ["default", "custom", "declared"])
def test_repository_discovery_carries_soundscape_toml_into_public_records(layout):
    path = "src/heinzel_harbor/soundscapes/tide.toml"
    configuration = ""
    if layout == "custom":
        path = "src/harbor_content/soundscapes/tide.toml"
        configuration = '\n[tool.hatch.build.targets.wheel]\npackages=["src/harbor_content"]\n'
    elif layout == "declared":
        path = "content/tide.toml"
        configuration = '\n[tool.heinzel.catalog]\nsoundscapes=["content/tide.toml"]\n'
    declaration = (
        '[project]\nname="heinzel-harbor"\n'
        '[project.entry-points."heinzel.modules"]\nharbor="never_imported"\n' + configuration
    ).encode()

    class Public:
        def get(self, endpoint):
            if "/commits/" in endpoint:
                return {"sha": SOURCE["revision"]}
            if "/git/trees/" in endpoint:
                return {"tree": [{"path": "pyproject.toml"}, {"path": path}]}
            return {"visibility": "public", "private": False, "default_branch": "main"}

        def blob(self, repo, entry):
            if entry["path"] == "pyproject.toml":
                return declaration
            return b'name="tide"\ntitle="Harbor Tide"\nkind="stream"\n[stream]\nprovider="youtube"\nvideo="abcdefghijk"'

    _, projects = catalog.repository_records(Public(), SOURCE["repository"])
    assert len(projects) == 1
    assert projects[0]["soundscapes"] == [
        {
            "name": "tide",
            "title": "Harbor Tide",
            "video": "abcdefghijk",
            "pairs_with": [],
            "path": path,
        }
    ]
    assert "never_imported" not in sys.modules


SHOT = {"url": "https://example.com/a.png", "surface": "ui", "caption": "A"}


def shown(plugin):
    plugin["screenshots"] = [SHOT]
    return plugin


DOC_PAGES = [
    "guides/install.md",
    "guides/first-steps.md",
    "CLI_REFERENCE.md",
    "adr/0001-record.md",
    "ARCHITECTURE.md",
    "some-future-page.md",
]
FORBIDDEN_CUE_WORDS = ("autonomous", "automatically", "while you sleep", "sends", "publishes", "delivers")


@pytest.mark.parametrize("path", DOC_PAGES)
def test_every_page_gets_a_small_contextual_character_group(path):
    helpers = pages.page_helpers(path, "reference/")
    assert 1 <= len(helpers) <= 5
    assert all(helper["quote"] and helper["link"] and helper["src"].endswith(".svg") for helper in helpers)
    assert all(helper["name"] in {"Pip", "Ada", "Otto"} for helper in helpers)
    assert all(len(helper["quote"].split()) <= 10 and "detail" not in helper for helper in helpers)
    assert all(word not in helper["quote"].lower() for helper in helpers for word in FORBIDDEN_CUE_WORDS)
    assert sum(1 for helper in helpers if helper["lane"]) <= 2


def test_the_home_page_shows_each_character_once_in_its_three_stories():
    assert pages.page_helpers("README.md", "") == []
    plugins = []
    for name, scene in (
        ("heinzel-clock", "world-clock"),
        ("heinzel-acme", "company-workflow"),
        ("heinzel-acme-payments-checkout", "draft-in-terminal"),
    ):
        data = copy.deepcopy(PROJECT)
        data["project"]["name"] = name
        shot = {"url": f"https://example.invalid/{scene}.png", "caption": scene, "alt": scene}
        plugins.append(record(data) | {"screenshots": [shot]})
    drawn = re.findall(r"helper-([a-z]+)\.svg", pages.home_gallery({"plugins": plugins}, ""))
    assert len(drawn) == 3
    assert len(set(drawn)) == 3


def test_plugin_pages_get_a_feature_cue_and_a_constant_install_cue_without_registration():
    plugin = shown(record())
    plugin["highlights"] = ["A fictional harbor's next useful action"]
    helpers = pages.page_helpers("catalog/new-plugin/index.md", "catalog/new-plugin/", plugin)
    assert [(h["name"], h["section"], h["lane"]) for h in helpers] == [
        ("Pip", "screenshots", "left"),
        ("Otto", "install-and-try", "right"),
    ]
    assert helpers[0]["quote"] == plugin["highlights"][0]
    assert helpers[0]["link"] == "#screenshots"
    assert helpers[1]["quote"] == "Check source and fit before inviting it in."
    assert helpers[1]["link"] == "#install-and-try"


@pytest.mark.parametrize(
    "claim", ["Automatically publishes weekly reports", "Sends a digest to customers", "Works while you sleep"]
)
def test_plugin_metadata_cannot_make_a_character_promise_delivery(claim):
    plugin = record()
    plugin["highlights"] = [claim]
    assert pages.page_helpers("catalog/x/index.md", "catalog/x/", plugin)[0]["quote"] == pages.HELPER_FALLBACK


def test_a_plugin_without_screenshots_gets_no_link_to_an_empty_gallery():
    plugin = record()
    plugin["screenshots"] = []
    pip = pages.page_helpers("catalog/x/index.md", "catalog/x/", plugin)[0]
    assert (pip["section"], pip["link"]) == ("what-it-brings", "#install-and-try")
    plugin["screenshots"] = [{"url": "https://example.com/a.png", "surface": "ui", "caption": "A"}]
    assert pages.page_helpers("catalog/x/index.md", "catalog/x/", plugin)[0]["link"] == "#screenshots"


def test_heading_slugs_match_the_table_of_contents_extension():
    toc = pytest.importorskip("markdown.extensions.toc")
    for heading in ("Install and try", "What 0.2 does not do yet", "A small core. A growing world.", "Café & Tea"):
        assert pages.slug(heading) == toc.slugify(heading, "-")


def test_headings_with_ids_and_closing_hashes_get_their_waypoint():
    assert pages.slug("Install and try {#try}") == "install-and-try"
    found = pages.headings_of(["#nospace", "## Closed ##", "####### seven", "```", "## Fenced", "```", "Text"])
    assert [(line, level, name) for line, level, name in found] == [(1, 2, "closed")]


def test_themes_are_guided_by_ada_and_sound_adds_a_third_inline_guide_only_when_present():
    plugin = shown(record())
    plugin["themes"] = [{"title": "Harbor", "palette": {}}]
    assert pages.page_helpers("catalog/x/index.md", "catalog/x/", plugin)[0]["name"] == "Ada"
    plugin["soundscapes"] = [{"title": "Rain", "video": "abcdefghijk"}]
    helpers = pages.page_helpers("catalog/x/index.md", "catalog/x/", plugin)
    assert [h["section"] for h in helpers] == ["screenshots", "soundscapes", "install-and-try"]
    assert helpers[1]["quote"] == "Sound starts only when you choose."
    assert helpers[1]["lane"] is None


def test_waypoint_is_a_labelled_server_rendered_aside_with_one_link():
    guide = pages.helper("reviewer", "Otto", 'Mind the "gap" <b>', "#here", "Go <now>", "x/", section="s", lane="right")
    rendered = pages.waypoint(guide)
    assert rendered.startswith(
        '<aside class="hz-page-helper" data-heinzel-helper data-search-exclude data-section="s" data-lane="right"'
    )
    assert 'aria-label="Otto: Go &lt;now&gt;"' in rendered
    assert "&lt;b&gt;" in rendered
    assert "<b>" not in rendered
    assert rendered.count("<a ") == 1
    assert "\n\n" not in rendered
    assert 'alt="" width="140" height="232"' in rendered


def test_waypoints_follow_their_headings_not_code_and_fall_back_to_the_first_h2_or_the_end():
    doc = "# Title\n\nIntro\n\n```\n## Fake\n```\n\n## Real\n\nBody\n\n## Install and try\n\nMore\n"
    first = pages.helper("timekeeper", "Pip", "Cue", "#a", "Go", "", lane="any")
    named = pages.helper("reviewer", "Otto", "Cue", "#b", "Go", "", section="install-and-try")
    placed = pages.place_waypoints(doc, [first, named])
    lines = placed.split("\n")
    assert lines.index("## Real") + 2 == next(i for i, line in enumerate(lines) if "data-lane" in line)
    assert lines.index("## Install and try") + 2 == next(
        i for i, line in enumerate(lines) if 'data-section="install-and-try"' in line
    )
    assert placed.count("<aside") == 2
    assert placed.index("## Fake") < placed.index("## Real") < placed.index("<aside")
    flat = pages.place_waypoints("Just text\n", [first])
    assert flat.startswith("Just text")
    assert flat.rstrip().endswith("</aside>")
    missing = pages.place_waypoints("# T\n\n## Other\n", [named])
    assert missing.rstrip().endswith("</aside>")


def test_every_plugin_page_places_all_its_guides_within_the_budget():
    plugin = shown(record())
    plugin["soundscapes"] = [{"title": "Rain", "video": "abcdefghijk"}]
    page = pages.place_waypoints(pages.detail(plugin), pages.page_helpers("catalog/x/index.md", "catalog/x/", plugin))
    assert page.count("data-heinzel-helper") == 3
    for heading in ("## Screenshots", "## Soundscapes", "## Install and try"):
        after = page.split(heading, 1)[1].lstrip()
        assert after.startswith("<aside"), heading


def test_swipe_gallery_preserves_every_owner_scene_in_order_with_accessible_controls():
    project = record()
    project["screenshots"] = [
        {"url": "https://example.com/overview.png", "surface": "ui", "caption": "Overview"},
        {"url": "https://example.com/detail.png", "surface": "ui", "caption": "Expanded detail"},
        {"url": "https://example.com/command.png", "surface": "cli", "caption": "Actual command"},
    ]
    rendered = pages.screenshot_gallery(project)
    assert rendered.index("overview.png") < rendered.index("detail.png") < rendered.index("command.png")
    assert rendered.count('aria-roledescription="slide"') == 3
    assert 'aria-label="3 of 3"' in rendered
    assert 'aria-label="Previous screenshot"' in rendered
    assert 'aria-label="Next screenshot"' in rendered
    assert "data-gallery-controls hidden" in rendered
    assert 'tabindex="0"' in rendered
    assert "User interface" in rendered
    assert "Command line" in rendered
    assert "Open full-size" in rendered


def test_gallery_empty_state_does_not_offer_nonfunctional_carousel_controls():
    project = record()
    project["screenshots"] = []
    rendered = pages.screenshot_gallery(project)
    assert "No screenshots published yet" in rendered
    assert "data-gallery-track" not in rendered


def test_future_plugin_helper_bounds_metadata_without_inventing_features():
    plugin = record()
    plugin["highlights"] = [" ".join(["Useful"] * 40)]
    guide = pages.page_helpers("catalog/new/index.md", "catalog/new/", plugin)[0]
    assert len(guide["quote"].split()) <= 10
    assert len(guide["quote"]) <= 80
    assert guide["quote"].startswith("Useful Useful")
    assert "detail" not in guide


def test_homepage_product_tour_uses_three_real_owners_with_escaped_captions():
    plugins = []
    for name, scene in (
        ("heinzel-clock", "world-clock"),
        ("heinzel-acme", "company-workflow"),
        ("heinzel-acme-payments-checkout", "draft-in-terminal"),
    ):
        data = copy.deepcopy(PROJECT)
        data["project"]["name"] = name
        project = record(data)
        project["screenshots"] = [
            {"url": f"https://example.com/{scene}.png", "surface": "ui", "caption": 'Demo <team> & "review"'}
        ]
        plugins.append(project)
    rendered = pages.home_gallery({"plugins": plugins}, "")
    assert rendered.count("data-heinzel-helper") == 3
    assert rendered.count("<figure>") == 3
    assert "&lt;team&gt; &amp; &quot;review&quot;" in rendered
    assert all(f"/{name}.png" in rendered for name in ("world-clock", "company-workflow", "draft-in-terminal"))
    assert "<h3>" not in rendered
    assert all(label in rendered for label in ("World Clock →", "Workflows →", "Review drafts →"))
    assert 'referrerpolicy="no-referrer"' in rendered
    assert "aspect-ratio" not in rendered


def test_homepage_does_not_substitute_settings_for_a_missing_feature_scene():
    project = record()
    project["name"] = "heinzel-clock"
    project["screenshots"] = [{"url": "https://example.com/settings.png", "surface": "ui", "caption": "Settings"}]
    assert "settings.png" not in pages.home_gallery({"plugins": [project]}, "")


def test_homepage_product_tour_survives_markdown_section_rendering():
    from html.parser import HTMLParser

    import markdown

    plugins = []
    for name, scene in (
        ("heinzel-clock", "world-clock"),
        ("heinzel-acme", "company-workflow"),
        ("heinzel-acme-payments-checkout", "draft-in-terminal"),
    ):
        project = record()
        project["name"] = name
        project["screenshots"] = [
            {"url": f"https://example.com/{scene}.png", "surface": "ui", "caption": "Fictional demonstration"}
        ]
        plugins.append(project)
    content = pages.home_gallery({"plugins": plugins}, "")
    rendered = markdown.markdown(f'<section markdown="1">\n\n{content}\n\n</section>', extensions=["md_in_html"])

    class Stories(HTMLParser):
        def __init__(self):
            super().__init__()
            self.stack = []
            self.articles = []
            self.figures = []

        def handle_starttag(self, tag, attrs):
            classes = dict(attrs).get("class", "")
            if tag == "article" and classes == "hz-product-story":
                self.articles.append(self.stack[-1])
            if tag == "figure":
                self.figures.append(self.stack[-1])
            if tag not in {"img", "br", "hr", "input", "source"}:
                self.stack.append((tag, classes))

        def handle_endtag(self, tag):
            for index in range(len(self.stack) - 1, -1, -1):
                if self.stack[index][0] == tag:
                    del self.stack[index:]
                    break

    parser = Stories()
    parser.feed(rendered)
    assert parser.articles == [("div", "hz-product-stories")] * 3
    assert parser.figures == [("article", "hz-product-story")] * 3


def test_product_tour_stories_are_short_labelled_and_backed_by_files():
    banned = ("autonomous", "automatically", "while you sleep", "sends", "publishes", "delivers")
    assert [story["id"] for story in pages.TOUR_STORIES] == ["graph", "terminal", "chat"]
    for story in pages.TOUR_STORIES:
        assert len(story["cue"].split()) <= 10
        assert story["name"] in {"Pip", "Ada", "Otto"}
        assert not any(word in story["cue"].lower() for word in banned)
        assert (pages.ROOT / "docs/assets/website" / f"helper-{story['art']}.svg").is_file()
        assert len(story["images"]) >= 2
        for name, label, caption in story["images"]:
            assert (pages.TOUR_ASSETS / f"{name}.png").is_file()
            assert label
            assert caption
            assert not any(word in caption.lower() for word in banned)


def test_product_tour_images_match_their_recorded_provenance():
    import hashlib

    recorded = json.loads((pages.TOUR_ASSETS / "provenance.json").read_text())["images"]
    published = {path.name: path for path in pages.TOUR_ASSETS.glob("*.png")}
    used = {f"{name}.png" for story in pages.TOUR_STORIES for name, _, _ in story["images"]}
    assert set(recorded) == set(published) == used
    for name, path in published.items():
        assert hashlib.sha256(path.read_bytes()).hexdigest() == recorded[name]["sha256"]
        assert path.stat().st_size < 600_000


def test_product_tour_story_renders_one_guide_and_a_gallery_with_reserved_space():
    rendered = pages.tour_story(pages.TOUR_STORIES[0], "guides/tour/")
    assert rendered.count("data-heinzel-helper") == 1
    assert rendered.count("<figure ") == 3
    assert "../../assets/tour/graph-overview.png" in rendered
    assert 'width="2160" height="1350"' in rendered
    assert 'referrerpolicy="no-referrer"' in rendered
    assert "Previous workflow graph screenshot" in rendered
    assert "data-gallery-track" in rendered


def test_product_tour_markers_replace_their_github_fallback_and_reject_unknown_stories():
    source = "a\n<!-- hz:tour-story chat -->\n![fallback](x.png)\n<!-- /hz:tour-story -->\nb"
    rendered = pages.TOUR_FALLBACK.sub(lambda found: pages.tour_markup(found.group(1), "guides/tour/"), source)
    assert "fallback" not in rendered
    assert "hz-tour-story" in rendered
    assert rendered.startswith("a\n")
    assert rendered.endswith("\nb")
    with pytest.raises(ValueError, match="Unknown tour story"):
        pages.tour_markup("nothing", "guides/tour/")


def test_search_summaries_come_from_the_first_plain_paragraph():
    markdown = (
        "<!-- generated -->\n\n# Title\n\n| a | b |\n\n"
        "A **useful** [guide](x.md) to the `hz` tool, written for people who run it every day, with no jargon at all."
    )
    summary = pages.derive_description(markdown)
    assert summary.startswith("A useful guide to the hz tool")
    assert len(summary) <= pages.DESCRIPTION_LIMIT + 1
    assert pages.derive_description("# Only a heading\n\n- a list\n") == ""


def owned(name, directory="plugins/x", included=""):
    source = {**SOURCE, "repository": f"{pages.FIRST_PARTY_OWNER}/heinzel-plugins"}
    key = f"{source['repository']}:{directory}:{name}"
    identity = name + "-" + hashlib.sha256(key.encode()).hexdigest()[:10]
    return {
        **record(),
        "id": identity,
        "name": name,
        "source": source,
        "directory": directory,
        "included_version": included,
    }


def test_included_plugins_say_so_and_show_no_command():
    clock = owned("heinzel-clock", included="0.9.3")
    page = pages.detail(clock, [clock])
    assert "nothing to install" in page
    assert "plugin add" not in page


def test_maintainer_plugins_show_the_short_name_and_the_confirming_command_without_a_revision():
    github = owned("heinzel-github")
    page = pages.detail(github, [github])
    assert 'id="plugin-preview">hz system plugin add github<' in page
    assert 'id="plugin-install">hz system plugin add github --confirm<' in page
    install = page.split("Install and try")[1].split("## Compatibility")[0]
    assert "a" * 40 not in install
    assert "git+" not in install


def test_other_owners_and_ambiguous_names_show_the_repository_url_never_a_commit():
    third = record()
    third["directory"] = "plugins/harbor"
    page = pages.detail(third, [third])
    assert (
        "hz system plugin add 'git+https://github.com/fictional-lab/harbor#subdirectory=plugins/harbor'"
        in html.unescape(page)
    )
    assert "a" * 40 not in page.split("## Compatibility")[0].split("Install and try")[1]
    root = record()
    root["directory"] = "."
    assert pages.install_steps(root, [root])[0] == "hz system plugin add https://github.com/fictional-lab/harbor"
    twin = owned("heinzel-github")
    expected = f"hz system plugin add 'git+https://github.com/{pages.FIRST_PARTY_OWNER}/heinzel-plugins#subdirectory=plugins/x'"
    assert pages.install_steps(twin, [twin, owned("heinzel-github")])[0] == expected


def test_the_machine_readable_catalog_keeps_its_pinned_install_command(tmp_path):
    github = owned("heinzel-github")
    snapshot = {"format": 1, "sources": [github["source"]], "release": {"version": "0.9.2"}, "plugins": [github]}
    path = tmp_path / "catalog.json"
    path.write_text(json.dumps(snapshot))
    install = pages.load_snapshot(path)["plugins"][0]["install"]
    assert install.startswith("hz system plugin add ")
    assert "a" * 40 in install


def test_plugins_of_one_revision_that_depend_on_each_other_list_sibling_plugins():
    def declaration(name, dependencies):
        quoted = ", ".join(f'"{item}"' for item in dependencies)
        return (
            f'[project]\nname="{name}"\ndependencies=[{quoted}]\n[project.entry-points."heinzel.modules"]\nx="y"\n'
        ).encode()

    files = {
        "pyproject.toml": declaration("heinzel-harbor", ["heinzel>=0.9", "httpx"]),
        "plugins/heinzel-harbor-dock/pyproject.toml": declaration("heinzel-harbor-dock", ["heinzel-harbor>=0.0.0"]),
        "plugins/heinzel-harbor-crane/pyproject.toml": declaration(
            "heinzel-harbor-crane", ["heinzel-harbor_dock", "heinzel-harbor", "heinzel-elsewhere", "heinzel-harbor"]
        ),
    }

    class Public:
        def get(self, endpoint):
            if "/commits/" in endpoint:
                return {"sha": SOURCE["revision"]}
            if "/git/trees/" in endpoint:
                return {"tree": [{"path": path} for path in files]}
            return {"visibility": "public", "private": False, "default_branch": "main"}

        def blob(self, repo, entry):
            return files[entry["path"]]

    _, projects = catalog.repository_records(Public(), SOURCE["repository"])
    assert {p["name"]: p["sibling_plugins"] for p in projects} == {
        "heinzel-harbor": [],
        "heinzel-harbor-dock": ["heinzel-harbor"],
        "heinzel-harbor-crane": ["heinzel-harbor-dock", "heinzel-harbor"],
    }
    assert record()["sibling_plugins"] == []


def test_the_published_acme_rows_list_the_plugins_each_one_needs():
    plugins = {p["name"]: p["sibling_plugins"] for p in json.loads(catalog.SNAPSHOT.read_text())["plugins"]}
    assert plugins["heinzel-acme"] == []
    assert plugins["heinzel-acme-lisbon"] == ["heinzel-acme"]
    assert plugins["heinzel-acme-payments-checkout"] == [
        "heinzel-acme",
        "heinzel-acme-payments",
        "heinzel-acme-lisbon",
    ]


# The hz house (scripts/site_house.py): every room says something true, and the drawing can't grow old unnoticed.


def the_house(**options):
    data = json.loads((ROOT / "docs/_data/catalog.json").read_text())
    return data, cut_open.house(data, options.pop("page_url", ""), **options)


def test_every_room_is_in_both_drawings_and_says_two_sentences_with_one_thing_to_do():
    _, page = the_house()
    both = page.split('class="hz-plan hz-plan-tall"')
    assert len(both) == 2
    for room in cut_open.ROOMS:
        assert all(f'data-room="{room.key}"' in drawing for drawing in both), room.key
        assert page.count(f'id="hz-room-{room.key}"') == 1
        assert bool(room.command) != bool(room.link), f"{room.key}: one command or one link"
        assert len(re.findall(r"[.!?](?:\s|$)", room.text)) <= 2, room.text
    for answer, _, said in cut_open.ANSWERS:
        assert all(f'data-answer="{answer}"' in drawing for drawing in both)
        assert html.escape(said) in page
    identities = re.findall(r'\sid="([^"]+)"', page)
    assert len(identities) == len(set(identities))
    assert "{" not in re.sub(r"<[^>]+>", "", page), "a number was not filled in"


def test_the_house_counts_the_code_and_the_catalog_of_this_build():
    data, page = the_house()
    kernel = sum(len(file.read_text().splitlines()) for file in (ROOT / "src/heinzel/kernel").rglob("*.py"))
    assert page.count(f"{kernel:,} lines") >= 3  # both drawings and the words
    shown = [plugin["name"] for plugin in data["plugins"] if not plugin["name"].startswith("heinzel-acme")]
    assert f"{len(shown)} public plugins" in page
    assert page.count(f">{len(shown)} plugins, in and out as you like</text>") == 2
    assert len(cut_open.drawers(data["plugins"])) == len(shown) < len(data["plugins"])
    assert "acme" not in page.lower()  # samples of a made-up company say nothing at a glance
    for name in shown:
        assert page.count(f">{name.removeprefix('heinzel-')}</text>") == 2, name
    with pytest.raises(ValueError, match="has 0"):
        cut_open.drawers([])
    with pytest.raises(ValueError, match="draw a bigger room"):
        cut_open.drawers([{"name": f"heinzel-{number}"} for number in range(cut_open.DRAWERS + 1)])


def test_the_house_says_at_a_glance_what_a_room_is():
    """The owner, 25 Dec: a visitor understood neither "The shelf" nor which five doors there are."""
    _, page = the_house()
    assert page.count(">PLUGINS</text>") == 2
    assert "shelf" not in re.sub(r"<[^>]*>", " ", page).lower()
    assert re.findall(r">(CLI|REST|MCP|Web|Apps)</text>", page) == ["CLI", "REST", "MCP", "Web", "Apps"] * 2


def test_every_command_in_the_house_is_a_command_of_hz():
    reference = (ROOT / "docs/CLI_REFERENCE.md").read_text()
    for command in (room.command for room in cut_open.ROOMS if room.command):
        words = command.split()
        size = next(n for n in range(len(words), 1, -1) if f"# `{' '.join(words[:n])}`\n" in reference)
        assert size >= 3, command
        section = reference.split(f"# `{' '.join(words[:size])}`\n", 1)[1].split("\n#", 1)[0]
        for option in (word for word in words[size:] if word.startswith("--")):
            assert f"`{option}" in section, command
        usage = section.split("```console\n$ ", 1)[1].split("\n", 1)[0].removeprefix(" ".join(words[:size]))
        needed = [word for word in usage.split() if not word.startswith("[")]
        given = [word for word in words[size:] if not word.startswith("--")]
        assert len(given) >= len(needed), f"{command}: copied as it is, it lacks {needed}"


def test_the_house_promises_only_what_the_gate_holds():
    """A contract's draft stays on the machine, and a browser page opens without a yes: only what acts for you waits."""
    guide = (ROOT / "docs/guides/how-it-works.md").read_text()
    page = the_house(full=True)[1]
    assert "drafts stay on your machine" in " ".join((ROOT / "docs/HEINZELMAENNCHEN.md").read_text().lower().split())
    assert "Gate" not in guide.split("## The way of a draft", 1)[1].split("## The way of an action", 1)[0]
    assert all(claim not in page + guide for claim in ("Nothing leaves", "Only a yes", "Only your yes"))


def test_what_the_house_calls_not_built_is_still_not_built():
    """When one of these ships, the sentence under the drawing goes, and the drawing gets a new room."""
    guide = (ROOT / "docs/HEINZELMAENNCHEN.md").read_text().split("### Not built yet", 1)[1]
    assert "- Writes into shared documents" in guide
    assert "- The team sink and team scope" in guide
    assert html.escape(cut_open.NOT_BUILT) in the_house()[1]


def test_the_full_page_says_more_and_links_from_its_own_place():
    _, page = the_house(page_url="guides/how-it-works/", full=True)
    assert 'href="../../CATALOG/"' in page
    assert all(html.escape(room.more.split("{")[0]) in page for room in cut_open.ROOMS)
    assert 'href="CATALOG/"' in the_house()[1]


def test_the_house_weighs_less_than_60_kilobytes_and_loads_nothing_else():
    _, page = the_house()
    assets = [(ROOT / "docs/assets/website" / name).read_text() for name in ("house.css", "house.js")]
    assert sum(len(gzip.compress(text.encode())) for text in (page, *assets)) < 60_000
    assert not re.search(r'(?:src|href)="https?:|url\((?!#)|@import|@font-face', "".join((page, *assets)))


# The front page: what a visitor sees first, and what must never ship.


def test_the_culture_band_is_an_advertisement_and_has_no_holes():
    """Facts about the album, the merch and the blog come from their owners; a value in [brackets] is still missing."""
    band = (ROOT / "docs/overrides/partials/culture-band.html").read_text()
    assert ">Advertisement<" in band
    assert re.findall(r"\[MEDIA:[^\]]*\]|#media-\w+", band) == []


def test_the_links_of_the_band_and_of_the_maker_are_plain_links_that_search_engines_follow():
    """Their purpose is to be followed: straight to the page, without a redirect, a tracker or a rel that forbids it."""
    band = (ROOT / "docs/overrides/partials/culture-band.html").read_text()
    targets = re.findall(r'"href": "([^"]*)"', band)
    assert len(targets) == 4
    assert all(
        re.fullmatch(r"https://(?:latent-heinzels|hard-felt)\.com/(?:[a-z0-9-]+/)?", target) for target in targets
    )
    assert re.findall(r'href="([^"]*)"', band) == ["{{ lead.href }}", "{{ item.href }}"]
    makers = [(ROOT / "docs/overrides" / name).read_text() for name in ("home.html", "partials/footer.html")]
    maker = {tuple(re.findall(r'<a href="(https://[^"/?]+/)" rel="me author">', text)) for text in makers}
    assert len(maker) == 1
    assert len(maker.pop()) == 1
    assert not re.search("nofollow|ugc|sponsored", " ".join((band, *makers)))


def test_the_front_page_puts_the_command_first_and_the_badges_last():
    home = (ROOT / "docs/README.md").read_text()
    order = ["# Less busywork.", "<!-- hz:try -->", "<!-- hz:house -->", "<!-- hz:home-gallery -->", 'class="hz-trust"']
    places = [home.index(piece) for piece in order]
    assert places == sorted(places)
    assert "uvx heinzel@latest" in pages.command("uvx heinzel@latest", "home-try")


def test_the_home_page_names_its_maker_once_near_the_end():
    template = (ROOT / "docs/overrides/home.html").read_text()
    assert template.count('rel="me author"') == 1
    assert template.index('rel="me author"') > template.index("{{ super() }}", template.index("block content"))
    footer = (ROOT / "docs/overrides/partials/footer.html").read_text()
    assert re.search(r"{% if not \(page and page\.is_homepage\) %}Made by <a [^>]+>[^<]+</a> · {% endif %}", footer)
