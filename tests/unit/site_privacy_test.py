"""The built site may request only its own origin; a reintroduced third-party load fails the site check."""

import importlib.util
import sys
from pathlib import Path

import pytest

pytestmark = pytest.mark.unit
ROOT = Path(__file__).resolve().parents[2]
OWN = "heinzel.team"


@pytest.fixture(scope="module")
def check():
    spec = importlib.util.spec_from_file_location("site_privacy", ROOT / "scripts" / "site_privacy.py")
    assert spec
    assert spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules["site_privacy"] = module
    spec.loader.exec_module(module)
    return module


def build(tmp_path: Path, html: str = "", css: str = "") -> Path:
    (tmp_path / "index.html").write_text(f"<!doctype html><html><head>{html}</head><body></body></html>")
    (tmp_path / "site.css").write_text(css)
    return tmp_path


@pytest.mark.parametrize(
    "html",
    [
        '<img src="https://badges.example.org/badge/a-b-green">',
        '<img srcset="/a.png 1x, https://cdn.example.org/a.png 2x" src="/a.png">',
        '<script src="//cdn.example.org/x.js"></script>',
        '<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Roboto">',
        '<link rel="preconnect" href="https://fonts.gstatic.com">',
        '<iframe src="https://www.youtube-nocookie.com/embed/abcdefghijk"></iframe>',
        '<video poster="https://i.ytimg.com/vi/x/hqdefault.jpg"></video>',
        '<div style="background:url(https://example.org/a.png)"></div>',
        "<style>@import 'https://fonts.example.org/f.css';</style>",
    ],
)
def test_a_third_party_load_in_a_page_fails(check, tmp_path, html):
    with pytest.raises(check.PrivacyError, match="Third-party loads"):
        check.static_privacy(build(tmp_path, html), OWN)


def test_a_third_party_font_in_a_stylesheet_fails(check, tmp_path):
    css = '@font-face{src:url("https://fonts.gstatic.com/s/roboto.woff2")}'
    with pytest.raises(check.PrivacyError, match=r"fonts\.gstatic\.com"):
        check.static_privacy(build(tmp_path, css=css), OWN)


def test_own_origin_relative_urls_and_followed_links_pass(check, tmp_path):
    html = (
        '<img src="/a.png"><img src="data:image/gif;base64,AAAA"><img src="https://heinzel.team/b.png">'
        '<link rel="canonical" href="https://heinzel.team/">'
        '<a href="https://www.youtube.com/watch?v=abcdefghijk">Listen on YouTube</a>'
    )
    check.static_privacy(build(tmp_path, html, "a{background:url(img/x.svg)}"), OWN)


def test_a_listed_host_passes_and_must_be_named_in_the_privacy_page(check, tmp_path, monkeypatch):
    monkeypatch.setattr(check, "THIRD_PARTY_HOSTS", {"badges.example.org": "status badge"})
    monkeypatch.setattr(check, "THIRD_PARTY_PAGES", {"badges.example.org": frozenset({""})})
    check.static_privacy(build(tmp_path, '<img src="https://badges.example.org/x.svg">'), OWN)
    for name in check.LEGAL_PAGES:
        (tmp_path / name).mkdir()
        (tmp_path / name / "index.html").write_text("no host here")
    with pytest.raises(check.PrivacyError, match=r"badges\.example\.org is listed but not named"):
        check.legal_pages_name_hosts(tmp_path)
    (tmp_path / "privacy" / "index.html").write_text("badges.example.org")
    check.legal_pages_name_hosts(tmp_path)


def test_a_listed_host_on_a_page_it_is_not_listed_for_fails(check, tmp_path, monkeypatch):
    """Bead edsr: the privacy page promises the badges on the homepage only, so a badge elsewhere must fail."""
    monkeypatch.setattr(check, "THIRD_PARTY_HOSTS", {"badges.example.org": "status badge"})
    monkeypatch.setattr(check, "THIRD_PARTY_PAGES", {"badges.example.org": frozenset({""})})
    site = build(tmp_path)
    (site / "catalog").mkdir()
    (site / "catalog" / "index.html").write_text('<img src="https://badges.example.org/x.svg">')
    with pytest.raises(check.PrivacyError, match=r"badges\.example\.org \(catalog/index\.html"):
        check.static_privacy(site, OWN)
    (site / "catalog" / "index.html").write_text("")
    (site / "site.css").write_text("a{background:url(https://badges.example.org/x.svg)}")  # a stylesheet is every page
    with pytest.raises(check.PrivacyError, match=r"badges\.example\.org \(site\.css"):
        check.static_privacy(site, OWN)


@pytest.mark.parametrize(
    ("file", "page"),
    [("index.html", ""), ("catalog/index.html", "catalog/"), ("404.html", "404.html"), ("site.css", None)],
)
def test_a_built_file_is_checked_as_the_page_a_browser_visits(check, file, page):
    assert check.page_of(Path(file)) == page


def test_the_unlisted_hosts_of_a_page_view(check, monkeypatch):
    monkeypatch.setattr(check, "THIRD_PARTY_PAGES", {"badges.example.org": frozenset({""})})
    assert check.unlisted({"badges.example.org", "cdn.example.org"}, "") == ["cdn.example.org"]
    assert check.unlisted({"badges.example.org"}, "catalog/") == ["badges.example.org"]
    assert check.unlisted({"badges.example.org"}, None) == ["badges.example.org"]


def test_every_listed_host_names_its_pages(check):
    assert set(check.THIRD_PARTY_PAGES) == set(check.THIRD_PARTY_HOSTS)
    assert all(check.THIRD_PARTY_PAGES.values())


def test_the_legal_pages_are_in_the_footer_of_every_page():
    footer = (ROOT / "docs/overrides/partials/footer.html").read_text()
    for page in ("imprint/", "privacy/"):
        assert f"'{page}' | url" in footer
    assert "impressum" not in footer
    assert "datenschutz" not in footer


BADGE_HOSTS = {"img.shields.io", "sonarcloud.io"}


def trust_badges() -> list[tuple[str, str, str]]:
    """The homepage's check badges as (link, image, alt text)."""
    from html.parser import HTMLParser

    section = (
        (ROOT / "docs/README.md").read_text(encoding="utf-8").split('class="hz-trust-links"')[1].split("</div>")[0]
    )
    found: list[tuple[str, str, str]] = []

    class Badges(HTMLParser):
        link = ""

        def handle_starttag(self, tag, attrs):
            values = dict(attrs)
            if tag == "a":
                self.link = values.get("href") or ""
            if tag == "img":
                found.append((self.link, values.get("src") or "", values.get("alt") or ""))

    Badges().feed(section)
    return found


def test_the_homepage_shows_five_live_check_badges_from_the_listed_hosts(check):
    """6rnr: the browser loads the five badges; each keeps its link and alt text, from a host the site names."""
    from urllib.parse import urlsplit

    badges = trust_badges()
    assert len(badges) == 5
    assert {urlsplit(image).netloc for _link, image, _alt in badges} == BADGE_HOSTS
    for link, image, alt in badges:
        assert link.startswith("https://")
        assert image.startswith("https://")
        assert alt.strip()
    assert set(check.THIRD_PARTY_HOSTS) == BADGE_HOSTS
    assert all(reason.strip() for reason in check.THIRD_PARTY_HOSTS.values())


def test_the_badge_hosts_are_named_in_the_privacy_page():
    privacy = (ROOT / "docs/privacy.md").read_text(encoding="utf-8")
    for host in BADGE_HOSTS:
        assert host in privacy


def test_the_site_build_never_downloads_the_badges():
    """The privacy plugin leaves the badge hosts to the browser, so a strict build never waits on them."""
    from fnmatch import fnmatch
    from urllib.parse import urlsplit

    config = (ROOT / "mkdocs.yml").read_text(encoding="utf-8")
    plugin = config.split("  - privacy:", 1)[1].split("\nextra_css:", 1)[0]
    patterns = [line.strip()[2:].strip() for line in plugin.splitlines() if line.strip().startswith("- ")]
    for _link, image, _alt in trust_badges():
        parts = urlsplit(image)
        assert any(fnmatch(parts.netloc + parts.path, pattern) for pattern in patterns), image
