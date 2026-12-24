"""The proof that Stable moves to a candidate and back, on a stand-in Mac, and what keeps it off a real one."""

import hashlib
import importlib.util
import io
import json
import plistlib
import sys
import zipfile
from pathlib import Path

import pytest
import yaml

pytestmark = pytest.mark.unit
ROOT = Path(__file__).resolve().parents[2]


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, ROOT / path)
    assert spec
    assert spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


proof = load("stable_update", "scripts/acceptance/stable_update.py")
STABLE, NEW, COMMIT = "0.9.99", "0.9.101", "a" * 40


def wheel(version):
    packed = io.BytesIO()
    with zipfile.ZipFile(packed, "w") as archive:
        # ZipInfo's own fixed date: the same bytes, and so the same digest, at any time.
        archive.writestr(zipfile.ZipInfo("heinzel/__init__.py"), f"version = {version!r}")
        archive.writestr(zipfile.ZipInfo(f"heinzel-{version}.dist-info/RECORD"), "rewritten by the installer")
    return packed.getvalue()


DIGEST = hashlib.sha256(wheel(NEW)).hexdigest()


class StandIn:
    """A Mac whose hz behaves as documented; a test breaks one thing."""

    def __init__(self):
        self.environ = {"GITHUB_RUN_ID": "33"}
        self.why_not = ""
        self.core = self.service = self.bundle = None
        self.plugins, self.disabled, self.settings, self.marks = {}, set(), {}, []
        self.channel, self.pid, self.waited = "stable", 0, 0
        self.found = NEW  # what the updater finds on Beta
        self.service_follows = self.app_follows = self.data_stays = self.app_changes = True
        self.kind, self.electron = None, False  # the kind of the installed app; whether Stable's release has Electron
        self.log, self.errors, self.different = [], {}, []

    def refusal(self):
        return self.why_not

    def run(self, *command, seconds=0):
        assert seconds
        assert command[:2] == ("uvx", "--from")
        assert self.core is None, "hz never downgrades in place: the exact app needs a computer without hz"
        version = command[2].removeprefix("heinzel==")
        assert command[3:] == ("hz-install", "--no-tools", "--profile", f"{proof.APPS}/app-v{version}/standard.json")
        self.log.append(f"install {version}")
        self.core = version
        self.plugins |= {proof.PLUGIN: "1.0.0", proof.SWITCHED_OFF: "1.0.0"}

    def app(self, *arguments):
        electron = "electron" in arguments
        self.log.append(f"app {arguments[0]}{' electron' if electron else ''}")
        self.bundle = self.core if arguments[0] == "install" else None
        self.kind = None if self.bundle is None else proof.ELECTRON if electron else proof.NATIVE

    def hz(self, *arguments, seconds=0):
        assert self.core
        name = " ".join(arguments[1:3])
        answers = {
            "info": lambda: {"version": self.core, "plugin_errors": self.errors},
            "plugin list": lambda: [
                {"distribution": key, "version": value, "enabled": key not in self.disabled}
                for key, value in self.plugins.items()
            ],
            "plugin add": lambda: self.plugins.update({arguments[3]: "1.0.0"}),
            "plugin disable": lambda: self.disabled.add(arguments[3]),
            "config set": lambda: self.settings.update({arguments[3]: json.loads(arguments[4])}),
            "config get": lambda: {"value": self.settings.get(arguments[3])},
            "bookmark add": lambda: self.marks.append({"url": arguments[3]}),
            "bookmark list": lambda: {"bookmarks": self.marks},
            "daemon install": self.start,
            "daemon restart": self.start,
            "daemon status": lambda: {
                "loaded": True,
                "owned": True,
                "supervisor": {"pid": self.pid, "version": self.service},
            },
            "channel --to": lambda: setattr(self, "channel", arguments[3]) or {"channel": self.channel},
            "update": self.update,
            "uninstall --yes": self.uninstall,
        }
        return answers[name]()

    def start(self):
        self.pid, self.service = self.pid + 1, self.core

    def update(self):
        before = self.core
        if self.channel == "beta":
            self.log.append("hz system update")
            self.core = self.found
            self.plugins[proof.PLUGIN] = "1.2.0"
            if self.service_follows:
                self.start()
            if self.app_follows:
                self.bundle = self.core
                self.kind = proof.NATIVE if self.app_changes else self.kind
            if not self.data_stays:
                self.marks.clear()
        return {"updated": before != self.core, "before": before, "after": self.core, "message": "a message"}

    def uninstall(self):
        self.log.append("hz system uninstall")
        self.core = self.service = None
        del self.plugins[proof.PLUGIN], self.plugins[proof.SWITCHED_OFF]

    def download(self, url):
        version = url.rpartition("/v")[2].partition("/")[0] if "/app-v" not in url else url.split("/app-v")[1][:-14]
        if url.endswith(".whl"):
            return wheel(version)
        parts = [("heinzel", DIGEST if version == NEW else "0" * 64), (proof.PLUGIN, "1" * 64)]
        plugin = "1.1.0" if version == NEW else "1.0.0"
        artifacts = [
            {"name": name, "version": plugin if name == proof.PLUGIN else version, "sha256": digest}
            for name, digest in parts
        ]
        return json.dumps({"core_version": version, "artifacts": artifacts}).encode()

    def published(self, url):
        assert url == f"{proof.CORE}/v{STABLE}/desktop-artifact-manifest.json"
        return self.electron

    def app_version(self):
        return self.bundle

    def app_id(self):
        return self.kind

    def alive(self, pid):
        return pid == self.pid

    def service_loaded(self):
        return self.service is not None

    def installed(self):
        return self.core is not None

    def differing(self, content):
        assert content == wheel(NEW)
        return self.different

    def wait(self, seconds):
        self.waited += seconds


def prove(mac, tmp_path):
    output = tmp_path / "stable-update.json"
    arguments = ["--version", NEW, "--stable", STABLE, "--commit", COMMIT, "--wheel-sha256", DIGEST]
    code = proof.main([*arguments, "--output", str(output)], mac)
    return code, json.loads(output.read_text())


def test_stable_moves_to_the_candidate_by_its_own_updater_and_back(tmp_path, capsys):
    mac = StandIn()
    code, result = prove(mac, tmp_path)
    assert code == 0, result
    assert mac.log == [
        f"install {STABLE}",
        "app install",
        "hz system update",
        "app uninstall",
        "hz system uninstall",
        f"install {STABLE}",
        "app install",
    ]
    assert result["versions"] == {
        "stable": {"cli": STABLE, "service": STABLE, "app": STABLE, "plugin": "heinzel-clock 1.0.0"},
        "candidate": {"cli": NEW, "service": NEW, "app": NEW, "plugin": "heinzel-clock 1.2.0"},
        "back": {"cli": STABLE, "service": STABLE, "app": STABLE, "plugin": "heinzel-clock 1.0.0"},
    }
    assert mac.marks == [{"url": proof.BOOKMARK}]
    assert f"| Candidate | {NEW} | {NEW} | {NEW} | heinzel-clock 1.2.0 |" in capsys.readouterr().out


def test_an_electron_app_of_stable_becomes_the_native_one_by_the_same_update(tmp_path, capsys):
    mac = StandIn()
    mac.electron = True
    code, result = prove(mac, tmp_path)
    assert code == 0, result
    assert mac.log[-2:] == ["app install electron", "hz system update"]
    assert (mac.kind, mac.bundle) == (proof.NATIVE, NEW)
    assert result["versions"]["from_electron"]["app"] == NEW
    assert "| Candidate, from the Electron app |" in capsys.readouterr().out


@pytest.mark.parametrize("broken_part", ["app_changes", "app_follows"])
def test_an_electron_app_that_stays_fails_the_run_that_passed_so_far(tmp_path, broken_part):
    mac = StandIn()
    mac.electron = True
    install = mac.app

    def app(*arguments):
        install(*arguments)
        setattr(mac, broken_part, "electron" not in arguments)

    mac.app = app
    code, result = prove(mac, tmp_path)
    assert code == 1
    assert (result["updated"], result["returned"]) == (True, True)
    assert result["failed"]["step"] == f"update to {NEW} from the Electron app"
    assert f"the Mac app is {proof.ELECTRON}, not the native one" in result["failed"]["why"]


def test_the_two_bundle_ids_are_hzs_own():
    from heinzel.services.core import _desktop_app

    assert (proof.NATIVE, proof.ELECTRON) == (_desktop_app.NATIVE_ID, _desktop_app.ELECTRON_ID)


def test_the_promotion_reads_exactly_this_result(tmp_path, monkeypatch):
    """The two scripts share only this file: what one writes, the other must accept."""
    _, result = prove(StandIn(), tmp_path)
    promotion = load("release_promote_for_update", "scripts/release_promote.py")
    run = {
        "id": 33,
        "status": "completed",
        "conclusion": "success",
        "actor": {"login": "owner"},
        "triggering_actor": {"login": "owner"},
    }
    stages = promotion.script("release_stage")
    monkeypatch.setattr(stages, "base_on_main", lambda *_: "b" * 40)
    monkeypatch.setattr(stages, "ran_on_main", lambda _, row, path, title, since: row is run and since == "b" * 40)
    monkeypatch.setattr(stages, "runs_titled", lambda *_: [run])
    monkeypatch.setattr(stages, "run_file", lambda *_: json.dumps(result).encode())
    world = type("World", (), {"read": None, "download": None, "operators": "owner"})
    facts = promotion.Facts(COMMIT, {}, STABLE, DIGEST)
    told = promotion.prove_stable_update(world, facts, promotion.Request(NEW))
    assert told == f"{STABLE} to {NEW} and back in run 33"


def broken(**fields):
    def act(mac):
        for name, value in fields.items():
            setattr(mac, name, value)

    return act


@pytest.mark.parametrize(
    ("change", "step", "why", "updated"),
    [
        (broken(why_not="not a throwaway Mac"), "check this Mac", "not a throwaway Mac", False),
        (broken(found=STABLE), f"update to {NEW}", f"from {STABLE} to {STABLE}: a message", False),
        (broken(found="0.9.102"), f"update to {NEW}", "to 0.9.102", False),
        (broken(different=["heinzel/__init__.py"]), f"update to {NEW}", "1 installed files differ", False),
        (broken(service_follows=False), f"update to {NEW}", f"service runs {STABLE}, not {NEW}", False),
        (broken(app_follows=False), f"update to {NEW}", f"the Mac app is {STABLE}, not {NEW}", False),
        (
            broken(app_id=lambda: proof.ELECTRON),
            f"update to {NEW}",
            f"the Mac app is {proof.ELECTRON}, not the native one",
            False,
        ),
        (broken(data_stays=False), f"update to {NEW}", "changed the person's data", False),
        (broken(errors={"clock": "no module"}), f"install Stable {STABLE}", "plugins do not load: clock", False),
        (broken(uninstall=lambda: None), f"go back to {STABLE}", "still installed after its uninstall", True),
    ],
)
def test_the_first_failure_ends_the_run_and_is_named(tmp_path, change, step, why, updated):
    mac = StandIn()
    change(mac)
    code, result = prove(mac, tmp_path)
    assert code == 1
    assert (result["updated"], result["returned"]) == (updated, False)
    assert result["failed"]["step"] == step
    assert why in result["failed"]["why"]


HOSTED = {"GITHUB_ACTIONS": "true", "RUNNER_ENVIRONMENT": "github-hosted"}
OWN = {
    "GITHUB_ACTIONS": "true",
    "RUNNER_ENVIRONMENT": "self-hosted",
    "RUNNER_NAME": "ghr-mini-1-20261222-120000",
    "HEINZEL_VM_RUNNER": "ephemeral-jit",
}


@pytest.mark.parametrize(
    ("env", "platform", "clean"),
    [
        (HOSTED, "darwin", True),
        (OWN, "darwin", True),
        ({}, "darwin", False),  # a person's Mac
        (HOSTED, "linux", False),
        (OWN | {"RUNNER_NAME": "mini"}, "darwin", False),
        (OWN | {"HEINZEL_VM_RUNNER": ""}, "darwin", False),
        (HOSTED | {"GITHUB_ACTIONS": ""}, "darwin", False),
    ],
)
def test_it_refuses_every_computer_that_is_not_thrown_away(monkeypatch, tmp_path, env, platform, clean):
    monkeypatch.setattr(proof.sys, "platform", platform)
    monkeypatch.setattr(proof, "APPLICATION", tmp_path / "Applications/Heinzelmaennchen.app")
    mac = proof.Mac(env | {"HOME": str(tmp_path)})
    assert (mac.refusal() == "") is clean
    (tmp_path / ".local/bin").mkdir(parents=True)
    (tmp_path / ".local/bin/hz").touch()
    assert mac.refusal() != ""  # also a runner that has hz already
    assert load("policy_for_update", "scripts/release_signing_policy.py").VM_RUNNER.pattern == proof.VM_RUNNER.pattern


def test_hz_sees_no_token_except_where_the_mac_app_is_checked(tmp_path):
    mac = proof.Mac({"HOME": str(tmp_path), "PATH": "/usr/bin:/bin", "GH_TOKEN": "t", "UV_FROZEN": "1"})
    shown = mac.run("/usr/bin/env")
    assert "GH_TOKEN" not in shown
    assert "UV_FROZEN" not in shown
    assert "GH_TOKEN=t" in mac.run("/usr/bin/env", token=True)
    with pytest.raises(proof.NotProvenError, match="ended 1"):
        mac.run("/usr/bin/false")


def test_the_installed_files_and_the_app_are_read_from_the_disk(monkeypatch, tmp_path):
    mac = proof.Mac({"HOME": str(tmp_path)})
    packages = tmp_path / ".local/share/uv/tools/heinzel/lib/python3.15/site-packages"
    (packages / "heinzel").mkdir(parents=True)
    source = packages / "heinzel/__init__.py"
    source.write_text(f"version = {NEW!r}")
    assert mac.differing(wheel(NEW)) == []
    source.write_text("changed")
    assert mac.differing(wheel(NEW)) == ["heinzel/__init__.py"]
    monkeypatch.setattr(proof, "APPLICATION", tmp_path / "Heinzelmaennchen.app")
    assert mac.app_version() is None
    (tmp_path / "Heinzelmaennchen.app/Contents").mkdir(parents=True)
    plist = tmp_path / "Heinzelmaennchen.app/Contents/Info.plist"
    plist.write_bytes(plistlib.dumps({"CFBundleShortVersionString": NEW, "CFBundleIdentifier": proof.NATIVE}))
    assert (mac.app_version(), mac.app_id()) == (NEW, proof.NATIVE)


def test_the_workflow_is_a_dry_run_by_default_and_writes_nothing():
    data = yaml.safe_load((ROOT / ".github/workflows/stable-update.yml").read_text(encoding="utf-8"))
    assert data[True]["workflow_dispatch"]["inputs"]["apply"]["default"] is False  # yaml reads `on` as True
    assert data["run-name"] == "Stable update v${{ inputs.version }}${{ !inputs.apply && ' (dry run)' || '' }}"
    jobs = data["jobs"]
    assert {name: job.get("if") for name, job in jobs.items() if name != "pins"} == dict.fromkeys(
        ("prove", "measure"), "inputs.apply"
    )
    assert "write" not in {right for job in jobs.values() for right in job["permissions"].values()}
    assert "secrets." not in str(data)
    kept = [step["with"] for job in jobs.values() for step in job["steps"] if "upload-artifact" in step.get("uses", "")]
    assert [(row["name"], row["path"]) for row in kept] == [
        ("stable-update", "stable-update.json"),
        ("performance", "performance.json"),
    ]
