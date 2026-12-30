"""One failure is not kept for good: what hz remembers about GitHub, PyPI, the calendar and the sign-in."""

import ast
import json
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest

from heinzel.heads import _desktop_ahead
from heinzel.heads.web import _meeting_hold
from heinzel.kernel import HeinzelError
from heinzel.modules.org import _meetings_cache
from heinzel.modules.system import _channel_file, _channel_list, _github, _release_index, _release_pages, _service
from heinzel.modules.system.plugin import _feed, _needs
from heinzel.modules.system.plugin import _service as _plugin_service
from heinzel.modules.system.runner import _probe
from heinzel.modules.system.updater import _github_kept
from heinzel.services.core import _github_limit
from heinzel.testing import FakeClock, scaled
from tests._fail_closed import ROOT, Kept, assert_failure_not_kept, failures, give, http_error, ids
from tests.unit.modules import channel_file_test

pytestmark = pytest.mark.unit

RELEASE = {"tag_name": "v0.9.100", "draft": False, "prerelease": False, "published_at": "2026-12-22T10:00:00Z"}


def lost():
    """How a read by HTTP fails: without JSON of its own, for the callers decode it."""
    return {
        name: failure
        for name, failure in failures().items()
        if name in {"no network", "a time limit", "a server error"}
    }


def moved_datetime(world):
    """A `datetime` whose `now` is the real one plus what the case let pass."""

    class Moved(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime.now(tz) + timedelta(seconds=world.now)

    return Moved


def after(seconds):
    def later(world):
        world.now += seconds

    return later


# ------------------------------------------------------------------------------------------------ GitHub and PyPI


def ask_list(source, world):
    world.patch.setattr(_channel_list, "datetime", moved_datetime(world))
    world.patch.setattr(_release_pages._github, "get_json", source)
    return _channel_list.ChannelList("o/r", world.tmp).read(30, 1.0)


def ask_index(source, world):
    world.patch.setattr(_release_index, "_get", lambda *_: (200, '"e"', json.dumps(source()).encode()))
    return _release_index.project(1.0, world.tmp)


def ask_confirmed(source, world):
    world.patch.setattr(_github, "get_json", source)
    lookup = _release_index.Lookup("o/r", _service.RELEASE_WHEELS, world.tmp)
    return lookup.confirm(_release_index.IndexRelease(_release_index.Version("0.9.100"), "a" * 64, None), 1.0)


def ask_time(source, world):
    world.patch.setattr(_github, "get_json", source)
    world.patch.setattr(_service, "installed_releases", lambda _: SimpleNamespace(repository="o/r"))
    return _service.release_time(None, world.tmp, "0.9.100", "").source


def ask_kept_answers(source, world):
    if not hasattr(world, "answers"):
        world.answers = _github_kept.KeptAnswers(lambda: world.now)
    world.patch.setattr(_github_kept, "get_json", source)
    return world.answers("https://api.github.com/repos/o/r/releases", None, 1.0)


def not_found():
    return {"it is not there yet": http_error(404, "Not Found")}


def ask_limit(source, world):
    """The first request is refused for the limit; the next one is asked again once GitHub's time is over."""
    world.patch.setattr(_github_limit, "_path", lambda: world.tmp / "limit.json")
    now = 1_000_000.0 + world.now
    if _github_limit.waits_until(now) is not None:
        return "waits"
    if source() == "refused":
        _github_limit.refused(403, {"X-RateLimit-Remaining": "0", "X-RateLimit-Reset": str(int(now) + 1800)}, now)
        return "refused"
    return "asked"


def ask_feed(source, world):
    world.patch.setattr(_feed, "_fetch", lambda *_: (200, None, json.dumps(source()).encode()))
    return _feed.load_feed("https://heinzel.team/catalog.json", world.tmp, now=1_000_000.0 + world.now)


def ask_channel(source, world):
    file = _channel_file.ChannelFile(_channel_file.REPOSITORY, world.tmp, channel_file_test.KEYS)
    answers = {}

    def read(*_args):
        if "one" not in answers:
            answers["one"] = source()
        return answers["one"]

    world.patch.setattr(_channel_file, "_own_address", read)
    world.patch.setattr(_channel_file, "_github_address", lambda *_: give(OSError("no network")))
    return file.read(1.0)


# ------------------------------------------------------------------------------------------------ this computer


def ask_probe(source, world):
    return _probe.remembered("kept-test", source, clock=lambda: world.now)


def signed_out():
    return {"signed out just now": "signed out", "the CLI fails": OSError("no claude")}


def ask_meetings(source, world):
    if not hasattr(world, "cache"):
        world.cache = _meetings_cache.MeetingsCache()
        world.cache.clock = lambda: world.now
        world.patch.setattr(_meetings_cache, "read_all", lambda _loaders: source())
    answer = world.cache.reads("key", {})
    if (refreshing := world.cache.refreshing()) is not None:
        refreshing.join(scaled(5))
        answer = world.cache.reads("key", {})
    return answer


def ask_hold(source, world):
    """The page asks whether a meeting is on; the countdown's own read failed before."""
    if not hasattr(world, "hold"):
        world.clock = FakeClock()
        world.patch.setattr(_meeting_hold, "SYSTEM_CLOCK", world.clock)
        world.patch.setattr(_meeting_hold, "on_screen", lambda read, *_: read == "a meeting")
        world.hold = _meeting_hold.MeetingHold(source)
    return world.hold(scaled(5))


def ask_app(source, world):
    """The Mac app is fetched ahead; a failed try stands for half an hour."""
    if not hasattr(world, "ahead"):
        world.ahead = _desktop_ahead.AppAhead()
        world.patch.setattr(_desktop_ahead._desktop_kept, "ready", lambda *_: False)
        world.patch.setattr("heinzel.heads._desktop_closing.verified_archive", lambda *_: source())
    now = datetime(2026, 12, 22, 12, tzinfo=UTC) + timedelta(seconds=world.now)
    if world.ahead.waits("0.9.100", now):
        return "waits"
    with world.ahead.trying("0.9.100", now):
        world.ahead.fetch("0.9.100", now)
    return "fetched"


def ask_needs(source, world):
    """What an installed plugin requires, read from its repository by the updater's repair."""
    if not hasattr(world, "service"):
        world.clock = FakeClock()
        world.patch.setattr(_needs, "SYSTEM_CLOCK", world.clock)
        plugin = SimpleNamespace(distribution="heinzel-x", version="1.0", revision="a" * 40)
        settings = SimpleNamespace(state_dir=world.tmp)
        world.service = SimpleNamespace(
            _kernel=SimpleNamespace(settings=settings),
            _unreadable=_needs.Unread(),
            installed=lambda: [plugin],
            _installed_requires=lambda _: source(),
            _versions_now=dict,
            _repair_bindings=lambda *_a, **_k: [],
        )
    _plugin_service.PluginService._repair(world.service, automatic=True)
    memory = _plugin_service._NeedsMemory(world.tmp / _plugin_service.NEEDS_FILE)
    return memory.requires(f"heinzel-x@1.0@{'a' * 40}")


def pass_clock(seconds):
    return lambda world: world.clock.advance(seconds)


KEPT = [
    Kept(
        function=_channel_list.ChannelList.read,
        ask=ask_list,
        good=[RELEASE],
        wanted=lambda found: bool(found) and found[0]["tag_name"] == "v0.9.100",
        failures=lambda: {**lost(), "an answer that is no list": {"message": "Bad credentials"}},
        later=after(_channel_list.KEPT.total_seconds()),
    ),
    Kept(
        function=_release_index.project,
        ask=ask_index,
        good={"releases": {"0.9.100": []}},
        wanted=lambda found: "0.9.100" in found["releases"],
        failures=lambda: {**lost(), "an answer that is no document": []},
    ),
    Kept(
        function=_release_index.Lookup.confirm,
        ask=ask_confirmed,
        good=RELEASE,
        wanted=lambda found: found[0] is True,
        failures=lambda: {
            **lost(),
            "still held for acceptance": RELEASE | {"prerelease": True},
            "an answer without the flag": {"tag_name": "v0.9.100"},
        },
    ),
    Kept(
        function=_service.release_time,
        ask=ask_time,
        good=RELEASE,
        wanted=lambda source: source == "github",
        failures=lambda: {**lost(), "not published yet": RELEASE | {"published_at": None}},
    ),
    Kept(
        function=_github_kept.KeptAnswers.__call__,
        ask=ask_kept_answers,
        good=[RELEASE],
        wanted=lambda found: found == [RELEASE],
        failures=lost,
    ),
    Kept(
        function=_github_kept.KeptAnswers.__call__,
        ask=ask_kept_answers,
        good=[RELEASE],
        wanted=lambda found: found == [RELEASE],
        failures=not_found,
        later=after(_github_kept.HOUR),
    ),
    Kept(
        function=_github_limit.waits_until,
        ask=ask_limit,
        good="answered",
        wanted=lambda answer: answer == "asked",
        failures=lambda: {"the limit is used up": "refused"},
        later=after(1801),
    ),
    Kept(
        function=_feed.load_feed,
        ask=ask_feed,
        good={"format": 1, "plugins": []},
        wanted=lambda found: found == [],
        failures=lambda: {**lost(), "an answer that is no catalog": []},
    ),
    Kept(
        function=_channel_file.ChannelFile.read,
        ask=ask_channel,
        good=channel_file_test.signed(channel_file_test.content()),
        wanted=lambda found: found is not None and found.serial == 5,
        failures=lambda: {
            **lost(),
            "a cut file": b'{"payload": "',
            "a file that expired": channel_file_test.signed(channel_file_test.content(serial=4, age=timedelta(days=9))),
        },
    ),
    Kept(
        function=_probe.remembered,
        ask=ask_probe,
        good="signed in",
        wanted=lambda answer: answer == "signed in",
        failures=signed_out,
        later=after(_probe.TTL),
        forget=_probe.forget,
    ),
    Kept(
        function=_meetings_cache.MeetingsCache.reads,
        ask=ask_meetings,
        good="the calendar",
        wanted=lambda answer: answer == "the calendar",
        failures=lambda: {"no network": OSError("no network"), "nobody signed in": HeinzelError("sign in")},
    ),
    Kept(
        function=_meeting_hold.MeetingHold.__call__,
        ask=ask_hold,
        good="a meeting",
        wanted=bool,
        failures=lambda: {"the calendar can't be read": HeinzelError("no calendar"), "no meeting": None},
        later=pass_clock(_meeting_hold.LOOK_AGAIN),
    ),
    Kept(
        function=_desktop_ahead.AppAhead.fetch,
        ask=ask_app,
        good=None,
        wanted=lambda answer: answer == "fetched",
        failures=lambda: {"no network": HeinzelError("no network"), "a time limit": TimeoutError("slow")},
        later=after(_desktop_ahead.AGAIN.total_seconds()),
    ),
    Kept(
        function=_plugin_service.PluginService._repair,
        ask=ask_needs,
        good=(),
        wanted=lambda found: found == [],
        failures=lambda: {"it can't be read": None},
        later=pass_clock(_needs.READ_AGAIN),
    ),
]


@pytest.mark.parametrize("kept", KEPT, ids=ids(KEPT))
def test_the_next_try_after_one_failure_succeeds(kept):
    assert_failure_not_kept(kept)


WHOLE_PROCESS = {
    "_light_imports.py:_loads_lightly": "a package is loaded once; an unreadable record loads it as Python always does",
    "modules/ui/browser/cookie/_sites.py:_rules": "reads a list that ships with hz; a failed read is not kept",
    "modules/system/notify/_push_seal.py:_suite": "builds a cipher; a failed import raises and is not kept",
    "modules/system/client/_workspace_version.py:_fixed_machine": "what this computer is, shown only",
    "modules/heinzel/_native_tree.py:icons": "reads a list that ships with hz; a failed read raises and is not kept",
    "modules/heinzel/_senses.py:_model": "what this Mac is; a failed read raises and is not kept",
    "modules/heinzel/_this_mac.py:_libc": "a library of macOS, loaded once; a failed load raises and is not kept",
    "modules/heinzel/_this_mac.py:_sensors": "builds what reads the sensors; asks nobody, and keeps no refusal",
    "modules/heinzel/_mac_heat.py:_iokit": "a library of macOS, loaded once; a failed load raises and is not kept",
    "modules/heinzel/_mac_heat.py:_system": "a library of macOS, loaded once; a failed load raises and is not kept",
    "modules/heinzel/_page_fetch.py:_read_roots": "a list that comes with macOS; a failed read raises and is not kept",
    "modules/heinzel/_look_language.py:_known": "words made of hz's own lists; asks nobody",
    "modules/heinzel/_look_words.py:looks": "words made of hz's own lists; asks nobody",
    "modules/heinzel/_look_words.py:known_words": "words made of hz's own lists; asks nobody",
    "modules/heinzel/_undo_vocabulary.py:_names": "words made of hz's own lists; asks nobody",
    "modules/heinzel/_undo_vocabulary.py:_values": "words made of hz's own lists; asks nobody",
    "modules/heinzel/_undo_vocabulary.py:of_value": "words made of hz's own lists; asks nobody",
    "modules/system/_tools.py:_shape": "words made of an operation's own types; a type without a shape is not kept",
    "modules/ai/access/_discovery.py:_opener": "builds what sends a request; asks nobody",
    "modules/system/daemon/_ledger.py:_parsed": "a file, kept until it changes; a failed read raises and is not kept",
    "modules/system/daemon/_receipt_packs.py:_looked_at": "a file, kept until it changes; a failed read is not kept",
    "modules/system/daemon/_receipt_packs.py:_sums": "a file, kept until it changes; a failed read is not kept",
}
"""Answers `functools` keeps until the process ends: a failure in one of them would stay, so each says why it can't."""


def test_nothing_new_is_kept_until_the_process_ends():
    found = set()
    for path in sorted((ROOT / "src/heinzel").rglob("*.py")):
        if "cache" not in (text := path.read_text(encoding="utf-8")):  # both names hold it, and most files don't
            continue
        for node in ast.walk(ast.parse(text)):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                names = {ast.unparse(one).split("(")[0].rsplit(".", 1)[-1] for one in node.decorator_list}
                if names & {"cache", "lru_cache"}:
                    found.add(f"{path.relative_to(ROOT / 'src/heinzel')}:{node.name}")
    assert found == set(WHOLE_PROCESS), "an answer kept for good needs its reason here, or a case in KEPT"
