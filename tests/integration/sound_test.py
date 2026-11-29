"""Soundscapes end to end (ADR 0058): plugins offer them, the CLI and the web head list them, the pick round-trips,
the web head serves their audio, and the page admits the stream's one frame origin only while a stream is in effect.

`tests/fixtures/sound/heinzel_sound_demo` is a real plugin with a tiny CC0 layered soundscape (`demo`, paired with the
Acme theme); the Acme company layer in `tests/fixtures/layers` brings that theme. Nothing reaches the network.
"""

import importlib
import json
import shutil
import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from heinzel import Config, HeinzelError, Kernel, Module, ModuleRecord, Settings, SoundAssets, Soundscape, ThemeChoice
from heinzel.heads import web
from heinzel.heads.cli import build
from heinzel.kernel import SOUND_CSP, Origin, discover, user_config_dir, walk
from heinzel.modules.system.sound import SoundService

pytestmark = pytest.mark.integration

FIXTURES = Path(__file__).parents[1] / "fixtures"
PLUGINS = ("heinzel_acme", "heinzel_sound_demo")
ACME = ("heinzel_acme", "heinzel_acme_payments", "heinzel_acme_lisbon", "heinzel_acme_payments_checkout")
TOKEN = "s3ssion-token-for-tests"
AUTH = {"Authorization": f"Bearer {TOKEN}"}
FRAMED = f"{web.CSP}; frame-src https://www.youtube-nocookie.com https://www.youtube.com"
STREAM = {"kind": "stream", "stream": {"provider": "youtube", "video": "abcdefghijk"}}
TRACKS = [
    {"title": "One", "url": "https://media.heinzel.team/both/one.mp3", "type": "audio/mpeg", "duration_seconds": 61},
    {"title": "Two", "url": "https://media.heinzel.team/both/two.m4a", "type": "audio/mp4", "duration_seconds": 62},
]
MEDIA = "media-src https://media.heinzel.team"
NATIVE_ON = '[hz]\nfeatures = ["native_audio"]\n'


@pytest.fixture
def kernel(monkeypatch, settings: Settings):
    """Builds a kernel with the built-in modules, the plugins asked for (Acme and the demo by default) and `extra`."""
    monkeypatch.syspath_prepend(str(FIXTURES / "layers"))
    monkeypatch.syspath_prepend(str(FIXTURES / "sound"))

    def make(*plugins: str, extra: tuple[Module, ...] = ()) -> Kernel:
        records = discover(plugins=False)[0]
        for name in plugins or PLUGINS:
            origin = Origin(distribution=name.replace("_", "-"), version="1.0.0", builtin=False)
            records += walk(importlib.import_module(name), origin)
        test = Origin(distribution="heinzel-test", version="1.0.0", builtin=False)
        records += [ModuleRecord(qualname=module.name, module=module, origin=test) for module in extra]
        return Kernel(settings, records, config=Config(files=(), data={}))

    yield make
    for name in {*PLUGINS, *ACME}:  # imported afresh by the next test, so no test sees another's modules
        sys.modules.pop(name, None)


def hz(kernel: Kernel, *args: str, json_output: bool = True) -> tuple[int, object]:
    result = CliRunner().invoke(build(kernel), [*args, "--json"] if json_output else list(args))
    try:
        return result.exit_code, json.loads(result.output)
    except json.JSONDecodeError:
        return result.exit_code, result.output


def configure(text: str) -> None:
    user_config_dir().mkdir(parents=True, exist_ok=True)
    (user_config_dir() / "config.toml").write_text(text, encoding="utf-8")


def paired(name: str, module_name: str | None = None) -> Module:
    """A plugin outside every layer that offers a stream soundscape paired with the Acme theme."""
    module = Module(module_name or name, "Pairs with Acme.")
    module.soundscape(Soundscape.model_validate({"name": name, "title": name.title(), "pairs_with": ["acme"]} | STREAM))
    return module


@pytest.fixture
def static(tmp_path):
    (tmp_path / "index.html").write_text("<!doctype html><title>hz</title>", encoding="utf-8")
    (tmp_path / "favicon.svg").write_text("<svg xmlns='http://www.w3.org/2000/svg'/>", encoding="utf-8")
    return tmp_path


def client(kernel: Kernel, static: Path | None = None) -> TestClient:
    return TestClient(web.build(kernel, port=8000, token=TOKEN, static=static), base_url="http://127.0.0.1:8000")


def test_sound_is_off_by_default_and_lists_only_installed_contributions(kernel):
    code, listed = hz(kernel("heinzel_sound_demo"), "system", "sound", "list")
    assert code == 0, listed
    assert (listed["selected"], listed["effective"]) == ("off", "off")
    off, fm, demo = listed["soundscapes"]
    assert (off["name"], off["kind"], off["selected"], off["effective"]) == ("off", "off", True, True)
    assert (fm["name"], fm["title"], fm["module"], fm["plugin"]) == (
        "fixture-radio",
        "Fixture radio",
        "sound-demo",
        "heinzel-sound-demo",
    )
    assert fm["stream"] == {
        "provider": "youtube",
        "video": "abcdefghijk",
        "embed_url": "https://www.youtube-nocookie.com/embed/abcdefghijk",
        "frame_origin": "https://www.youtube-nocookie.com",
        "watch_url": "https://www.youtube.com/watch?v=abcdefghijk",
    }
    assert (demo["name"], demo["kind"], demo["plugin"], demo["pairs_with"]) == (
        "demo",
        "layers",
        "heinzel-sound-demo",
        ["acme"],
    )
    (layer,) = demo["layers"]
    assert layer["url"].startswith("/sound-assets/demo/layer-0.opus?v=")
    assert (layer["licence"], layer["signal"], layer["gain"]) == ("CC0-1.0", "daypart", 0.6)
    assert layer["curve"] == {"morning": 0.8, "day": 1.0, "evening": 0.5, "night": 0.2}
    assert [(e["kind"], e["licence"]) for e in demo["earcons"]] == [("draft", "CC0-1.0")]
    assert listed["signals"]["daypart"] in {"dawn", "morning", "day", "dusk", "evening", "night"}
    assert "weather.rain" not in listed["signals"]  # absent until a plugin publishes it
    assert (listed["volume"], listed["follow_theme"], listed["mute_in_meetings"]) == (50, False, True)
    assert listed["next"] == ["hz system sound use fixture-radio"]


def test_minimal_core_has_no_soundscape_content_and_keeps_a_fallback_theme(settings):
    records, errors = discover(plugins=False)
    hzk = Kernel(settings, records, errors, config=Config.empty())
    code, listed = hz(hzk, "system", "sound", "list")
    assert code == 0, listed
    assert [item["name"] for item in listed["soundscapes"]] == ["off"]
    assert listed["effective"] == "off"
    assert hz(hzk, "system", "theme", "list")[1]["selected"] == "default"


def test_sound_use_writes_the_user_setting_refuses_an_unknown_name_and_off_switches_it_off(kernel):
    hzk = kernel("heinzel_sound_demo")
    code, used = hz(hzk, "system", "sound", "use", "fixture-radio")
    assert code == 0, used
    assert (used["selected"], used["effective"]) == ("fixture-radio", "fixture-radio")
    assert '[system.sound]\nname = "fixture-radio"' in (user_config_dir() / "config.toml").read_text(encoding="utf-8")
    code, output = hz(hzk, "system", "sound", "use", "nope", json_output=False)
    assert code != 0
    assert "No soundscape is called 'nope'; available: off, fixture-radio, demo" in " ".join(str(output).split())
    assert hz(hzk, "system", "sound", "use", "off")[1]["effective"] == "off"


def test_a_soundscape_whose_plugin_is_gone_falls_back_to_off_and_says_so(kernel):
    configure('[system.sound]\nname = "rain"\n')
    listed = hz(kernel(), "system", "sound", "list")[1]
    assert listed["effective"] == "off"
    assert "No installed plugin offers the soundscape 'rain'" in listed["note"]
    assert listed["next"] == ["hz system sound use off"]


@pytest.mark.parametrize("invalid", ["volume = 400", 'name = "Invalid Name"'])
def test_invalid_sound_settings_fall_back_to_off_even_with_singularity_installed(kernel, static, invalid):
    configure(f"[system.sound]\n{invalid}\n")
    hzk = kernel(extra=(paired("singularity"),))
    listed = hz(hzk, "system", "sound", "list")[1]
    assert (listed["selected"], listed["effective"], listed["volume"]) == ("off", "off", 50)
    assert "isn't valid" in listed["note"]
    assert listed["next"] == ["hz system config reveal user"]
    assert client(hzk, static).get("/").headers["content-security-policy"] == web.CSP


def test_a_project_file_cannot_pick_a_soundscape_or_its_settings(kernel, tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    (tmp_path / "hz.toml").write_text(
        '[system.sound]\nname = "fixture-radio"\nvolume = 100\nfollow_theme = true\nmute_in_meetings = false\n',
        encoding="utf-8",
    )
    listed = hz(kernel(), "system", "sound", "list")[1]
    assert (listed["effective"], listed["volume"], listed["follow_theme"], listed["mute_in_meetings"]) == (
        "off",
        50,
        False,
        True,
    )


def test_follow_my_theme_plays_the_soundscape_that_pairs_with_the_theme_in_effect(kernel):
    hzk = kernel()
    hz(hzk, "system", "sound", "use", "fixture-radio")
    assert hz(hzk, "system", "sound", "list")[1]["effective"] == "fixture-radio"  # follow_theme is off
    configure('[system.sound]\nname = "fixture-radio"\nfollow_theme = true\n')
    assert hz(hzk, "system", "sound", "list")[1]["effective"] == "fixture-radio"  # the default theme pairs with none
    hz(hzk, "system", "theme", "use", "acme")
    listed = hz(hzk, "system", "sound", "list")[1]
    assert (listed["selected"], listed["effective"]) == ("fixture-radio", "demo")
    assert "The theme 'acme' brings its own soundscape, 'demo'" in listed["note"]
    assert [s["name"] for s in listed["soundscapes"] if s["effective"]] == ["demo"]


@pytest.mark.parametrize("name", ["fixture-radio", "demo", "off"])
def test_manual_soundscape_choice_turns_off_theme_following(kernel, name):
    hzk = kernel()
    configure('[system.theme]\nname = "acme"\n[system.sound]\nname = "fixture-radio"\nfollow_theme = true\n')
    assert hz(hzk, "system", "sound", "list")[1]["effective"] == "demo"
    selected = hz(hzk, "system", "sound", "use", name)[1]
    assert (selected["selected"], selected["effective"], selected["follow_theme"]) == (name, name, False)
    reloaded = hz(kernel(), "system", "sound", "list")[1]
    assert (reloaded["selected"], reloaded["effective"], reloaded["follow_theme"]) == (name, name, False)


def test_of_several_soundscapes_paired_with_one_theme_in_one_layer_the_first_by_name_wins(kernel):
    # The modules' names sort the other way round: the soundscape's name decides, not the module's.
    hzk = kernel("heinzel_acme", extra=(paired("zulu", "aaa"), paired("alpha", "zzz")))
    configure('[system.theme]\nname = "acme"\n[system.sound]\nfollow_theme = true\n')
    assert hz(hzk, "system", "sound", "list")[1]["effective"] == "alpha"


def test_the_more_specific_layer_wins_a_soundscape_name_and_an_org_and_site_tie_is_left_out(kernel):
    code, listed = hz(kernel(*ACME), "system", "sound", "list")
    assert code == 0, listed
    (radio,) = [s for s in listed["soundscapes"] if s["name"] == "acme-radio"]
    assert (radio["title"], radio["module"], radio["shadows"]) == ("Checkout radio", "acme-payments-checkout", ["acme"])
    assert "acme-warm-radio" not in [s["name"] for s in listed["soundscapes"]]
    (conflict,) = listed["conflicts"]
    assert conflict.startswith("acme-warm-radio: offered by acme-lisbon and acme-payments, an org and the site")
    assert hz(kernel(*ACME), "system", "sound", "use", "acme-warm-radio")[0] != 0
    output = hz(kernel(*ACME), "system", "sound", "list", json_output=False)[1]
    assert "Left out: acme-warm-radio" in " ".join(str(output).split())


def test_a_layer_whose_file_is_gone_after_import_drops_out_of_the_list_and_is_not_served(kernel, tmp_path, monkeypatch):
    copy = tmp_path / "sound"
    shutil.copytree(FIXTURES / "sound", copy)
    monkeypatch.syspath_prepend(str(copy))
    sys.modules.pop("heinzel_sound_demo", None)
    hzk = kernel("heinzel_sound_demo")
    (copy / "heinzel_sound_demo" / "soundscapes" / "sounds" / "hum.opus").unlink()
    web_client = client(hzk)
    listed = web_client.get("/api/system/sound/list", headers=AUTH)
    assert listed.status_code == 200, listed.text
    (demo,) = [s for s in listed.json()["soundscapes"] if s["name"] == "demo"]
    assert demo["layers"] == []
    assert [e["kind"] for e in demo["earcons"]] == ["draft"]
    assert web_client.get("/sound-assets/demo/layer-0.opus").status_code == 404


@pytest.mark.parametrize("how", ["module off", "service fails"])
def test_follow_my_theme_without_the_theme_module_plays_the_pick(kernel, monkeypatch, how):
    hzk = kernel()
    configure('[system.theme]\nname = "acme"\n[system.sound]\nname = "fixture-radio"\nfollow_theme = true\n')
    provides, resolve = hzk.provides, hzk.resolve
    if how == "module off":
        monkeypatch.setattr(hzk, "provides", lambda kind: kind is not ThemeChoice and provides(kind))
    else:

        def unbuildable(kind: type) -> object:
            if kind is ThemeChoice:
                msg = "No module provides ThemeChoice"
                raise HeinzelError(msg)
            return resolve(kind)

        monkeypatch.setattr(hzk, "resolve", unbuildable)
    listed = hz(hzk, "system", "sound", "list")[1]
    assert (listed["selected"], listed["effective"], listed["note"]) == ("fixture-radio", "fixture-radio", None)


def test_audio_answers_404_when_reading_it_fails(kernel, monkeypatch):
    def broken(*_: object) -> None:
        msg = "system.sound can't be built"
        raise HeinzelError(msg)

    monkeypatch.setattr(SoundService, "asset", broken)
    refused = client(kernel()).get("/sound-assets/demo/layer-0.opus")
    assert (refused.status_code, refused.headers["content-security-policy"]) == (404, web.CSP)


def test_the_cli_renders_the_soundscapes_with_the_one_in_effect_marked(kernel):
    code, output = hz(kernel("heinzel_sound_demo"), "system", "sound", "list", json_output=False)
    assert code == 0, output
    assert "*  off" in str(output)
    lines = [" ".join(line.split()) for line in str(output).splitlines()]
    assert any("fixture-radio Fixture radio stream (youtube)" in line for line in lines)
    assert not any("CEO mode" in line for line in lines)
    assert any("demo Demo hum 1 layer" in line for line in lines)


def test_the_web_head_lists_soundscapes_and_the_pick_round_trips_behind_the_token(kernel):
    web_client = client(kernel())
    assert web_client.get("/api/system/sound/list").status_code == 401
    assert web_client.get("/api/system/sound/list", headers=AUTH).json()["effective"] == "off"
    used = web_client.post("/api/system/sound/use", params={"name": "fixture-radio"}, headers=AUTH)
    assert used.status_code == 200, used.text
    assert web_client.get("/api/system/sound/list", headers=AUTH).json()["effective"] == "fixture-radio"


def test_the_web_head_serves_a_soundscapes_audio_typed_by_its_signature_without_the_token(kernel):
    web_client = client(kernel())
    listed = web_client.get("/api/system/sound/list", headers=AUTH).json()["soundscapes"]
    (demo,) = [s for s in listed if s["name"] == "demo"]
    for url in (demo["layers"][0]["url"], demo["earcons"][0]["url"]):
        served = web_client.get(url, headers={"Sec-Fetch-Site": "same-origin"})
        assert served.status_code == 200, served.text
        assert served.content.startswith(b"OggS")
        assert served.headers["content-type"] == "audio/ogg"
        assert served.headers["content-security-policy"] == SOUND_CSP
        assert served.headers["x-content-type-options"] == "nosniff"
        assert served.headers["cache-control"] == "public, max-age=31536000, immutable"


@pytest.mark.parametrize(
    "path",
    [
        "/sound-assets/demo/layer-0.ogg",  # the file is .opus: the extension must be the declared one's
        "/sound-assets/demo/layer-0.mp3",
        "/sound-assets/demo/layer-1.opus",
        "/sound-assets/demo/earcon-failed.opus",
        "/sound-assets/demo/hum.opus",
        "/sound-assets/demo/..%2Fdemo.toml",
        "/sound-assets/fixture-radio/layer-0.opus",
        "/sound-assets/nope/layer-0.opus",
        "/sound-assets/Demo/layer-0.opus",
    ],
)
def test_the_web_head_refuses_a_file_no_soundscape_ships(kernel, path):
    refused = client(kernel()).get(path)
    assert refused.status_code == 404
    assert refused.headers["content-security-policy"] == web.CSP


@pytest.mark.parametrize(
    "headers", [{"Host": "evil.example"}, {"Origin": "https://evil.example"}, {"Sec-Fetch-Site": "cross-site"}]
)
def test_audio_is_refused_to_another_host_or_site(kernel, headers):
    assert client(kernel()).get("/sound-assets/demo/layer-0.opus", headers=headers).status_code == 403


def test_the_page_admits_the_streams_frame_origin_only_while_a_stream_is_in_effect(kernel, static):
    web_client = client(kernel(), static)
    assert web_client.get("/").headers["content-security-policy"] == web.CSP  # off: no frame at all
    hz(kernel(), "system", "sound", "use", "fixture-radio")
    page = web_client.get("/contracts")
    assert page.headers["content-security-policy"] == FRAMED
    assert page.headers["x-frame-options"] == "DENY"
    # Nothing but the page: the API, the app's files and the audio keep the strict policy.
    assert web_client.get("/api/system/sound/list", headers=AUTH).headers["content-security-policy"] == web.CSP
    assert web_client.get("/favicon.svg").headers["content-security-policy"] == web.CSP
    hz(kernel(), "system", "sound", "use", "demo")
    assert web_client.get("/").headers["content-security-policy"] == web.CSP  # layered: no frame
    configure('[system.theme]\nname = "acme"\n[system.sound]\nname = "demo"\nfollow_theme = true\n')
    assert web_client.get("/").headers["content-security-policy"] == web.CSP


def test_follow_my_theme_to_a_stream_admits_its_frame_origin(kernel, static):
    hzk = kernel("heinzel_acme", extra=(paired("radio"),))
    configure('[system.theme]\nname = "acme"\n[system.sound]\nfollow_theme = true\n')
    assert client(hzk, static).get("/").headers["content-security-policy"] == FRAMED


def test_an_arbitrary_module_never_changes_frame_permissions(kernel, static):
    unrelated = Module("unforeseen", "An unrelated provider.")
    assert client(kernel(extra=(unrelated,)), static).get("/").headers["content-security-policy"] == web.CSP
    hzk = kernel("heinzel_sound_demo", extra=(unrelated,))
    hz(hzk, "system", "sound", "use", "fixture-radio")
    assert client(hzk, static).get("/").headers["content-security-policy"] == FRAMED


def test_the_page_admits_no_frame_when_the_sound_service_fails(kernel, static, monkeypatch):
    configure('[system.sound]\nname = "fixture-radio"\n')

    def broken(_: SoundService) -> str | None:
        raise RuntimeError

    monkeypatch.setattr(SoundService, "stream_provider", broken)
    assert client(kernel(), static).get("/").headers["content-security-policy"] == web.CSP


def test_the_page_admits_no_frame_for_a_provider_the_head_does_not_know(kernel, static, monkeypatch):
    monkeypatch.setattr(SoundService, "stream_provider", lambda _: "evil.example")
    assert client(kernel(), static).get("/").headers["content-security-policy"] == web.CSP


def test_no_audio_and_no_frame_when_the_sound_module_is_off(kernel, static, monkeypatch):
    configure('[system.sound]\nname = "fixture-radio"\n')
    hzk = kernel()
    web_client = client(hzk, static)
    monkeypatch.setattr(hzk, "provides", lambda kind: False)
    assert web_client.get("/").headers["content-security-policy"] == web.CSP
    assert web_client.get("/sound-assets/demo/layer-0.opus").status_code == 404


def both() -> Module:
    """A plugin offering one soundscape with a stream and tracks."""
    module = Module("both", "Offers both sources.")
    module.soundscape(Soundscape.model_validate({"name": "both", "title": "Both", "tracks": TRACKS} | STREAM))
    return module


def listed(hzk: Kernel) -> dict[str, dict[str, object]]:
    code, result = hz(hzk, "system", "sound", "list")
    assert code == 0, result
    assert isinstance(result, dict)
    return {item["name"]: item for item in result["soundscapes"]}


def test_with_native_audio_off_both_sources_are_exactly_the_stream(kernel):
    hzk = kernel("heinzel_sound_demo", extra=(both(), paired("plain")))
    found = listed(hzk)
    differs = {key for key, value in found["both"].items() if value != found["plain"][key]}
    assert differs == {"name", "title", "module", "pairs_with"}
    assert found["both"]["tracks"] == []


def test_with_native_audio_off_only_tracks_are_not_offered_or_picked(kernel):
    hzk = kernel("heinzel_sound_demo")
    assert "fixture-album" not in listed(hzk)
    code, _ = hz(hzk, "system", "sound", "use", "fixture-album")
    assert code == 1


@pytest.mark.parametrize(("name", "policy"), [("fixture-album", web.CSP), ("both", FRAMED)])
def test_with_native_audio_off_the_page_admits_no_media(kernel, static, name, policy):
    configure(f'[system.sound]\nname = "{name}"\n')
    hzk = kernel("heinzel_sound_demo", extra=(both(),))
    assert client(hzk, static).get("/").headers["content-security-policy"] == policy


def test_with_native_audio_on_tracks_are_listed_in_their_order_and_picked(kernel):
    configure(NATIVE_ON)
    hzk = kernel("heinzel_sound_demo", extra=(both(),))
    code, result = hz(hzk, "system", "sound", "use", "fixture-album")
    assert code == 0, result
    found = listed(hzk)
    assert found["fixture-album"]["effective"] is True
    assert found["fixture-album"]["stream"] is None
    assert [track["title"] for track in found["fixture-album"]["tracks"]] == ["First tone", "Second tone", "Third tone"]
    assert found["both"]["tracks"] == TRACKS
    assert found["both"]["stream"]["video"] == "abcdefghijk"


@pytest.mark.parametrize(
    ("name", "policy"),
    [
        ("off", web.CSP),
        ("demo", web.CSP),
        ("fixture-radio", FRAMED),
        ("fixture-album", f"{web.CSP}; {MEDIA}"),
        ("both", f"{FRAMED}; {MEDIA}"),
    ],
)
def test_the_page_admits_only_the_media_origin_of_the_tracks_in_effect(kernel, static, name, policy):
    configure(f'{NATIVE_ON}[system.sound]\nname = "{name}"\n')
    web_client = client(kernel("heinzel_sound_demo", extra=(both(),)), static)
    assert web_client.get("/contracts").headers["content-security-policy"] == policy
    assert web_client.get("/api/system/sound/list", headers=AUTH).headers["content-security-policy"] == web.CSP
    assert web_client.get("/favicon.svg").headers["content-security-policy"] == web.CSP


def test_the_environment_switches_native_audio_on(kernel, monkeypatch):
    monkeypatch.setenv("HZ_FEATURES", "native_audio")
    assert "fixture-album" in listed(kernel("heinzel_sound_demo"))


def test_a_projects_file_cannot_switch_native_audio_on(kernel, static, tmp_path, monkeypatch):
    project = tmp_path / "cloned"
    project.mkdir()
    (project / "hz.toml").write_text(NATIVE_ON, encoding="utf-8")
    monkeypatch.chdir(project)
    configure('[system.sound]\nname = "both"\n')
    hzk = kernel("heinzel_sound_demo", extra=(both(),))
    assert "fixture-album" not in listed(hzk)
    assert client(hzk, static).get("/").headers["content-security-policy"] == FRAMED


def test_a_projects_file_cannot_switch_native_audio_off(kernel, tmp_path, monkeypatch):
    project = tmp_path / "cloned"
    project.mkdir()
    (project / "hz.toml").write_text("[hz]\nfeatures = []\n", encoding="utf-8")
    monkeypatch.chdir(project)
    configure(NATIVE_ON)
    assert "fixture-album" in listed(kernel("heinzel_sound_demo"))


def test_native_audio_stays_off_while_the_hz_table_is_invalid(kernel, static):
    web_client = client(kernel("heinzel_sound_demo", extra=(both(),)), static)
    # It turns invalid while the server runs.
    configure('[hz]\nfeatures = ["native_audio"]\nui_port = 1\n[system.sound]\nname = "both"\n')
    assert web_client.get("/").headers["content-security-policy"] == FRAMED


def test_a_failing_media_lookup_keeps_the_streams_frame(kernel, static, monkeypatch):
    configure(f'{NATIVE_ON}[system.sound]\nname = "both"\n')

    def broken(_: SoundService) -> tuple[str, ...]:
        raise RuntimeError

    monkeypatch.setattr(SoundService, "media_origins", broken)
    hzk = kernel("heinzel_sound_demo", extra=(both(),))
    assert client(hzk, static).get("/").headers["content-security-policy"] == FRAMED


def test_the_page_admits_no_media_origin_the_head_does_not_know(kernel, static, monkeypatch):
    configure(f'{NATIVE_ON}[system.sound]\nname = "fixture-album"\n')
    monkeypatch.setattr(SoundService, "media_origins", lambda _: ("https://evil.example",))
    assert client(kernel("heinzel_sound_demo"), static).get("/").headers["content-security-policy"] == web.CSP


@pytest.mark.parametrize("broken", [b"[hz\n", b'title = "\xe9"\n'], ids=["not TOML", "not UTF-8"])
def test_a_broken_configuration_leaves_layered_files_served_and_the_page_strict(kernel, static, broken):
    web_client = client(kernel("heinzel_sound_demo"), static)
    configure("")
    assert web_client.get("/sound-assets/demo/layer-0.opus").status_code == 200
    (user_config_dir() / "config.toml").write_bytes(broken)  # it breaks while the server serves
    assert web_client.get("/sound-assets/demo/layer-0.opus").status_code == 200
    assert web_client.get("/").headers["content-security-policy"] == web.CSP


def test_only_the_core_sound_service_can_open_a_media_origin(settings, static):
    module = Module("stand-in", "Replaces the sound service.")

    class Replacement(SoundAssets):
        def stream_provider(self) -> str | None:
            return None

        def media_origins(self) -> tuple[str, ...]:
            return ("https://media.heinzel.team",)

    module.service(SoundAssets, Replacement)
    record = ModuleRecord(
        qualname=module.name,
        module=module,
        origin=Origin(distribution="heinzel-test", version="1.0.0", builtin=False),
    )
    hzk = Kernel(settings, [record], config=Config(files=(), data={}))
    assert web.page_csp(hzk) == web.CSP


def test_a_media_origin_is_matched_whole_never_as_a_prefix(kernel, static, monkeypatch):
    origins = ("https://media.heinzel.tea", "https://media.heinzel.team")
    monkeypatch.setattr("heinzel.kernel.MEDIA_ORIGINS", origins)
    monkeypatch.setattr("heinzel.modules.system.sound._service.MEDIA_ORIGINS", origins)
    configure(f'{NATIVE_ON}[system.sound]\nname = "fixture-album"\n')
    policy = client(kernel("heinzel_sound_demo"), static).get("/").headers["content-security-policy"]
    assert policy == f"{web.CSP}; {MEDIA}"


def test_a_soundscape_the_feature_hides_says_what_it_needs(kernel):
    configure('[system.sound]\nname = "fixture-album"\n')
    hzk = kernel("heinzel_sound_demo")
    code, result = hz(hzk, "system", "sound", "list")
    assert code == 0, result
    assert "native_audio" in result["note"]
    code, said = hz(hzk, "system", "sound", "use", "fixture-album")
    assert code == 1
    assert "native_audio" in str(said)


def test_the_list_names_tracks_in_words(kernel, monkeypatch):
    monkeypatch.setenv("COLUMNS", "200")
    configure(NATIVE_ON)
    code, text = hz(kernel("heinzel_sound_demo", extra=(both(),)), "system", "sound", "list", json_output=False)
    assert code == 0, text
    words = " ".join(str(text).split())
    assert "3 tracks" in words
    assert "2 tracks, stream" in words


def test_singularity_is_the_default_once_a_plugin_offers_it_and_silent_while_none_does(kernel):
    listed = hz(kernel(extra=()), "system", "sound", "list")[1]
    assert (listed["selected"], listed["effective"], listed["note"]) == ("off", "off", None)
    hzk = kernel(extra=(paired("singularity"),))
    listed = hz(hzk, "system", "sound", "list")[1]
    assert (listed["selected"], listed["effective"], listed["note"]) == ("singularity", "singularity", None)
    configure("[system.sound]\nvolume = 30\n")  # another key set: the soundscape is still the default
    assert hz(hzk, "system", "sound", "list")[1]["effective"] == "singularity"


def test_an_explicit_choice_beats_the_default_off_included_and_a_missing_one_still_says_so(kernel):
    hzk = kernel(extra=(paired("singularity"), paired("other")))
    configure('[system.sound]\nname = "off"\n')
    assert hz(hzk, "system", "sound", "list")[1]["effective"] == "off"
    configure('[system.sound]\nname = "other"\n')
    assert hz(hzk, "system", "sound", "list")[1]["effective"] == "other"
    configure('[system.sound]\nname = "rain"\n')
    listed = hz(hzk, "system", "sound", "list")[1]
    assert listed["effective"] == "off"
    assert "No installed plugin offers the soundscape 'rain'" in listed["note"]


def test_desktop_album_policy_only_admits_the_fixed_film_locations(kernel, static):
    browser = client(kernel(), static)
    header = {"user-agent": "Workspace/1 HeinzelAlbum/1"}
    digest = "306c4b7f00c9f89aa80b624f7dcaeace22c52a14ece3b3f7a1e9b107d6c0f126"
    policy = browser.get("/", headers=header).headers["content-security-policy"]
    assert (
        policy == f"{web.CSP}; media-src https://latent-heinzels.heinzel.team/media/sha256/{digest}.mp4 "
        f"https://latentheinzels.heinzel.team/media/sha256/{digest}.mp4 heinzel-album://film/{digest}.mp4"
    )
    assert browser.get("/", headers={"user-agent": "OtherHeinzelAlbum/1"}).headers["content-security-policy"] == web.CSP
    assert browser.get("/favicon.svg", headers=header).headers["content-security-policy"] == web.CSP
