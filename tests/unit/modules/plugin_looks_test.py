"""`hz system plugin list` names the offered version and the updater's looks; `hz system plugin look` asks for one."""

from datetime import UTC, datetime, timedelta

import pytest
from rich.console import Console

from heinzel import HeinzelError
from heinzel.modules.system.plugin import _looks, _render
from heinzel.modules.system.plugin._models import PluginInfo
from heinzel.spec._updater_looks import ASK, READ, PluginLooks, PluginOffer, UpdaterLooks

pytestmark = pytest.mark.unit
AT = datetime(2026, 12, 26, 8, 14, tzinfo=UTC)
NEXT = AT + timedelta(minutes=30)
OFFER = PluginOffer(offered="1.1.0", waits="It is under 24 hours old.")


def plugin(name="heinzel-acme"):
    return PluginInfo(distribution=name, version="1.0.0", modules=[], name=name.removeprefix("heinzel-"))


def text(renderable):
    console = Console(width=200)
    with console.capture() as captured:
        console.print(renderable)
    return captured.get()


class Server:
    """The running web server's answers, one after the other; the last one stays."""

    def __init__(self, *reads, asked=True):
        self.reads, self.asked, self.commands = list(reads), asked, []

    def __call__(self, command):
        self.commands.append(command)
        if command == ASK:
            return self.reads[0].model_copy(update={"asked": self.asked}).answer()
        return (self.reads.pop(0) if len(self.reads) > 1 else self.reads[0]).answer()


def test_the_list_names_what_is_offered_to_each_plugin_and_when_hz_looks():
    known = PluginLooks(last_look=AT, next_look=NEXT, look_error="GitHub is away", plugins={"heinzel-acme": OFFER})
    first, second = _looks.with_looks([plugin("heinzel_acme"), plugin("heinzel-other")], UpdaterLooks(Server(known)))
    assert (first.version, first.offered, first.waits) == ("1.0.0", "1.1.0", "It is under 24 hours old.")
    assert (second.offered, second.waits) == (None, None)
    for one in (first, second):
        assert (one.last_look, one.next_look, one.look_error, one.no_look) == (AT, NEXT, "GitHub is away", None)


def test_without_plugins_nobody_is_asked():
    server = Server(PluginLooks())
    assert _looks.with_looks([], UpdaterLooks(server)) == []
    assert server.commands == []


def test_without_a_running_web_server_the_list_still_answers_and_says_so():
    (one,) = _looks.with_looks([plugin()], UpdaterLooks(lambda _command: None))
    assert one.version == "1.0.0"
    assert "did not answer" in (one.no_look or "")
    assert "did not answer" in text(_render.render_list([one]))


def test_the_table_shows_the_offer_why_it_waits_and_both_times():
    known = PluginLooks(last_look=AT, next_look=NEXT, plugins={"heinzel-acme": OFFER})
    out = text(_render.render_list(_looks.with_looks([plugin(), plugin("heinzel-b")], UpdaterLooks(Server(known)))))
    assert "1.1.0 offered" in out
    assert "heinzel-acme 1.1.0 waits. It is under 24 hours old." in out
    assert f"The last look for new versions was at {AT.astimezone():%H:%M}" in out
    assert out.count(f"looks next at {NEXT.astimezone():%H:%M}") == 1
    failed = known.model_copy(update={"look_error": "GitHub is away"})
    out = text(_render.render_list(_looks.with_looks([plugin()], UpdaterLooks(Server(failed)))))
    assert "The last look for new versions failed: GitHub is away" in out


def test_a_look_waits_until_the_updater_has_looked_and_says_what_it_found():
    before = PluginLooks(last_look=AT, next_look=NEXT)
    after = PluginLooks(last_look=AT + timedelta(minutes=5), next_look=NEXT, plugins={"heinzel-acme": OFFER})
    server, slept = Server(before, before, after), []
    result = _looks.look(UpdaterLooks(server), slept.append)
    assert result.looked
    assert result.offered == {"heinzel-acme": "1.1.0"}
    assert result.waits == {"heinzel-acme": "It is under 24 hours old."}
    assert (result.last_look, result.next_look) == (after.last_look, NEXT)
    assert "one plugin has a newer version. Nothing was installed by this" in result.message
    assert server.commands == [READ, ASK, READ, READ]
    assert len(slept) == 2
    out = text(_render.render_look(result))
    assert "heinzel-acme 1.1.0 waits. It is under 24 hours old." in out
    assert f"looks again by itself at {NEXT.astimezone():%H:%M}" in out


@pytest.mark.parametrize(
    ("after", "message"),
    [
        (PluginLooks(last_look=NEXT), "hz looked: every plugin has the newest version of this channel."),
        (PluginLooks(last_look=NEXT, look_error="GitHub is away"), "The look failed: GitHub is away"),
        (
            PluginLooks(last_look=NEXT, plugins={"heinzel-a": OFFER, "heinzel-b": PluginOffer(offered="2")}),
            (
                "hz looked: 2 plugins have a newer version. Nothing was installed by this; hz installs it by itself "
                "when its rules allow."
            ),
        ),
    ],
)
def test_each_outcome_of_a_look_has_its_words(after, message):
    result = _looks.look(UpdaterLooks(Server(PluginLooks(), after)), lambda _seconds: None)
    assert (result.looked, result.message) == (True, message)


def test_a_look_that_takes_longer_goes_on_without_the_command():
    slept = []
    result = _looks.look(UpdaterLooks(Server(PluginLooks(last_look=AT))), slept.append, timedelta(seconds=2))
    assert not result.looked
    assert "still looks" in result.message
    assert sum(slept) == 2


def test_a_look_a_moment_ago_is_answered_at_once():
    slept = []
    result = _looks.look(UpdaterLooks(Server(PluginLooks(last_look=AT), asked=False)), slept.append)
    assert (result.looked, slept) == (True, [])
    assert "less than a minute ago" in result.message


def test_a_look_nobody_can_take_is_an_error():
    with pytest.raises(HeinzelError, match="did not answer"):
        _looks.look(UpdaterLooks(lambda _command: None), lambda _seconds: None)
    off = PluginLooks(no_look="Automatic updates are off.")
    with pytest.raises(HeinzelError, match=r"does not look for releases now\. Automatic updates are off"):
        _looks.look(UpdaterLooks(Server(off, asked=False)), lambda _seconds: None)
