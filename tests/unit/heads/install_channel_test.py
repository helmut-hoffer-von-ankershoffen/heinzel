"""The standard installer follows the kept update channel and never puts an older app on newer data (ADR 0114)."""

import json
from contextlib import nullcontext
from types import SimpleNamespace
from urllib.error import HTTPError

import pytest
from packaging.version import Version

from heinzel import Config, HeinzelError, Settings
from heinzel.heads import _install_channel as channel
from heinzel.heads import bootstrap, install
from heinzel.heads._tool_install import ToolTarget
from heinzel.heads.cli import _uninstall
from heinzel.kernel import EdgeRelease
from heinzel.modules.system import _channel_file
from heinzel.services.install import _reinstall_advice as advice

pytestmark = pytest.mark.unit

STABLE = "0.9.98"


def digest(version):
    return version.encode().hex().ljust(64, "0")


def published(version, *, core_digest=None):
    names = {"heinzel": version, "heinzel-unforeseen": "0.4.0"}
    artifacts = []
    for name, number in names.items():
        filename = f"{name.replace('-', '_')}-{number}-py3-none-any.whl"
        artifacts.append(
            {
                "name": name,
                "version": number,
                "filename": filename,
                "sha256": (core_digest or digest(version)) if name == "heinzel" else "b" * 64,
                "url": f"{install.PROFILE_ROOT}/app-v{version}/{filename}",
            }
        )
    return {"format": 2, "core_version": version, "sdk": 1, "artifacts": artifacts}


class Releases:
    """Published hz releases with their acceptance markers; `error` stands for an unreadable candidate list."""

    def __init__(self, *versions, accepted=()):
        self.versions, self.markers, self.error = versions, {item: digest(item) for item in accepted}, None

    def _check(self):
        if self.error is not None:
            raise self.error

    def edge_release(self, _timeout):
        self._check()
        return self.edge_wheel(str(max(map(Version, self.versions))), 1)

    def beta_release(self, _timeout):
        self._check()
        plain = [item for item in map(Version, self.versions) if not item.is_prerelease]
        return self.edge_wheel(str(max(plain)), 1)

    def edge_wheel(self, version, _timeout):
        if version not in self.versions:
            msg = "withdrawn"
            raise ValueError(msg)
        return EdgeRelease(version, "https://example.invalid/wheel", digest(version))

    def accepted_wheel(self, version, _timeout):
        return self.markers.get(version)


@pytest.fixture
def mac(tmp_path, monkeypatch):
    """A Mac without the tool: its configuration file, kept folders, and the published releases and profiles."""
    config, data, state = tmp_path / "config", tmp_path / "data", tmp_path / "state"
    for folder in (config, data, state):
        folder.mkdir()
    for name, folder in (("CONFIG_HOME", config), ("DATA_DIR", data), ("STATE_DIR", state)):
        monkeypatch.setenv(f"HZ_{name}", str(folder))
    for name in ("HZ_APP_PROFILE", "HZ_UPDATE_CHANNEL"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.chdir(tmp_path)
    found = SimpleNamespace(
        config=config / "config.toml",
        data=data,
        state=state,
        target=ToolTarget(tmp_path / "tools", tmp_path / "bin"),
        releases=Releases("0.9.98", "0.9.99rc20", "0.9.99rc21", accepted=("0.9.99rc20", "0.9.99rc21")),
        profiles={version: published(version) for version in ("0.9.98", "0.9.99rc20", "0.9.99rc21")},
        read=[],
    )

    def read(source, _limit):
        found.read.append(source)
        version = source.removeprefix(f"{install.PROFILE_ROOT}/app-v").removesuffix("/standard.json")
        if version not in found.profiles:
            raise HTTPError(source, 404, "gone", {}, None)
        return json.dumps(found.profiles[version]).encode()

    class Opener:
        def open(self, *_args, **_kwargs):
            return nullcontext(SimpleNamespace(url=install.PROFILE_TAG + STABLE))

    monkeypatch.setattr(install, "_read", read)
    monkeypatch.setattr(install, "build_opener", lambda *_args: Opener())
    monkeypatch.setattr(install, "release_source", lambda _settings: found.releases)
    monkeypatch.setattr(install, "find_uv", lambda: "/fixture/uv")
    monkeypatch.setattr(install, "resolve_target", lambda _uv, **_kwargs: found.target)
    monkeypatch.setattr(install, "prepare", lambda *_args: pytest.fail("Nothing may be downloaded"))
    monkeypatch.setattr(install, "prepare_tools", lambda *_args, **_kwargs: [])
    return found


def choose(mac, name):
    mac.config.write_text(f'[hz]\nupdate_channel = "{name}"\n')


def wrote(mac, version):
    (mac.data / "standard-app.json").write_text(json.dumps({"core_version": version}))


def dry_run(capsys, *arguments):
    status = install.main(["--dry-run", *arguments])
    captured = capsys.readouterr()
    return status, captured.out, captured.err


@pytest.mark.parametrize("name", ["edge", "main"])
def test_a_kept_edge_channel_installs_the_newest_accepted_candidate(mac, capsys, name):
    choose(mac, name)
    wrote(mac, "0.9.99rc21")
    status, out, _err = dry_run(capsys)
    assert status == 0
    assert "Heinzelmännchen 0.9.99rc21: heinzel 0.9.99rc21" in out


@pytest.mark.parametrize("name", ["stable", "release", None])
def test_stable_and_a_fresh_mac_install_the_latest_stable_without_asking_for_candidates(mac, monkeypatch, capsys, name):
    if name is not None:
        choose(mac, name)
    monkeypatch.setattr(install, "release_source", lambda _settings: pytest.fail("Stable asks for no candidate"))
    status, out, err = dry_run(capsys)
    assert (status, err) == (0, "")
    assert f"Heinzelmännchen {STABLE}: " in out


@pytest.mark.parametrize(
    "case",
    [(None, "edge", STABLE), ("stable", "edge", STABLE), ("edge", "stable", "0.9.99rc21")],
)
def test_a_projects_file_never_decides_the_channel(mac, monkeypatch, tmp_path, capsys, case):
    user, project, version = case
    if user is not None:
        choose(mac, user)
    monkeypatch.setattr(channel.Path, "home", lambda: tmp_path / "home")
    folder = tmp_path / "repository/below"
    folder.mkdir(parents=True)
    (folder.parent / "hz.toml").write_text(f'[hz]\nupdate_channel = "{project}"\n')
    monkeypatch.chdir(folder)
    assert f"Heinzelmännchen {version}: " in dry_run(capsys)[1]


@pytest.mark.parametrize("origin", ["home", "environment"])
def test_only_the_environment_counts_beside_the_persons_file_as_for_the_updater(
    mac, monkeypatch, tmp_path, capsys, origin
):
    home = tmp_path / "home"
    home.mkdir()
    monkeypatch.setattr(channel.Path, "home", lambda: home)
    choose(mac, "stable")
    if origin == "home":
        (home / "hz.toml").write_text('[hz]\nupdate_channel = "edge"\n')
    else:
        monkeypatch.setenv("HZ_UPDATE_CHANNEL", "edge")
    updater = Config.load(home).settings(Settings, "hz").update_channel  # as the daemon loads it
    expected = "edge" if origin == "environment" else "stable"  # an hz.toml, also at home, can't choose the channel
    assert updater == channel.installer_settings().update_channel == expected
    assert ("Heinzelmännchen 0.9.99rc21: " in dry_run(capsys)[1]) is (origin == "environment")


@pytest.mark.parametrize("content", ['[hz]\nui_port = "nightly"\n', "[hz\n", b"\xff"])
def test_unreadable_settings_stop_before_any_app_is_chosen(mac, capsys, content):
    mac.config.write_bytes(content if isinstance(content, bytes) else content.encode())
    assert install.main([]) == 1
    message = capsys.readouterr().err
    assert "Your Heinzel settings" in message
    assert "nothing was changed" in message
    assert "nightly" not in message
    assert mac.read == []


def test_a_channel_only_a_newer_hz_knows_installs_stable_and_says_so(mac, capsys):
    choose(mac, "nightly")
    status, out, err = dry_run(capsys)
    assert status == 0
    assert f"Heinzelmännchen {STABLE}: " in out
    assert "hz.update_channel names an update channel this version does not know" in err
    assert "follows Stable" in err
    assert "nightly" not in err


@pytest.mark.parametrize(
    ("name", "expected"),
    [("beta", "0.9.100"), ("edge", "0.9.101.dev3"), ("dev", "0.9.101.dev3"), ("stable", STABLE)],
)
def test_the_installer_follows_the_updaters_rule_on_every_channel(mac, capsys, name, expected):
    choose(mac, name)
    mac.releases = Releases(STABLE, "0.9.100", "0.9.101.dev3", accepted=("0.9.100", "0.9.101.dev3"))
    mac.profiles |= {version: published(version) for version in ("0.9.100", "0.9.101.dev3")}
    status, out, _err = dry_run(capsys)
    assert status == 0
    assert f"Heinzelmännchen {expected}: " in out


def test_a_build_without_an_app_gives_way_to_the_one_before_it(mac, capsys):
    choose(mac, "dev")
    mac.releases = Releases(STABLE, "0.9.101.dev2", "0.9.101.dev3", accepted=("0.9.101.dev2", "0.9.101.dev3"))
    mac.profiles["0.9.101.dev2"] = published("0.9.101.dev2")
    assert "Heinzelmännchen 0.9.101.dev2: " in dry_run(capsys)[1]


def test_the_way_back_to_a_candidate_names_its_wheel_because_it_is_not_on_pypi(mac, capsys):
    wrote(mac, "0.9.100")
    assert dry_run(capsys)[0] == 1
    wrote(mac, "0.9.100")
    message = dry_run(capsys)[2]
    assert "uvx --from https://github.com/helmut-hoffer-von-ankershoffen/heinzel/releases/download/v0.9.100/" in message
    assert "heinzel-0.9.100-py3-none-any.whl hz-install --profile" in message


def test_a_uv_tool_does_not_vouch_for_an_app_in_another_python(mac, monkeypatch, capsys):
    wrote(mac, "0.9.99rc21")
    mac.target.prefix.mkdir(parents=True)
    monkeypatch.setattr(install.Installation, "installed_core_version", lambda _self: "0.9.99rc21")
    assert dry_run(capsys)[0] == 0
    assert dry_run(capsys, "--python", "/isolated/bin/python")[0] == 1


@pytest.mark.parametrize("arguments", [[], ["--dry-run"], ["--python", "/isolated/bin/python"]])
def test_data_of_a_newer_app_refuses_the_older_one_and_names_the_command(mac, capsys, arguments):
    wrote(mac, "0.9.99rc21")
    assert install.main(arguments) == 1
    message = capsys.readouterr().err
    assert "written by 0.9.99rc21, which is newer than 0.9.98" in message
    assert "nothing was changed" in message
    url = f"{install.PROFILE_ROOT}/app-v0.9.99rc21/standard.json"
    assert f"`uvx --from heinzel==0.9.99rc21 hz-install --profile {url}`, or name another app with --profile" in message


def test_edge_never_goes_below_the_kept_candidate_either(mac, capsys):
    choose(mac, "edge")
    wrote(mac, "0.9.99rc22")  # published, but not accepted
    mac.releases.versions += ("0.9.99rc22",)
    status, _out, err = dry_run(capsys)
    assert status == 1
    assert "written by 0.9.99rc22, which is newer than 0.9.99rc21" in err


def test_a_named_profile_is_the_persons_choice(mac, capsys):
    wrote(mac, "0.9.99rc21")
    status, out, _err = dry_run(capsys, "--profile", f"{install.PROFILE_ROOT}/app-v{STABLE}/standard.json")
    assert status == 0
    assert f"Heinzelmännchen {STABLE}: " in out


@pytest.mark.parametrize(
    "case",
    [
        (("0.9.100.dev40",), "0.9.100-dev.40, the newest build on Dev, run `uv tool install --managed-python"),
        (("0.9.100.dev31",), "0.9.100-dev.31, the newest build on Dev, run `uv tool install --managed-python"),
        (("0.9.100.dev30",), "no newer release is published yet, so wait for the next one"),
        (("0.9.100",), "to install 0.9.100, the newest that fits it, run `uvx --from https://github.com/"),
    ],
)
@pytest.mark.parametrize("name", ["dev", "stable"])
def test_data_of_a_deleted_build_names_the_newest_one_never_the_old(mac, capsys, case, name):
    """The advice named the build that wrote the data, which is deleted after a few days."""
    published_now, names = case
    choose(mac, name)
    wrote(mac, "0.9.100.dev31")
    mac.releases = Releases(STABLE, *published_now, accepted=published_now)
    status, _out, err = dry_run(capsys)
    assert status == 1
    assert "written by 0.9.100-dev.31" in err
    assert names in err
    assert ("without its plugins. Then run `hz system plugin restore --confirm`" in err) is ("uv tool install" in names)
    assert ("`hz system plugin add clock --confirm`" in err) is ("uv tool install" in names)
    assert ("dev31-py3" in err) is (published_now == ("0.9.100.dev31",))


@pytest.mark.parametrize(("version", "said"), [("0.9.100.dev31", True), ("0.9.99rc21", False), ("0.9.98", False)])
def test_the_uninstall_says_when_the_plugins_do_not_come_back(mac, monkeypatch, capsys, version, said):
    choose(mac, "dev")
    monkeypatch.setattr(_uninstall, "__version__", version)
    monkeypatch.setattr(_uninstall, "_desktop", lambda: None)
    assert _uninstall.main(["--dry-run"]) == 0
    assert ("hz system plugin restore --confirm" in capsys.readouterr().out) is said


def test_an_unpublished_writer_has_no_command_to_offer(mac, capsys):
    wrote(mac, "0.9.99.dev4+gabc")
    status, _out, err = dry_run(capsys)
    assert status == 1
    assert "name the one you want with --profile" in err
    assert "uvx" not in err


@pytest.mark.parametrize(("installed", "status"), [("0.9.99rc21", 0), ("0.9.97", 1), (None, 0)])
def test_a_newer_installed_app_stays_so_its_repair_is_not_refused(mac, monkeypatch, capsys, installed, status):
    wrote(mac, "0.9.99rc21")
    mac.target.prefix.mkdir(parents=True)

    def version(_self):
        if installed is None:
            msg = "cannot be inspected"
            raise HeinzelError(msg)
        return installed

    monkeypatch.setattr(install.Installation, "installed_core_version", version)
    assert dry_run(capsys)[0] == status


def test_missing_uv_folders_mean_no_installed_app(mac, monkeypatch, capsys):
    def missing(_uv, **_kwargs):
        raise FileNotFoundError

    monkeypatch.setattr(install, "resolve_target", missing)
    wrote(mac, "0.9.99rc21")
    assert dry_run(capsys)[0] == 1


@pytest.mark.parametrize("error", [OSError("offline"), ValueError("not JSON"), TypeError("no list")])
def test_an_unreadable_candidate_list_fails_closed_with_advice(mac, capsys, error):
    choose(mac, "edge")
    mac.releases.error = error
    assert install.main([]) == 1
    message = capsys.readouterr().err
    assert "release candidates could not be read; nothing was changed" in message
    assert "--profile" in message
    assert mac.read == []


def test_a_channel_file_nested_too_deeply_stops_the_installer_with_one_sentence(mac, monkeypatch, capsys):
    """It ended in a traceback: the reader let Python's RecursionError through."""
    choose(mac, "beta")
    monkeypatch.setattr(_channel_file._github, "read_asset", lambda _url, _timeout: b"[" * 200_000)
    file = _channel_file.ChannelFile(_channel_file.REPOSITORY, None, {"0" * 16: "A" * 43 + "="})
    monkeypatch.setattr(mac.releases, "beta_release", file.read)
    status, _out, err = dry_run(capsys)
    assert status == 1
    assert "nothing was changed: the signed list of new releases can't be used: it is no signed file." in err
    assert "Traceback" not in err


@pytest.mark.parametrize("marker", [None, "", "c" * 64])
def test_a_candidate_without_the_updaters_proof_is_passed_over(mac, capsys, marker):
    choose(mac, "edge")
    mac.releases.markers["0.9.99rc21"] = marker
    assert "Heinzelmännchen 0.9.99rc20: " in dry_run(capsys)[1]


def test_withdrawn_and_unpublished_candidates_are_passed_over(mac, capsys):
    choose(mac, "edge")
    mac.releases = Releases("0.9.99rc18", "0.9.99rc21", accepted=("0.9.99rc18", "0.9.99rc21"))
    mac.profiles = {"0.9.99rc18": published("0.9.99rc18")}
    assert "Heinzelmännchen 0.9.99rc18: " in dry_run(capsys)[1]


@pytest.mark.parametrize(("code", "status"), [(404, 0), (503, 1)])
def test_only_not_found_means_a_candidate_is_gone(mac, monkeypatch, capsys, code, status):
    choose(mac, "edge")
    mac.releases.markers = {}

    def answer(_version, _timeout):
        url = "https://example.invalid"
        raise HTTPError(url, code, "", {}, None)

    monkeypatch.setattr(
        mac.releases, "edge_release", lambda _timeout: EdgeRelease("0.9.99rc21", "", digest("0.9.99rc21"))
    )
    monkeypatch.setattr(mac.releases, "edge_wheel", answer)
    assert dry_run(capsys)[0] == status


def test_an_unreachable_candidate_profile_never_becomes_an_older_app(mac, monkeypatch, capsys):
    choose(mac, "edge")

    def refuse(source, _limit):
        raise HTTPError(source, 503, "", {}, None)

    monkeypatch.setattr(install, "_read", refuse)
    status, _out, err = dry_run(capsys)
    assert status == 1
    assert "HTTP 503" in err


def test_a_profile_with_another_core_than_the_accepted_wheel_is_refused(mac, capsys):
    choose(mac, "edge")
    mac.profiles["0.9.99rc21"] = published("0.9.99rc21", core_digest="d" * 64)
    status, _out, err = dry_run(capsys)
    assert status == 1
    assert "not the wheel that passed the acceptance tests" in err


def test_a_final_release_without_an_app_never_hides_the_command_for_the_kept_candidate(mac, capsys):
    choose(mac, "edge")
    wrote(mac, "0.9.99rc21")
    mac.releases = Releases(STABLE, "0.9.99rc21", "0.9.99", accepted=("0.9.99rc21",))
    status, _out, err = dry_run(capsys)
    assert status == 1
    assert advice.exact_command(Version("0.9.99rc21")) in err


def test_edge_takes_stable_once_it_is_the_newest(mac, capsys):
    choose(mac, "edge")
    mac.releases = Releases(STABLE, "0.9.98rc3", accepted=("0.9.98rc3",))
    assert f"Heinzelmännchen {STABLE}: " in dry_run(capsys)[1]


def test_every_kept_record_counts_and_damaged_ones_do_not(mac, monkeypatch, tmp_path):
    settings = Settings(data_dir=mac.data, state_dir=mac.state)
    monkeypatch.setattr(advice, "desktop_isolated", lambda: False)
    monkeypatch.setattr(channel.Path, "home", lambda: tmp_path)
    assert advice.kept_version(settings) is None
    wrote(mac, "not a version")
    assert advice.kept_version(settings) is None
    wrote(mac, "0.9.90")
    assert str(advice.kept_version(settings)) == "0.9.90"
    (mac.state / "daemon").mkdir()
    (mac.state / "daemon/heartbeat.json").write_text('{"version": "0.9.91"}')
    assert str(advice.kept_version(settings)) == "0.9.91"
    stream = mac.state / "state/adoption"
    stream.mkdir(parents=True)
    (stream / "2026-11.jsonl").write_text('{"hz": "0.9.95"}\n')
    (stream / "2026-12.jsonl").write_text('{"hz": "0.9.94"}\n{"hz": "0.9.92"}\n{"hz"')
    assert str(advice.kept_version(settings)) == "0.9.92"
    record = tmp_path / ".config/heinzel/desktop-installation.json"
    record.parent.mkdir(parents=True)
    record.write_text('{"release": "0.9.93", "a_field_of_tomorrow": 1}')
    assert str(advice.kept_version(settings)) == "0.9.93"
    record.unlink()
    record.symlink_to(mac.data / "standard-app.json")
    assert str(advice.kept_version(settings)) == "0.9.92"


def test_the_bare_launchers_recovery_follows_the_channel_too(mac, monkeypatch, tmp_path):
    choose(mac, "edge")
    monkeypatch.setattr(channel.Path, "home", lambda: tmp_path / "home")
    project = tmp_path / "repository"
    project.mkdir()
    (project / "hz.toml").write_text('[hz]\nupdate_channel = "stable"\n')  # a project's file has no say
    monkeypatch.chdir(project)
    answers = [bootstrap.OrphanedChangeError(tmp_path)]

    def installed_app():
        if answers:
            raise answers.pop()
        return tmp_path / "hz"

    monkeypatch.setattr(bootstrap, "installed_app", installed_app)
    monkeypatch.setattr(bootstrap, "resolve_target", lambda _uv: mac.target)
    monkeypatch.setattr(bootstrap.Installation, "installed_core_version", lambda _self: "0.9.99rc20")
    monkeypatch.setattr(install, "existing_requirements", lambda _prefix: [])
    monkeypatch.setattr(install, "retained_plugin_conflicts", lambda *_args: [])
    monkeypatch.setattr(install, "main", lambda *_args, **_kwargs: 0)
    assert bootstrap._ensure_app(interactive=False) == tmp_path / "hz"


@pytest.mark.parametrize(
    ("name", "running", "command"),
    [
        ("stable", "0.9.98", "uvx heinzel@latest"),
        ("edge", "0.9.98", "uvx heinzel@latest"),
        ("edge", "0.9.99rc21", "uvx heinzel@0.9.99rc21"),
        (None, "0.9.99rc21", "uvx heinzel@0.9.99rc21"),
        ("stable", "0.9.99rc21", advice.exact_command(Version("0.9.99rc21"))),
        ("edge", "0.9.99.dev1", "uvx heinzel@latest"),
        ("edge", "0.9.99.dev1+gabc", "uvx heinzel@latest"),
        ("edge", "unknown", "uvx heinzel@latest"),
    ],
)
def test_the_uninstall_advice_fits_the_channel(name, running, command):
    assert advice.reinstall_command(name, running) == command


def test_the_uninstall_preview_names_the_command_for_the_kept_channel(mac, monkeypatch, capsys):
    choose(mac, "edge")
    monkeypatch.setattr(_uninstall, "__version__", "0.9.99rc21")
    monkeypatch.setattr(_uninstall, "_desktop", lambda: None)
    assert _uninstall.main(["--dry-run"]) == 0
    assert "Install again any time with `uvx heinzel@0.9.99rc21`.\nNothing was changed." in capsys.readouterr().out
    assert _uninstall.main(["--dry-run", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["reinstall"] == "uvx heinzel@0.9.99rc21"
